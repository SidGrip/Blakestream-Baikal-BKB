#!/usr/bin/env python3
"""Verify launcher decisions using temporary pool and runtime files."""

import contextlib
import io
import json
import runpy
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

root = Path(__file__).resolve().parents[1]
runtime = runpy.run_path(str(root / 'overlay/opt/scripta/bin/build-miner-runtime.py'))
main = runtime['main']

with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    catalog = tmp / 'pools.json'
    assignments = tmp / 'assignments.json'
    config = tmp / 'runtime.json'
    poolmap = tmp / 'poolmap.json'
    thermal = tmp / 'thermal.json'
    pool_a = {'id': 'a', 'url': 'stratum+tcp://one.example:3334'}
    pool_b = {'id': 'b', 'url': 'stratum+tcp://two.example:3334', 'algo': ' BLAKE256R8 '}
    pool_s = {'id': 's', 'url': 'stratum+tcp://sia.example:3334', 'algo': 'sia'}
    catalog.write_text(json.dumps({'categories': [{'pools': [pool_a]}, {'pools': [pool_b, pool_s]}]}))
    thermal.write_text(json.dumps({'0': {'disabled': True}}))
    main.__globals__.update(SAVED_POOLS=str(catalog), ASSIGNMENTS=str(assignments),
                            OPTIONS=str(tmp / 'absent-options.json'), TEMP_STATE=str(thermal),
                            FAILOVER_CONFIG=str(tmp / 'absent-failover.json'),
                            RUNTIME_CONF=str(config), RUNTIME_POOLMAP=str(poolmap))

    def run(board_assignments, precheck=False):
        assignments.write_text(json.dumps(board_assignments))
        errors = io.StringIO()
        args = ['builder'] + (['--check-pool-algorithms'] if precheck else [])
        with patch.object(sys, 'argv', args), contextlib.redirect_stderr(errors), contextlib.redirect_stdout(io.StringIO()):
            try:
                main()
            except SystemExit as exc:
                return exc.code, errors.getvalue()
        return 0, errors.getvalue()

    mixed = {'0': {'primary': 's'}, '1': 'b', '2': None}
    config.write_text('existing runtime')
    poolmap.write_text('existing map')
    for precheck in (True, False):
        code, message = run(mixed, precheck)
        assert code == 1 and 'Board 0: sia, Board 1: blake256r8' in message, (code, message)
        assert config.read_text() == 'existing runtime' and poolmap.read_text() == 'existing map'
    thermal.unlink()
    same = {'0': 'a', '1': {'primary': 'b', 'failover': 's'}, '2': None}
    assert run(same, True)[0] == 0 and config.read_text() == 'existing runtime'
    code, message = run(same)
    assert code == 0 and 'failover algo (sia)' in message
    assert [pool['algo'] for pool in json.loads(config.read_text())['pools']] == ['blake256r8', 'blake256r8']
    assert run({'0': 's', '1': 's', '2': None})[0] == 0
    assert [pool['algo'] for pool in json.loads(config.read_text())['pools']] == ['sia']
    assert run({'0': None, '1': None, '2': None})[0] == 2 and not config.exists()

    # Category-level algo is honored even when pools omit per-pool algo.
    catalog.write_text(json.dumps({'categories': [
        {'id': 'c-blake', 'name': 'BLAKE', 'algo': 'blake256r8',
         'pools': [{'id': 'p0', 'url': 'stratum+tcp://b.example:3334'}]},
        {'id': 'c-sia', 'name': 'SIA', 'algo': 'sia',
         'pools': [{'id': 'p1', 'url': 'stratum+tcp://s.example:3334'}]},
    ]}))
    code, message = run({'0': 'p0', '1': 'p1', '2': None}, True)
    assert code == 1 and 'Board 0: blake256r8, Board 1: sia' in message, (code, message)
    assert run({'0': 'p1', '1': None, '2': None})[0] == 0
    assert [pool['algo'] for pool in json.loads(config.read_text())['pools']] == ['sia']

    # Verified Custom V2 and V2-dev allow mixed primary algorithms across boards,
    # while per-board failover mismatch remains rejected and V1/Stock stay fail-closed.
    etc_dir = tmp / 'etc'
    etc_dir.mkdir()
    fw_marker = tmp / 'BRIDGE_MULTI_ALGO_V2_READY'
    main.__globals__.update(ETC_DIR=str(etc_dir), BRIDGE_MULTI_ALGO_V2_READY=str(fw_marker))
    identity = etc_dir / 'bkb-firmware-identity.json'

    # Forged web-writable V2 identity WITHOUT root-owned V2 marker must stay fail-closed.
    identity.write_text(json.dumps({'identity': 'CUSTOM V2', 'chip_md5': 'f3970aba479665c8677b75135eb2698b'}))
    forged_code, forged_msg = run({'0': 'p0', '1': 'p1', '2': None})
    assert forged_code == 1 and 'Board 0: blake256r8, Board 1: sia' in forged_msg, (forged_code, forged_msg)

    for label, digest, allowed in (
        ('CUSTOM V2', 'f3970aba479665c8677b75135eb2698b', True),
        ('CUSTOM V2', 'baaa6c44cafaa87ebbf0ebc34804fb2b', True),
        ('CUSTOM V1', '18babe0c4c67d9146e230f9dc423f2f2', False),
        ('STOCK', 'd5f844be2952fd713717a71a67e2be61', False),
        ('CUSTOM V2', '18babe0c4c67d9146e230f9dc423f2f2', False),
    ):
        if allowed:
            fw_marker.write_text('bridge_firmware=%s\nchip_md5=%s\n' % (label, digest))
        elif fw_marker.exists():
            fw_marker.unlink()
        identity.write_text(json.dumps({'identity': label, 'chip_md5': digest}))
        code, message = run({'0': {'primary': 'p0', 'failover': 'p1'}, '1': 'p1', '2': None})
        if allowed:
            assert code == 0, (label, digest, code, message)
            assert 'failover algo (sia)' in message, 'V2 still rejects per-board failover mismatch'
            assert [p['algo'] for p in json.loads(config.read_text())['pools']] == ['blake256r8', 'sia']
        else:
            assert code == 1 and 'Board 0: blake256r8, Board 1: sia' in message, (label, digest, code, message)

    # First restart after verified V2 flash (identity file absent, root-sealed V2 marker present).
    identity.unlink()
    fw_marker.write_text('bridge_firmware=CUSTOM V2\nchip_md5=f3970aba479665c8677b75135eb2698b\n')
    assert run({'0': 'p0', '1': 'p1', '2': None})[0] == 0
    # Mismatched identity overrides root marker fail-closed.
    identity.write_text(json.dumps({'identity': 'STOCK', 'chip_md5': 'd5f844be2952fd713717a71a67e2be61'}))
    assert run({'0': 'p0', '1': 'p1', '2': None})[0] == 1
    identity.unlink()
    # Canonicalize blake256r14 -> decred and reject unsupported algorithms fail-closed.
    catalog.write_text(json.dumps({'categories': [
        {'id': 'c-r14', 'name': 'DCR', 'algo': 'blake256r14',
         'pools': [{'id': 'p-r14', 'url': 'stratum+tcp://dcr.example:3332'}]},
        {'id': 'c-bad', 'name': 'BAD', 'algo': 'x11',
         'pools': [{'id': 'p-bad', 'url': 'stratum+tcp://bad.example:3339'}]},
    ]}))
    assert run({'0': 'p-r14', '1': None, '2': None})[0] == 0
    assert [p['algo'] for p in json.loads(config.read_text())['pools']] == ['decred'], 'blake256r14 emits wire name decred'
    bad_code, bad_msg = run({'0': 'p-bad', '1': None, '2': None})
    assert bad_code == 1 and 'Unsupported pool algorithm' in bad_msg, (bad_code, bad_msg)
    # Existing STOCK/malformed identity overrides any stale marker (fail-closed).
    identity.write_text('{broken')
    assert run({'0': 'p-r14', '1': None, '2': None})[0] == 0
    catalog.write_text(json.dumps({'categories': [
        {'id': 'c-blake', 'name': 'BLAKE', 'algo': 'blake256r8',
         'pools': [{'id': 'p0', 'url': 'stratum+tcp://b.example:3334'}]},
        {'id': 'c-sia', 'name': 'SIA', 'algo': 'sia',
         'pools': [{'id': 'p1', 'url': 'stratum+tcp://s.example:3334'}]},
    ]}))
    assert run({'0': 'p0', '1': 'p1', '2': None})[0] == 1

restart = (root / 'overlay/opt/scripta/startup/miner-restart.sh').read_text()
assert restart.index('--check-pool-algorithms') < restart.index('pkill -9')
print('PASS mixed-algorithm V1 fail-closed, V2/V2-dev multi-algo runtime, failover safety, and valid runtime generation')
