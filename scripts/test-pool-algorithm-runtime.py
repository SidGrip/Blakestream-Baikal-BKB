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

restart = (root / 'overlay/opt/scripta/startup/miner-restart.sh').read_text()
assert restart.index('--check-pool-algorithms') < restart.index('pkill -9')
print('PASS mixed-algorithm precheck and launch rejection, temperature exclusion safety, and valid runtime generation')
