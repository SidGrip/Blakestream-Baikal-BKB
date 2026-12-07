#!/usr/bin/env python3
"""Exercise the PHP save actions with an isolated catalog, session and restart stub."""

import fcntl
import json
import os
import shutil
import socket
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

web = Path(__file__).resolve().parents[1] / 'overlay/var/www'
php = os.environ.get('BKB_PHP', 'php')
with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    shutil.copytree(web / 'inc', tmp / 'inc')
    marker = tmp / 'restart'
    source = (web / 'f_blakestream.php').read_text()
    source = source.replace("'/opt/scripta/etc'", json.dumps(str(tmp))).replace("'/run/blakestream'", json.dumps(str(tmp)))
    start = source.index('    if (!is_file($launcher)')
    end = source.index('\n}', start)
    source = source[:start] + "    return (bool)file_put_contents(__DIR__ . '/restart', \"restart\\n\", FILE_APPEND);" + source[end:]
    (tmp / 'f_blakestream.php').write_text(source)
    (tmp / 'fixture-session.php').write_text(
        '<?php session_start(); $_SESSION["_logged_"] = true; '
        '$_SESSION["web_csrf"] = str_repeat("a", 64); echo session_id();')
    (tmp / 'session').mkdir()

    a = {'id': 'a', 'name': 'First', 'url': 'stratum+tcp://one.example:3334'}
    b = {'id': 'b', 'name': 'Second', 'url': 'stratum+tcp://two.example:3334', 'algo': ' BLAKE256R8 '}
    s = {'id': 's', 'name': 'Third', 'url': 'stratum+tcp://three.example:3334', 'algo': 'sia'}

    def catalog(first=a):
        return {'categories': [{'id': 'one', 'name': 'First', 'pools': [first, s]},
                               {'id': 'two', 'name': 'Second', 'pools': [b]}]}

    pools = tmp / 'saved-pools.json'
    assignments = tmp / 'board-assignments.json'
    same = {'0': 'a', '1': 'b', '2': None}
    pools.write_text(json.dumps(catalog()))
    assignments.write_text(json.dumps(same))
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    base = 'http://127.0.0.1:%d' % port
    with (tmp / 'php.log').open('w+') as log:
        server = subprocess.Popen([php, '-d', 'session.save_path=' + str(tmp / 'session'), '-S',
                                   '127.0.0.1:%d' % port, '-t', str(tmp)], stdout=log, stderr=log)
        try:
            for _ in range(40):
                try:
                    with urllib.request.urlopen(base + '/fixture-session.php', timeout=3) as response:
                        sid = response.read().decode()
                    break
                except urllib.error.URLError:
                    time.sleep(.1)
            else:
                raise AssertionError('PHP fixture server did not start')

            def post(action, body, expected):
                req = urllib.request.Request(base + '/f_blakestream.php?action=' + action,
                    json.dumps(body).encode(), {'Cookie': 'PHPSESSID=' + sid, 'X-BKB-CSRF': 'a' * 64,
                                                 'Content-Type': 'application/json', 'Origin': base})
                try:
                    response = urllib.request.urlopen(req, timeout=5)
                except urllib.error.HTTPError as exc:
                    response = exc
                with response:
                    payload = json.load(response)
                    assert response.code == expected, (action, response.code, payload)
                    return payload

            before = (pools.read_bytes(), assignments.read_bytes())
            mixed = dict(same, **{'0': 's'})
            error = post('save_assignments', mixed, 409)
            assert error['board_algorithms'] == {'0': 'sia', '1': 'blake256r8'}
            assert post('save_pools', catalog(dict(a, algo='sia')), 409)['code'] == 'mixed_primary_algorithms'
            assert post('save_assignments', dict(same, **{'0': {'primary': 'a', 'failover': 's'}}), 409)['code'] == 'failover_algorithm_mismatch'
            assert (pools.read_bytes(), assignments.read_bytes()) == before and not marker.exists()
            with (tmp / 'pool-settings.lock').open('a') as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                assert 'busy' in post('save_assignments', same, 503)['error']
                assert 'busy' in post('save_pools', catalog(), 503)['error']
            assert (pools.read_bytes(), assignments.read_bytes()) == before and not marker.exists()
            assert post('save_pools', catalog(), 200)['catalog_only'] and not marker.exists()
            assert post('save_assignments', same, 200)['restarted']
            assert marker.read_text() == 'restart\n'
            assert post('save_assignments', {'0': 's', '1': 's', '2': None}, 200)['restarted']
            assert marker.read_text() == 'restart\n' * 2
            assignments.write_text(json.dumps(mixed))
            assert post('restart', {}, 409)['code'] == 'mixed_primary_algorithms'
            assert marker.read_text() == 'restart\n' * 2
            assert post('save_assignments', dict(mixed, **{'0': None}), 200)['restarted']
            assert marker.read_text() == 'restart\n' * 3

            # Category-level algo: load_pools auto-splits legacy mixed categories,
            # and save_pools enforces category algo changes against active board assignments.
            pools.write_text(json.dumps(catalog()))
            req_load = urllib.request.Request(base + '/f_blakestream.php?action=load_pools',
                headers={'Cookie': 'PHPSESSID=' + sid})
            with urllib.request.urlopen(req_load, timeout=5) as resp:
                loaded = json.load(resp)
            assert len(loaded['categories']) == 3
            assert [(c['id'], c['algo']) for c in loaded['categories']] == [
                ('one', 'blake256r8'), ('one-sia', 'sia'), ('two', 'blake256r8')]
            assert loaded['categories'][1]['pools'][0]['id'] == 's'

            # Board 1 is on 'b' (cat 'two', blake256r8). Assigning Board 0 to 'a' (cat 'one', blake256r8),
            # then trying to change cat 'one' algo to 'sia' must be rejected with 409.
            assert post('save_assignments', same, 200)['restarted']
            cat_change_conflict = {'categories': [
                {'id': 'one', 'name': 'First', 'algo': 'sia', 'pools': [dict(a)]},
                {'id': 'one-sia', 'name': 'First (Sia)', 'algo': 'sia', 'pools': [dict(s)]},
                {'id': 'two', 'name': 'Second', 'algo': 'blake256r8', 'pools': [dict(b)]},
            ]}
            assert post('save_pools', cat_change_conflict, 409)['code'] == 'mixed_primary_algorithms'

            # Invalid category algo must return 400.
            bad_cat = {'categories': [{'id': 'one', 'name': 'First', 'algo': 'bad algo!', 'pools': [dict(a)]}]}
            assert post('save_pools', bad_cat, 400)['error'] == 'category has an invalid algorithm'

            # Moving all assigned boards onto category 'one' allows changing category 'one' algo to 'decred',
            # propagating algo='decred' onto every pool inside 'one'.
            assert post('save_assignments', {'0': 'a', '1': 'a', '2': None}, 200)['restarted']
            cat_change_ok = {'categories': [
                {'id': 'one', 'name': 'DECRED POOL', 'algo': 'decred', 'pools': [
                    {'id': 'a', 'name': 'First', 'url': 'stratum+tcp://one.example:3334'},
                    {'id': 'a2', 'name': 'Backup', 'url': 'stratum+tcp://one-b.example:3334', 'algo': 'blake256r8'},
                ]},
                {'id': 'two', 'name': 'Second', 'algo': 'blake256r8', 'pools': [dict(b)]},
            ]}
            saved_resp = post('save_pools', cat_change_ok, 200)
            assert saved_resp['ok'] and saved_resp['categories'][0]['algo'] == 'decred'
            assert [p['algo'] for p in saved_resp['categories'][0]['pools']] == ['decred', 'decred']
            on_disk = json.loads(pools.read_text())
            assert on_disk['categories'][0]['name'] == 'DECRED POOL'
            assert [p['algo'] for p in on_disk['categories'][0]['pools']] == ['decred', 'decred']
        except Exception:
            log.seek(0)
            print(log.read())
            raise
        finally:
            server.terminate()
            server.wait(timeout=5)
print('PASS endpoint rejects conflicting saves without changing files or restarting, and accepts coordinated switches and idle recovery')
