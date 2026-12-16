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
        server = subprocess.Popen([php, '-d', 'opcache.enable=0', '-d', 'session.save_path=' + str(tmp / 'session'), '-S',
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

            # Invalid category algo (including unsupported non-Baikal algos) must return 400,
            # while blake256r14 canonicalizes to decred.
            bad_cat = {'categories': [{'id': 'one', 'name': 'First', 'algo': 'bad algo!', 'pools': [dict(a)]}]}
            assert post('save_pools', bad_cat, 400)['error'] == 'category has an invalid algorithm'
            bad_algo = {'categories': [{'id': 'one', 'name': 'First', 'algo': 'x11', 'pools': [dict(a)]}]}
            assert post('save_pools', bad_algo, 400)['error'] == 'category has an invalid algorithm'
            r14_cat = {'categories': [
                {'id': 'one', 'name': 'First', 'algo': 'blake256r14', 'pools': [dict(a, algo='blake256r14')]},
                {'id': 'two', 'name': 'Second', 'algo': 'blake256r8', 'pools': [dict(b)]},
            ]}
            assert post('save_assignments', {'0': 'a', '1': 'a', '2': None}, 200)['restarted']
            r14_resp = post('save_pools', r14_cat, 200)
            assert r14_resp['categories'][0]['algo'] == 'decred' and r14_resp['categories'][0]['pools'][0]['algo'] == 'decred'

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

            # Verified V2 / V2-dev identity permits mixed primary algorithms across boards,
            # while still rejecting per-board failover algorithm mismatch (409).
            fw_identity = tmp / 'bkb-firmware-identity.json'
            for chip_md5 in ('f3970aba479665c8677b75135eb2698b', 'baaa6c44cafaa87ebbf0ebc34804fb2b'):
                fw_identity.write_text(json.dumps({'identity': 'CUSTOM V2', 'chip_md5': chip_md5}))
                assert post('save_assignments', {'0': 'a', '1': 'b', '2': None}, 200)['restarted']
                assert post('restart', {}, 200)['restarted']
                assert post('save_assignments', {'0': {'primary': 'a', 'failover': 'b'}, '1': 'b', '2': None}, 409)['code'] == 'failover_algorithm_mismatch'

            # V2 category + pool clock rules auto-apply on save_assignments in a single restart.
            fw_identity.write_text(json.dumps({'identity': 'CUSTOM V2', 'chip_md5': 'f3970aba479665c8677b75135eb2698b'}))
            (tmp / 'scripta.conf').write_text(json.dumps({'userAdjustableClocks': True}))
            (tmp / 'miner.options.json').write_text(json.dumps([
                {'key': 'baikal-options', 'value': '400:40:55'},
                {'key': 'baikal-clock-mode', 'value': 'global'},
            ]))
            # Forged client base_indices on save_clock_rules must be ignored.
            rules_saved = post('save_clock_rules', {
                'rules': {'version': 1, 'categories': {'one': 28, 'two': 26}, 'pools': {'a2': 24}, 'base_indices': [8, 8, 8], 'base_experimental': True},
                'apply_now': False,
            }, 200)
            assert rules_saved['ok'] and rules_saved['restarted'] is False
            assert 'base_indices' not in rules_saved['rules'], rules_saved['rules']
            restarts_before = len(marker.read_text().splitlines())
            auto_resp = post('save_assignments', {'0': 'a', '1': 'a2', '2': 'b'}, 200)
            assert auto_resp['restarted'] is True
            assert len(marker.read_text().splitlines()) == restarts_before + 1, 'single restart on assignment + rule auto-apply'
            assert auto_resp['clock_indices'] == [28, 24, 26], auto_resp
            opts_on_disk = {o['key']: o['value'] for o in json.loads((tmp / 'miner.options.json').read_text())}
            assert opts_on_disk['baikal-board-clock-index'] == '28:24:26'
            assert opts_on_disk['baikal-experimental-clock-index'] is True
            # Removing all rules with apply_now=false and then calling restart restores base_indices ([30,30,30], normal mode).
            cleared_rules = post('save_clock_rules', {
                'rules': {'version': 1, 'categories': {}, 'pools': {}, 'base_indices': [9, 9, 9]},
                'apply_now': False,
            }, 200)
            assert cleared_rules['rules']['base_indices'] == [30, 30, 30], cleared_rules['rules']
            restored = post('restart', {}, 200)
            assert restored['restarted'] is True
            opts_after_restore = {o['key']: o['value'] for o in json.loads((tmp / 'miner.options.json').read_text())}
            assert 'baikal-experimental-clock-index' not in opts_after_restore, opts_after_restore
            assert 'base_indices' not in json.loads((tmp / 'clock-rules.json').read_text())
            # set_manual_fan shares pool-settings.lock and returns 503 while held.
            with (tmp / 'pool-settings.lock').open('a') as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                assert 'busy' in post('set_manual_fan', {'fan': 80}, 503)['error']
            assert post('set_manual_fan', {'fan': 80}, 200)['ok'] is True

            # Downgrading identity back to V1 immediately re-enforces mixed-algo block (409)
            # and blocks save_clock_rules (409).
            fw_identity.write_text(json.dumps({'identity': 'CUSTOM V1', 'chip_md5': '18babe0c4c67d9146e230f9dc423f2f2'}))
            assert post('save_clock_rules', {'rules': {'version': 1, 'categories': {'one': 28}, 'pools': {}}}, 409)['code'] == 'v2_firmware_required'
            assert post('save_assignments', {'0': 'a', '1': 'b', '2': None}, 409)['code'] == 'mixed_primary_algorithms'
            assert post('restart', {}, 409)['code'] == 'mixed_primary_algorithms'

            # Verify f_status.php & f_settings.php return HTTP 401 unauthenticated, and f_settings.php
            # shares pool-settings.lock + never clobbers clock-rules base_indices on unrelated saves.
            import urllib.parse
            policy_path = web.parents[1] / 'opt/scripta/policy/miner-options.json'
            s_src = (web / 'f_settings.php').read_text()
            s_src = s_src.replace("'/opt/scripta/policy/miner-options.json'", json.dumps(str(policy_path)))
            s_src = s_src.replace("'/opt/scripta/etc/'", json.dumps(str(tmp) + '/'))
            s_src = s_src.replace("'/run/blakestream'", json.dumps(str(tmp)))
            s_src = s_src.replace('trigger_miner_restart($minerRestart)', 'true')
            s_src = s_src.replace('baikalExperimentalPolicyError($newdata)', 'null')
            (tmp / 'miner.pools.json').write_text('[]')
            (tmp / 'f_settings.php').write_text(s_src)
            (tmp / 'f_status.php').write_text((web / 'f_status.php').read_text())
            for unauth_path in ('/f_status.php', '/f_settings.php?settings=%22load%22'):
                try:
                    urllib.request.urlopen(base + unauth_path, timeout=5)
                    raise AssertionError('expected 401 for ' + unauth_path)
                except urllib.error.HTTPError as exc:
                    assert exc.code == 401, (unauth_path, exc.code)
            (tmp / 'miner.options.json').write_text(json.dumps([
                {'key': 'api-port', 'value': '4028'},
                {'key': 'api-allow', 'value': 'B:127.0.0.1'},
                {'key': 'api-groups', 'value': 'B:*:restart:ascidentify:ascenable:ascdisable:bkbtrace:bkbfan:ascpool:ascfailover'},
                {'key': 'baikal-options', 'value': '400:40:55'},
                {'key': 'baikal-clock-mode', 'value': 'individual'},
                {'key': 'blakestream-clock-scope', 'value': 'individual'},
                {'key': 'baikal-experimental-clock-index', 'value': True},
                {'key': 'baikal-board-clock-index', 'value': '30:32:30'},
                {'key': 'scan-time', 'value': '10'},
            ]))
            (tmp / 'clock-rules.json').write_text(json.dumps({
                'version': 1, 'categories': {}, 'pools': {'a2': 32},
                'base_indices': [30, 30, 30], 'base_experimental': False,
            }))
            (tmp / 'board-assignments.json').write_text(json.dumps({
                '0': {'primary': 'a', 'failover': None},
                '1': {'primary': 'a2', 'failover': None},
                '2': {'primary': None, 'failover': None},
            }))
            def post_settings_opts(opts_list, expected=200):
                body = urllib.parse.urlencode({'options': json.dumps(opts_list)}).encode()
                req = urllib.request.Request(base + '/f_settings.php', body, {
                    'Cookie': 'PHPSESSID=' + sid, 'X-BKB-CSRF': 'a' * 64,
                    'Content-Type': 'application/x-www-form-urlencoded', 'Origin': base,
                })
                try:
                    resp = urllib.request.urlopen(req, timeout=5)
                except urllib.error.HTTPError as exc:
                    resp = exc
                with resp:
                    data = json.load(resp)
                    assert resp.code == expected, (resp.code, data)
                    return data
            opts_payload = json.loads((tmp / 'miner.options.json').read_text())
            opts_payload[-1]['value'] = '20'
            with (tmp / 'pool-settings.lock').open('a') as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                assert 'busy' in post_settings_opts(opts_payload, 503)['error'].lower()
            res_unrel = post_settings_opts(opts_payload, 200)
            assert any(i.get('type') == 'success' for i in res_unrel.get('info', [])), res_unrel
            saved_scan = {o['key']: o['value'] for o in json.loads((tmp / 'miner.options.json').read_text())}['scan-time']
            assert saved_scan == '20', saved_scan
            rules_after = json.loads((tmp / 'clock-rules.json').read_text())
            assert rules_after['base_indices'] == [30, 30, 30] and rules_after['base_experimental'] is False, rules_after
            opts_payload[7]['value'] = '26:32:30'
            res_b0 = post_settings_opts(opts_payload, 200)
            assert any(i.get('type') == 'success' for i in res_b0.get('info', [])), res_b0
            rules_after2 = json.loads((tmp / 'clock-rules.json').read_text())
            assert rules_after2['base_indices'] == [26, 30, 30], rules_after2

            # Regression: failed minerConfigGenerate() rolls back
            # BOTH miner.options.json AND clock-rules.json so rejected changes cannot activate later.
            miner_conf_path = tmp / 'miner.conf'
            if miner_conf_path.exists():
                miner_conf_path.unlink()
            miner_conf_path.mkdir()  # directory at miner.conf makes file_put_contents() fail deterministically
            try:
                opts_before_fail = (tmp / 'miner.options.json').read_text()
                rules_before_fail = (tmp / 'clock-rules.json').read_text()
                opts_fail_payload = json.loads(opts_before_fail)
                for item in opts_fail_payload:
                    if item.get('key') == 'baikal-board-clock-index':
                        item['value'] = '24:32:30'
                res_gen_fail = post_settings_opts(opts_fail_payload, 200)
                assert any(i.get('type') == 'error' and 'not rewritten' in i.get('text', '') for i in res_gen_fail.get('info', [])), res_gen_fail
                assert not any(i.get('type') == 'success' for i in res_gen_fail.get('info', [])), res_gen_fail
                assert (tmp / 'miner.options.json').read_text() == opts_before_fail, 'miner.options.json rolled back on generate failure'
                assert (tmp / 'clock-rules.json').read_text() == rules_before_fail, 'clock-rules.json rolled back on generate failure'
            finally:
                miner_conf_path.rmdir()

            # Regression: deleting ONE applied rule while another rule survives,
            # then calling restart, restores ONLY the deleted rule board back to base_indices.
            fw_identity.write_text(json.dumps({'identity': 'CUSTOM V2', 'chip_md5': 'f3970aba479665c8677b75135eb2698b'}))
            (tmp / 'miner.options.json').write_text(json.dumps([
                {'key': 'baikal-options', 'value': '400:40:55'},
                {'key': 'baikal-clock-mode', 'value': 'individual'},
                {'key': 'blakestream-clock-scope', 'value': 'individual'},
                {'key': 'baikal-board-clocks', 'value': '400:400:400'},
                {'key': 'baikal-experimental-clock-index', 'value': True},
                {'key': 'baikal-board-clock-index', 'value': '28:32:30'},
            ]))
            (tmp / 'clock-rules.json').write_text(json.dumps({
                'version': 1, 'categories': {}, 'pools': {'a2': 32},
                'base_indices': [30, 30, 30], 'base_experimental': False,
            }))
            res_partial_restart = post('restart', {}, 200)
            assert res_partial_restart['ok'] is True, res_partial_restart
            reconciled_opts = {o['key']: o['value'] for o in json.loads((tmp / 'miner.options.json').read_text())}
            assert reconciled_opts['baikal-board-clock-index'] == '30:32:30', reconciled_opts

            # Regression: restored catalog with unsupported legacy algo
            # loads cleanly (no 422 lockout) while save_assignments & restart still fail closed (409).
            (tmp / 'saved-pools.json').write_text(json.dumps({
                'categories': [
                    {'id': 'cat-ok', 'name': 'BLAKE', 'algo': 'blake256r8', 'pools': [
                        {'id': 'a', 'name': 'A', 'url': 'stratum+tcp://a.example:3331', 'user': 'u', 'pass': 'x', 'algo': 'blake256r8'},
                    ]},
                    {'id': 'cat-legacy', 'name': 'OLDX11', 'algo': 'x11', 'pools': [
                        {'id': 'p-x11', 'name': 'Old', 'url': 'stratum+tcp://old.example:3339', 'user': 'u', 'pass': 'x', 'algo': 'x11'},
                    ]},
                ]
            }))
            req_load = urllib.request.Request(base + '/f_blakestream.php?action=load_pools', headers={'Cookie': 'PHPSESSID=' + sid})
            with urllib.request.urlopen(req_load, timeout=5) as resp_load:
                assert resp_load.code == 200
                loaded_cat = json.load(resp_load)
                assert loaded_cat.get('unsupported_algorithms_present') is True, loaded_cat
                assert len(loaded_cat['categories']) == 2
                assert loaded_cat['categories'][1].get('unsupported_algo') is True
            res_assign_x11 = post('save_assignments', {'0': {'primary': 'p-x11', 'failover': None}, '1': None, '2': None}, 409)
            assert res_assign_x11.get('code') == 'unsupported_algorithm', res_assign_x11
            (tmp / 'board-assignments.json').write_text(json.dumps({
                '0': {'primary': 'p-x11', 'failover': None}, '1': {'primary': None, 'failover': None}, '2': {'primary': None, 'failover': None},
            }))
            res_restart_x11 = post('restart', {}, 409)
            assert res_restart_x11.get('code') == 'unsupported_algorithm', res_restart_x11

            # Regression: fail-closed assignment validation on missing primary,
            # missing failover, unsupported failover on restart, and deleting an assigned pool via save_pools.
            (tmp / 'board-assignments.json').write_text(json.dumps({
                '0': {'primary': 'a', 'failover': 'p-x11'},
                '1': {'primary': None, 'failover': None},
                '2': {'primary': None, 'failover': None},
            }))
            res_restart_fo_x11 = post('restart', {}, 409)
            assert res_restart_fo_x11.get('code') == 'unsupported_algorithm', res_restart_fo_x11
            (tmp / 'board-assignments.json').write_text(json.dumps({
                '0': {'primary': 'ghost-pool', 'failover': None},
                '1': {'primary': None, 'failover': None},
                '2': {'primary': None, 'failover': None},
            }))
            assert post('restart', {}, 409).get('code') == 'unknown_pool'
            assert post('save_assignments', {'0': {'primary': 'ghost-pool', 'failover': None}, '1': None, '2': None}, 409).get('code') == 'unknown_pool'
            assert post('save_assignments', {'0': {'primary': 'a', 'failover': 'ghost-fo'}, '1': None, '2': None}, 409).get('code') == 'unknown_pool'
            # Deleting an assigned pool via save_pools must return 409 unknown_pool
            (tmp / 'saved-pools.json').write_text(json.dumps({
                'categories': [
                    {'id': 'cat-ok', 'name': 'BLAKE', 'algo': 'blake256r8', 'pools': [
                        {'id': 'a', 'name': 'A', 'url': 'stratum+tcp://a.example:3331', 'user': 'u', 'pass': 'x', 'algo': 'blake256r8'},
                        {'id': 'a2', 'name': 'A2', 'url': 'stratum+tcp://a2.example:3331', 'user': 'u', 'pass': 'x', 'algo': 'blake256r8'},
                    ]},
                ]
            }))
            assert post('save_assignments', {'0': {'primary': 'a', 'failover': None}, '1': None, '2': None}, 200)['restarted']
            del_assigned = {'categories': [{'id': 'cat-ok', 'name': 'BLAKE', 'algo': 'blake256r8', 'pools': [
                {'id': 'a2', 'name': 'A2', 'url': 'stratum+tcp://a2.example:3331', 'user': 'u', 'pass': 'x', 'algo': 'blake256r8'},
            ]}]}
            assert post('save_pools', del_assigned, 409).get('code') == 'unknown_pool'

            # Regression:
            # 1) Multi-entry legacy catalog allows incremental repair of one entry while another stays untouched,
            # while still blocking new/altered unsupported algos (400).
            # 2) Valid category with unsupported pool token preserves pool token on load_pools AND fails closed (409)
            # on save_clock_and_assignments and apply_clock_profile.
            (tmp / 'board-assignments.json').write_text(json.dumps({
                '0': {'primary': 'a', 'failover': None}, '1': {'primary': None, 'failover': None}, '2': {'primary': None, 'failover': None},
            }))
            (tmp / 'saved-pools.json').write_text(json.dumps({
                'categories': [
                    {'id': 'cat-ok', 'name': 'BLAKE', 'algo': 'blake256r8', 'pools': [
                        {'id': 'a', 'name': 'A', 'url': 'stratum+tcp://a.example:3331', 'user': 'u', 'pass': 'x', 'algo': 'blake256r8'},
                        {'id': 'p-badpool', 'name': 'BadPool', 'url': 'stratum+tcp://badp.example:3339', 'user': 'u', 'pass': 'x', 'algo': 'x11'},
                    ]},
                    {'id': 'cat-leg1', 'name': 'OLD1', 'algo': 'x11', 'pools': [
                        {'id': 'p-leg1', 'name': 'L1', 'url': 'stratum+tcp://l1.example:3339', 'user': 'u', 'pass': 'x', 'algo': 'x11'},
                    ]},
                    {'id': 'cat-leg2', 'name': 'OLD2', 'algo': 'scrypt', 'pools': [
                        {'id': 'p-leg2', 'name': 'L2', 'url': 'stratum+tcp://l2.example:3340', 'user': 'u', 'pass': 'x', 'algo': 'scrypt'},
                    ]},
                ]
            }))
            req_load2 = urllib.request.Request(base + '/f_blakestream.php?action=load_pools', headers={'Cookie': 'PHPSESSID=' + sid})
            with urllib.request.urlopen(req_load2, timeout=5) as resp_load2:
                loaded2 = json.load(resp_load2)
                assert loaded2.get('unsupported_algorithms_present') is True, loaded2
                bad_p = [p for p in loaded2['categories'][0]['pools'] if p['id'] == 'p-badpool'][0]
                assert bad_p['algo'] == 'x11' and bad_p.get('unsupported_algo') is True, bad_p
            # Combined save & profile apply reject assigning p-badpool / p-leg1 with 409 unsupported_algorithm
            res_comb_bad = post('save_clock_and_assignments', {
                'experimental': True, 'mode': 'individual', 'scope': 'individual',
                'clock_indices': [30, 30, 30], 'recover': 40, 'cutoff': 55,
                'assignments': {'0': {'primary': 'p-badpool', 'failover': None}, '1': None, '2': None},
            }, 409)
            assert res_comb_bad.get('code') == 'unsupported_algorithm', res_comb_bad
            (tmp / 'clock-profiles.json').write_text(json.dumps({
                'version': 2, 'profiles': [{
                    'id': 'prof-x11', 'name': 'Legacy X11', 'version': 2, 'mapping': 'bkb-v1-clock-index-1',
                    'experimental': True, 'mode': 'individual', 'scope': 'individual',
                    'clock_indices': [30, 30, 30], 'board_clocks': [400, 400, 400],
                    'recover': 40, 'cutoff': 55, 'fan_min': 40, 'fan_target': 36, 'fan_mid_temp': 43,
                    'fan_mid_fan': 75, 'fan_full': 50, 'include_assignments': True,
                    'board_assignments': {'0': {'primary': 'p-badpool', 'failover': None}, '1': None, '2': None},
                }]
            }))
            res_prof_bad = post('apply_clock_profile', {'id': 'prof-x11', 'apply_assignments': True}, 409)
            assert res_prof_bad.get('code') == 'unsupported_algorithm', res_prof_bad
            # Incremental repair: delete cat-leg1 while cat-leg2 stays unchanged -> 200 OK
            repair_step1 = {'categories': [
                {'id': 'cat-ok', 'name': 'BLAKE', 'algo': 'blake256r8', 'pools': [
                    {'id': 'a', 'name': 'A', 'url': 'stratum+tcp://a.example:3331', 'user': 'u', 'pass': 'x', 'algo': 'blake256r8'},
                ]},
                {'id': 'cat-leg2', 'name': 'OLD2', 'algo': 'scrypt', 'pools': [
                    {'id': 'p-leg2', 'name': 'L2', 'url': 'stratum+tcp://l2.example:3340', 'user': 'u', 'pass': 'x', 'algo': 'scrypt'},
                ]},
            ]}
            res_rep1 = post('save_pools', repair_step1, 200)
            assert res_rep1['ok'] is True and res_rep1.get('unsupported_algorithms_present') is True, res_rep1
            # Introducing a brand-new unsupported algo during repair is still rejected with 400
            repair_new_bad = {'categories': repair_step1['categories'] + [
                {'id': 'cat-newbad', 'name': 'NEWBAD', 'algo': 'x11', 'pools': []},
            ]}
            assert post('save_pools', repair_new_bad, 400)['error'] == 'category has an invalid algorithm'
            # Repairing the final legacy category clears unsupported_algorithms_present
            repair_step2 = {'categories': [
                {'id': 'cat-ok', 'name': 'BLAKE', 'algo': 'blake256r8', 'pools': [
                    {'id': 'a', 'name': 'A', 'url': 'stratum+tcp://a.example:3331', 'user': 'u', 'pass': 'x', 'algo': 'blake256r8'},
                    {'id': 'a2', 'name': 'A2', 'url': 'stratum+tcp://a2.example:3331', 'user': 'u', 'pass': 'x', 'algo': 'blake256r8'},
                ]},
                {'id': 'cat-leg2', 'name': 'DCR', 'algo': 'decred', 'pools': [
                    {'id': 'p-leg2', 'name': 'L2', 'url': 'stratum+tcp://l2.example:3340', 'user': 'u', 'pass': 'x', 'algo': 'decred'},
                ]},
            ]}
            res_rep2 = post('save_pools', repair_step2, 200)
            assert res_rep2['ok'] is True and 'unsupported_algorithms_present' not in res_rep2

            # Regression: deleted Clock Rule cannot follow board onto an unruled pool
            # during save_clock_and_assignments when the user did not explicitly edit that board's clock.
            (tmp / 'miner.options.json').write_text(json.dumps([
                {'key': 'baikal-options', 'value': '400:40:55'},
                {'key': 'baikal-clock-mode', 'value': 'individual'},
                {'key': 'blakestream-clock-scope', 'value': 'individual'},
                {'key': 'baikal-board-clocks', 'value': '400:400:400'},
                {'key': 'baikal-experimental-clock-index', 'value': True},
                {'key': 'baikal-board-clock-index', 'value': '28:32:30'},
            ]))
            (tmp / 'clock-rules.json').write_text(json.dumps({
                'version': 1, 'categories': {}, 'pools': {'p-leg2': 32},
                'base_indices': [30, 30, 30], 'base_experimental': False,
            }))
            (tmp / 'board-assignments.json').write_text(json.dumps({
                '0': {'primary': 'a', 'failover': None},
                '1': {'primary': 'p-leg2', 'failover': None},
                '2': {'primary': None, 'failover': None},
            }))
            res_comb_rec = post('save_clock_and_assignments', {
                'experimental': True, 'mode': 'individual', 'scope': 'individual',
                'clock_indices': [28, 32, 30], 'recover': 40, 'cutoff': 55,
                'assignments': {'0': {'primary': 'a2', 'failover': None}, '1': {'primary': 'p-leg2', 'failover': None}, '2': None},
            }, 200)
            assert res_comb_rec['ok'] is True, res_comb_rec
            opts_comb = {o['key']: o['value'] for o in json.loads((tmp / 'miner.options.json').read_text())}
            assert opts_comb['baikal-board-clock-index'] == '30:32:30', opts_comb

            # Regression: save_assignments with rules lacking base_indices and live options
            # already matching the rule (changed=false) must NOT bake the overlaid value into base_indices.
            (tmp / 'clock-rules.json').write_text(json.dumps({'version': 1, 'categories': {}, 'pools': {'p-leg2': 32}}))
            (tmp / 'miner.options.json').write_text(json.dumps([
                {'key': 'baikal-options', 'value': '400:40:55'},
                {'key': 'baikal-clock-mode', 'value': 'individual'},
                {'key': 'blakestream-clock-scope', 'value': 'individual'},
                {'key': 'baikal-board-clocks', 'value': '400:400:400'},
                {'key': 'baikal-experimental-clock-index', 'value': True},
                {'key': 'baikal-board-clock-index', 'value': '30:32:30'},
            ]))
            assert post('save_assignments', {'0': 'a', '1': 'p-leg2', '2': None}, 200)['restarted']
            rules_no_bake = json.loads((tmp / 'clock-rules.json').read_text())
            assert 'base_indices' not in rules_no_bake, rules_no_bake

            # Regression:
            # Clock-only apply_clock_profile, save_clock_and_assignments (omitting assignments),
            # and save_clock_rules (apply_now=True) MUST validate persisted assignments against raw catalog
            # before mutating files or queuing a restart; Python builder MUST match PHP raw-catalog precedence.
            (tmp / 'saved-pools.json').write_text(json.dumps({'categories': [
                {'id': 'cat-ok', 'name': 'BLAKE', 'algo': 'blake256r8', 'pools': [
                    {'id': 'a', 'name': 'A', 'url': 'stratum+tcp://a.example:3331', 'user': 'u', 'pass': 'x', 'algo': 'blake256r8'},
                    {'id': 'p-stale-x11', 'name': 'StaleX11', 'url': 'stratum+tcp://x.example:3339', 'user': 'u', 'pass': 'x', 'algo': 'x11'},
                ]},
            ]}))
            (tmp / 'board-assignments.json').write_text(json.dumps({
                '0': {'primary': 'p-stale-x11', 'failover': None}, '1': None, '2': None,
            }))
            (tmp / 'clock-profiles.json').write_text(json.dumps({
                'version': 2, 'profiles': [{
                    'id': 'prof-clock-only', 'name': 'Clock Only', 'version': 2, 'mapping': 'bkb-v1-clock-index-1',
                    'experimental': True, 'mode': 'individual', 'scope': 'individual',
                    'clock_indices': [28, 28, 28], 'board_clocks': [400, 400, 400],
                    'recover': 40, 'cutoff': 55, 'fan_min': 40, 'fan_target': 36, 'fan_mid_temp': 43,
                    'fan_mid_fan': 75, 'fan_full': 50, 'include_assignments': False,
                }]
            }))
            opts_before_r5 = (tmp / 'miner.options.json').read_text()
            res_co_prof = post('apply_clock_profile', {'id': 'prof-clock-only'}, 409)
            assert res_co_prof.get('code') == 'unsupported_algorithm', res_co_prof
            res_co_comb = post('save_clock_and_assignments', {
                'experimental': True, 'mode': 'individual', 'scope': 'individual',
                'clock_indices': [28, 28, 28], 'recover': 40, 'cutoff': 55,
            }, 409)
            assert res_co_comb.get('code') == 'unsupported_algorithm', res_co_comb
            res_co_rules = post('save_clock_rules', {
                'rules': {'version': 1, 'categories': {'cat-ok': 28}, 'pools': {}}, 'apply_now': True,
            }, 409)
            assert res_co_rules.get('code') == 'unsupported_algorithm', res_co_rules
            assert (tmp / 'miner.options.json').read_text() == opts_before_r5, 'rejected clock-only saves must not mutate options'
            # Missing primary also rejected by clock-only profile & combined save
            (tmp / 'board-assignments.json').write_text(json.dumps({
                '0': {'primary': 'deleted-pool-id', 'failover': None}, '1': None, '2': None,
            }))
            assert post('apply_clock_profile', {'id': 'prof-clock-only'}, 409).get('code') == 'unknown_pool'
            assert post('save_clock_and_assignments', {
                'experimental': True, 'mode': 'individual', 'scope': 'individual',
                'clock_indices': [28, 28, 28], 'recover': 40, 'cutoff': 55,
            }, 409).get('code') == 'unknown_pool'
            # Python build-miner-runtime.py matches PHP precedence: stale x11 pool under blake256r8 category is rejected
            import importlib.util
            bmr_path = Path(__file__).resolve().parents[1] / 'overlay/opt/scripta/bin/build-miner-runtime.py'
            bmr_spec = importlib.util.spec_from_file_location('build_miner_runtime_r5', str(bmr_path))
            bmr_mod = importlib.util.module_from_spec(bmr_spec)
            bmr_spec.loader.exec_module(bmr_mod)
            stale_saved = json.loads((tmp / 'saved-pools.json').read_text())
            stale_idx = bmr_mod.index_pools_by_id(stale_saved)
            assert bmr_mod.pool_algorithm(stale_idx['p-stale-x11']) is None, stale_idx['p-stale-x11']
            assert bmr_mod.check_primary_algorithms({'0': 'p-stale-x11', '1': None, '2': None}, stale_idx, allow_mixed=True) is False
            assert bmr_mod.pool_algorithm(stale_idx['a']) == 'blake256r8', stale_idx['a']

            # Regression:
            # 1. Existing legacy category cannot admit brand-new pool IDs or moved/duplicated legacy pool IDs,
            # and distinct legacy pool tokens (x15 under x11 category) are preserved on load/save.
            (tmp / 'saved-pools.json').write_text(json.dumps({'categories': [
                {'id': 'cat-ok', 'name': 'BLAKE', 'algo': 'blake256r8', 'pools': [
                    {'id': 'a', 'name': 'A', 'url': 'stratum+tcp://a.example:3331', 'user': 'u', 'pass': 'x', 'algo': 'blake256r8'},
                ]},
                {'id': 'cat-leg', 'name': 'OLD', 'algo': 'x11', 'pools': [
                    {'id': 'p-leg1', 'name': 'L1', 'url': 'stratum+tcp://l1.example:3339', 'user': 'u', 'pass': 'x', 'algo': 'x15'},
                    {'id': 'p-leg2', 'name': 'L2', 'url': 'stratum+tcp://l2.example:3340', 'user': 'u', 'pass': 'x', 'algo': ''},
                ]},
                {'id': 'cat-nocatalgo', 'name': 'NoCatAlgo', 'pools': [
                    {'id': 'p-nc1', 'name': 'NC1', 'url': 'stratum+tcp://nc1.example:3341', 'user': 'u', 'pass': 'x', 'algo': 'scrypt'},
                    {'id': 'p-nc2', 'name': 'NC2', 'url': 'stratum+tcp://nc2.example:3342', 'user': 'u', 'pass': 'x', 'algo': 'decred'},
                ]},
            ]}))
            (tmp / 'board-assignments.json').write_text(json.dumps({
                '0': {'primary': 'p-leg1', 'failover': None},
                '1': {'primary': 'p-nc1', 'failover': None},
                '2': None,
            }))
            req_load3 = urllib.request.Request(base + '/f_blakestream.php?action=load_pools', headers={'Cookie': 'PHPSESSID=' + sid})
            with urllib.request.urlopen(req_load3, timeout=5) as resp_load3:
                loaded3 = json.load(resp_load3)
            cat_leg_loaded = [c for c in loaded3['categories'] if c['id'] == 'cat-leg'][0]
            assert [p['algo'] for p in cat_leg_loaded['pools']] == ['x15', 'x11'], cat_leg_loaded
            cat_nc_loaded = [c for c in loaded3['categories'] if c['id'] == 'cat-nocatalgo'][0]
            assert 'algo' not in cat_nc_loaded, ('category with no algo on disk must not promote scrypt:', cat_nc_loaded)
            # Brand-new pool ID under existing legacy category is rejected (whether x11 or canonical/empty)
            for bad_new_algo in ('x11', '', 'blake256r8'):
                bad_add = json.loads(json.dumps(loaded3))
                for c in bad_add['categories']:
                    if c['id'] == 'cat-leg':
                        c['pools'].append({'id': 'p-brandnew', 'name': 'New', 'url': 'stratum+tcp://n.example:3343', 'user': 'u', 'pass': 'x', 'algo': bad_new_algo})
                assert post('save_pools', bad_add, 400), f'must reject new pool with algo={bad_new_algo!r} under legacy category'
            # Moving an existing legacy pool ID into another category is rejected
            bad_move = json.loads(json.dumps(loaded3))
            bad_move['categories'][0]['pools'].append({'id': 'p-leg1', 'name': 'Moved', 'url': 'stratum+tcp://l1.example:3339', 'user': 'u', 'pass': 'x', 'algo': 'x15'})
            assert post('save_pools', bad_move, 400), 'must reject moving legacy pool ID across categories'
            # Regression:
            # Same-category duplicate legacy pool row, duplicate legacy category, and rewriting x15 -> x11 or '' are rejected;
            # posting the untouched loaded catalog back succeeds and keeps x15 on disk.
            bad_dup_same = json.loads(json.dumps(loaded3))
            for c in bad_dup_same['categories']:
                if c['id'] == 'cat-leg':
                    c['pools'].append(dict(c['pools'][0]))
            assert post('save_pools', bad_dup_same, 400), 'must reject duplicate legacy pool ID within same category'
            bad_dup_cat = json.loads(json.dumps(loaded3))
            bad_dup_cat['categories'].append(json.loads(json.dumps(cat_leg_loaded)))
            assert post('save_pools', bad_dup_cat, 400), 'must reject duplicate legacy category ID'
            for bad_rewrite in ('x11', ''):
                bad_rw = json.loads(json.dumps(loaded3))
                for c in bad_rw['categories']:
                    if c['id'] == 'cat-leg':
                        c['pools'][0]['algo'] = bad_rewrite
                assert post('save_pools', bad_rw, 400), f'must reject rewriting distinct legacy token x15 to {bad_rewrite!r}'
            res_keep_x15 = post('save_pools', loaded3, 200)
            assert res_keep_x15['ok'] is True, res_keep_x15
            disk_after_keep = json.loads((tmp / 'saved-pools.json').read_text())
            disk_leg_cat = [c for c in disk_after_keep['categories'] if c['id'] == 'cat-leg'][0]
            assert disk_leg_cat['pools'][0]['algo'] == 'x15', disk_leg_cat
            # Non-string algo parity between PHP and Python (both reject non-string pool/category algo)
            (tmp / 'saved-pools.json').write_text(json.dumps({'categories': [
                {'id': 'cat-ok', 'name': 'BLAKE', 'algo': 'blake256r8', 'pools': [
                    {'id': 'p-nonstr', 'name': 'NS', 'url': 'stratum+tcp://ns.example:3331', 'user': 'u', 'pass': 'x', 'algo': 123},
                ]},
            ]}))
            (tmp / 'board-assignments.json').write_text(json.dumps({'0': {'primary': 'p-nonstr', 'failover': None}, '1': None, '2': None}))
            assert post('apply_clock_profile', {'id': 'prof-clock-only'}, 409).get('code') == 'unsupported_algorithm'
            ns_idx = bmr_mod.index_pools_by_id(json.loads((tmp / 'saved-pools.json').read_text()))
            assert bmr_mod.pool_algorithm(ns_idx['p-nonstr']) is None
            # Restore loaded3 + assignments for the 1-of-2 broken-primary repair test below
            (tmp / 'saved-pools.json').write_text(json.dumps(disk_after_keep))
            (tmp / 'board-assignments.json').write_text(json.dumps({
                '0': {'primary': 'p-leg1', 'failover': None},
                '1': {'primary': 'p-nc1', 'failover': None},
                '2': None,
            }))
            # Unrelated repair with no-cat-algo legacy category AND 2 broken assigned primaries (fixing 1 of 2) succeeds (200 OK)!
            fix_one_of_two = json.loads(json.dumps(loaded3))
            for c in fix_one_of_two['categories']:
                if c['id'] == 'cat-leg':
                    c['algo'] = 'blake256r8'
                    for p in c['pools']:
                        p['algo'] = 'blake256r8'
            res_fix1 = post('save_pools', fix_one_of_two, 200)
            assert res_fix1['ok'] is True and res_fix1.get('unsupported_algorithms_present') is True, res_fix1
            # Deleting the remaining assigned broken pool still fails closed with 409 unknown_pool!
            del_assigned_leg = json.loads(json.dumps(fix_one_of_two))
            del_assigned_leg['categories'] = [c for c in del_assigned_leg['categories'] if c['id'] != 'cat-nocatalgo']
            assert post('save_pools', del_assigned_leg, 409).get('code') == 'unknown_pool'

            # Regression (endpoint): pool-only combined save onto rule-30 pool preserves base_indices [26,30,30]
            (tmp / 'saved-pools.json').write_text(json.dumps({'categories': [
                {'id': 'cat-blc', 'name': 'BLAKE', 'algo': 'blake256r8', 'pools': [
                    {'id': 'blc-b0', 'name': 'BLC', 'url': 'stratum+tcp://blc.example:3331', 'user': 'u', 'pass': 'x', 'algo': 'blake256r8'},
                ]},
                {'id': 'cat-dcr', 'name': 'DCR', 'algo': 'decred', 'pools': [
                    {'id': 'dcr-b1', 'name': 'DCR', 'url': 'stratum+tcp://dcr.example:3332', 'user': 'u', 'pass': 'x', 'algo': 'decred'},
                ]},
            ]}))
            (tmp / 'board-assignments.json').write_text(json.dumps({
                '0': {'primary': 'dcr-b1', 'failover': None}, '1': None, '2': None,
            }))
            (tmp / 'miner.options.json').write_text(json.dumps([
                {'key': 'baikal-options', 'value': '400:40:55'},
                {'key': 'baikal-clock-mode', 'value': 'individual'},
                {'key': 'blakestream-clock-scope', 'value': 'individual'},
                {'key': 'baikal-board-clocks', 'value': '400:400:400'},
                {'key': 'baikal-experimental-clock-index', 'value': True},
                {'key': 'baikal-board-clock-index', 'value': '28:30:30'},
            ]))
            (tmp / 'clock-rules.json').write_text(json.dumps({
                'version': 1, 'categories': {}, 'pools': {'blc-b0': 30, 'dcr-b1': 28},
                'base_indices': [26, 30, 30], 'base_experimental': True,
            }))
            res_rule30 = post('save_clock_and_assignments', {
                'experimental': False, 'explicit_reset': False, 'edited_boards': [False, False, False],
                'mode': 'individual', 'scope': 'individual',
                'clock_indices': [30, 30, 30], 'recover': 40, 'cutoff': 55,
                'assignments': {'0': {'primary': 'blc-b0', 'failover': None}, '1': None, '2': None},
            }, 200)
            assert res_rule30['ok'] is True, res_rule30
            saved_rules_r30 = json.loads((tmp / 'clock-rules.json').read_text())
            assert saved_rules_r30['base_indices'] == [26, 30, 30] and saved_rules_r30['base_experimental'] is True, saved_rules_r30

            # Regression:
            # 1. Edit board 0 to 26, then pick pool ruled at 32 -> active clock 32, saved base 26 (not 32!).
            # 2. Click Default, then pick pool ruled at 28 -> active clock 28 (experimental=True), saved base 30!
            # 3. Individual Default with board 2 idle -> active boards reset to 30, idle board 2 keeps base 24!
            (tmp / 'clock-rules.json').write_text(json.dumps({
                'version': 1, 'categories': {}, 'pools': {'blc-b0': 32, 'dcr-b1': 28},
                'base_indices': [30, 30, 24], 'base_experimental': True,
            }))
            res_edit_then_pool = post('save_clock_and_assignments', {
                'experimental': True, 'explicit_reset': False, 'edited_boards': [False, False, False],
                'manual_base_indices': [26, None, None],
                'mode': 'individual', 'scope': 'individual',
                'clock_indices': [32, 30, 24], 'recover': 40, 'cutoff': 55,
                'assignments': {'0': {'primary': 'blc-b0', 'failover': None}, '1': None, '2': None},
            }, 200)
            assert res_edit_then_pool['ok'] is True, res_edit_then_pool
            opts_etp = {o['key']: o['value'] for o in json.loads((tmp / 'miner.options.json').read_text())}
            rules_etp = json.loads((tmp / 'clock-rules.json').read_text())
            assert opts_etp['baikal-board-clock-index'] == '32:30:24', opts_etp
            assert rules_etp['base_indices'] == [26, 30, 24] and rules_etp['base_experimental'] is True, rules_etp
            res_def_then_pool = post('save_clock_and_assignments', {
                'experimental': True, 'explicit_reset': False, 'edited_boards': [False, True, True],
                'manual_base_indices': [30, 30, 30],
                'mode': 'individual', 'scope': 'individual',
                'clock_indices': [28, 30, 30], 'recover': 40, 'cutoff': 55,
                'assignments': {'0': {'primary': 'dcr-b1', 'failover': None}, '1': None, '2': None},
            }, 200)
            assert res_def_then_pool['ok'] is True, res_def_then_pool
            opts_dtp = {o['key']: o['value'] for o in json.loads((tmp / 'miner.options.json').read_text())}
            rules_dtp = json.loads((tmp / 'clock-rules.json').read_text())
            assert opts_dtp['baikal-experimental-clock-index'] is True and opts_dtp['baikal-board-clock-index'] == '28:30:30', opts_dtp
            assert rules_dtp['base_indices'] == [30, 30, 30] and rules_dtp['base_experimental'] is False, rules_dtp
            # Individual Default with board 2 idle keeps idle board 2 base 24
            (tmp / 'clock-rules.json').write_text(json.dumps({
                'version': 1, 'categories': {}, 'pools': {'blc-b0': 32},
                'base_indices': [26, 28, 24], 'base_experimental': True,
            }))
            res_ind_def = post('save_clock_and_assignments', {
                'experimental': True, 'explicit_reset': False, 'edited_boards': [True, True, False],
                'manual_base_indices': [30, 30, None],
                'mode': 'individual', 'scope': 'individual',
                'clock_indices': [30, 30, 24], 'recover': 40, 'cutoff': 55,
                'assignments': {'0': {'primary': 'dcr-b1', 'failover': None}, '1': {'primary': 'dcr-b1', 'failover': None}, '2': None},
            }, 200)
            assert res_ind_def['ok'] is True, res_ind_def
            rules_id = json.loads((tmp / 'clock-rules.json').read_text())
            assert rules_id['base_indices'] == [30, 30, 24] and rules_id['base_experimental'] is True, rules_id

            # Regression:
            # 1. Clock-only Individual Default (NO assignments key) on a board already showing 30 under a rule
            # updates base_indices[0] from 26 -> 30 while preserving idle board 2 base 24!
            (tmp / 'board-assignments.json').write_text(json.dumps({
                '0': {'primary': 'blc-b0', 'failover': None}, '1': {'primary': 'dcr-b1', 'failover': None}, '2': None,
            }))
            (tmp / 'miner.options.json').write_text(json.dumps([
                {'key': 'baikal-options', 'value': '400:40:55'},
                {'key': 'baikal-clock-mode', 'value': 'individual'},
                {'key': 'blakestream-clock-scope', 'value': 'individual'},
                {'key': 'baikal-board-clocks', 'value': '400:400:400'},
                {'key': 'baikal-experimental-clock-index', 'value': True},
                {'key': 'baikal-board-clock-index', 'value': '30:30:24'},
            ]))
            (tmp / 'clock-rules.json').write_text(json.dumps({
                'version': 1, 'categories': {}, 'pools': {'blc-b0': 30},
                'base_indices': [26, 28, 24], 'base_experimental': True,
            }))
            res_clock_only_def = post('save_clock_and_assignments', {
                'experimental': True, 'explicit_reset': False, 'edited_boards': [True, True, False],
                'manual_base_indices': [30, 30, None],
                'mode': 'individual', 'scope': 'individual',
                'clock_indices': [30, 30, 24], 'recover': 40, 'cutoff': 55,
            }, 200)
            assert res_clock_only_def['ok'] is True and res_clock_only_def.get('assignments_applied') is False, res_clock_only_def
            rules_cod = json.loads((tmp / 'clock-rules.json').read_text())
            assert rules_cod['base_indices'] == [30, 30, 24] and rules_cod['base_experimental'] is True, rules_cod
            # Regression:
            # A. Clock-only save (no assignments) MUST NOT overwrite untouched board 0's saved manual override 26
            # with its pool rule 30 when the operator only edits board 1!
            (tmp / 'miner.options.json').write_text(json.dumps([
                {'key': 'baikal-options', 'value': '400:40:55'},
                {'key': 'baikal-clock-mode', 'value': 'individual'},
                {'key': 'blakestream-clock-scope', 'value': 'individual'},
                {'key': 'baikal-board-clocks', 'value': '400:400:400'},
                {'key': 'baikal-experimental-clock-index', 'value': True},
                {'key': 'baikal-board-clock-index', 'value': '26:28:30'},
            ]))
            (tmp / 'clock-rules.json').write_text(json.dumps({
                'version': 1, 'categories': {}, 'pools': {'blc-b0': 30, 'dcr-b1': 32},
                'base_indices': [26, 28, 30], 'base_experimental': True,
            }))
            res_keep_override = post('save_clock_and_assignments', {
                'experimental': True, 'explicit_reset': False, 'edited_boards': [False, True, False],
                'manual_base_indices': [None, 24, None],
                'mode': 'individual', 'scope': 'individual',
                'clock_indices': [26, 24, 30], 'recover': 40, 'cutoff': 55,
            }, 200)
            assert res_keep_override['ok'] is True, res_keep_override
            opts_ko = {o['key']: o['value'] for o in json.loads((tmp / 'miner.options.json').read_text())}
            rules_ko = json.loads((tmp / 'clock-rules.json').read_text())
            assert opts_ko['baikal-board-clock-index'] == '26:24:30', opts_ko
            assert rules_ko['base_indices'] == [26, 24, 30], rules_ko
            # B. Combined save changing ONLY board 1's pool ALSO preserves untouched board 0's saved manual override 26!
            res_keep_override_comb = post('save_clock_and_assignments', {
                'experimental': True, 'explicit_reset': False, 'edited_boards': [False, False, False],
                'manual_base_indices': [None, None, None],
                'mode': 'individual', 'scope': 'individual',
                'clock_indices': [26, 32, 30], 'recover': 40, 'cutoff': 55,
                'assignments': {'0': {'primary': 'blc-b0', 'failover': None}, '1': {'primary': 'blc-b0', 'failover': None}, '2': None},
            }, 200)
            assert res_keep_override_comb['ok'] is True, res_keep_override_comb
            opts_koc = {o['key']: o['value'] for o in json.loads((tmp / 'miner.options.json').read_text())}
            assert opts_koc['baikal-board-clock-index'] == '26:30:30', opts_koc
            # Regression: hand-edited on-disk duplicate category ID (legacy row + canonical row)
            # must NOT let a pool from the canonical duplicate row inherit the earlier legacy row's unsupported algo.
            (tmp / 'saved-pools.json').write_text(json.dumps({'categories': [
                {'id': 'cat-dup-disk', 'name': 'Leg', 'algo': 'x11', 'pools': [
                    {'id': 'p-leg-row', 'name': 'L', 'url': 'stratum+tcp://l:3339', 'user': 'u', 'pass': 'x', 'algo': ''},
                ]},
                {'id': 'cat-dup-disk', 'name': 'Canon', 'algo': 'blake256r8', 'pools': [
                    {'id': 'p-canon-row', 'name': 'C', 'url': 'stratum+tcp://c:3331', 'user': 'u', 'pass': 'x', 'algo': 'blake256r8'},
                ]},
            ]}))
            (tmp / 'board-assignments.json').write_text(json.dumps({'0': None, '1': None, '2': None}))
            bad_inherit_dup = {'categories': [
                {'id': 'cat-dup-disk', 'name': 'Leg', 'algo': 'x11', 'pools': [
                    {'id': 'p-leg-row', 'name': 'L', 'url': 'stratum+tcp://l:3339', 'user': 'u', 'pass': 'x', 'algo': 'x11'},
                    {'id': 'p-canon-row', 'name': 'C', 'url': 'stratum+tcp://c:3331', 'user': 'u', 'pass': 'x', 'algo': 'x11'},
                ]},
            ]}
            assert post('save_pools', bad_inherit_dup, 400), 'canonical pool from duplicate on-disk category must not inherit legacy algo'
            # 2. Normal (canonical) catalog rejects duplicate category ID and duplicate pool ID (HTTP 400)
            dup_cat_canon = {'categories': [
                {'id': 'c-dup', 'name': 'A', 'algo': 'blake256r8', 'pools': [{'id': 'p1', 'name': 'P1', 'url': 'stratum+tcp://a:3331', 'user': 'u', 'pass': 'x', 'algo': 'blake256r8'}]},
                {'id': 'c-dup', 'name': 'B', 'algo': 'decred', 'pools': [{'id': 'p2', 'name': 'P2', 'url': 'stratum+tcp://b:3332', 'user': 'u', 'pass': 'x', 'algo': 'decred'}]},
            ]}
            assert 'duplicate category id' in str(post('save_pools', dup_cat_canon, 400).get('error', ''))
            dup_pool_canon = {'categories': [
                {'id': 'c-1', 'name': 'A', 'algo': 'blake256r8', 'pools': [
                    {'id': 'p-dup', 'name': 'P1', 'url': 'stratum+tcp://a:3331', 'user': 'u', 'pass': 'x', 'algo': 'blake256r8'},
                    {'id': 'p-dup', 'name': 'P2', 'url': 'stratum+tcp://b:3331', 'user': 'u', 'pass': 'x', 'algo': 'blake256r8'},
                ]},
            ]}
            assert 'duplicate pool id' in str(post('save_pools', dup_pool_canon, 400).get('error', ''))
            # 3. Single-algo firmware (V1) allows 3-to-2 incremental mixed primary repair on save_pools (parity with UI),
            # while still rejecting edits that introduce a new/different algorithm (HTTP 409).
            fw_saved_v2 = fw_identity.read_text()
            fw_identity.write_text(json.dumps({'identity': 'CUSTOM V1', 'chip_md5': '18babe0c4c67d9146e230f9dc423f2f2'}))
            three_mixed_cat = {'categories': [
                {'id': 'c-dcr', 'name': 'DCR', 'algo': 'decred', 'pools': [{'id': 'p-dcr', 'name': 'D', 'url': 'stratum+tcp://d:3332', 'user': 'u', 'pass': 'x', 'algo': 'decred'}]},
                {'id': 'c-sia', 'name': 'SIA', 'algo': 'sia', 'pools': [{'id': 'p-sia', 'name': 'S', 'url': 'stratum+tcp://s:3333', 'user': 'u', 'pass': 'x', 'algo': 'sia'}]},
                {'id': 'c-blc', 'name': 'BLC', 'algo': 'blake256r8', 'pools': [{'id': 'p-blc', 'name': 'B', 'url': 'stratum+tcp://b:3331', 'user': 'u', 'pass': 'x', 'algo': 'blake256r8'}]},
            ]}
            (tmp / 'saved-pools.json').write_text(json.dumps(three_mixed_cat))
            (tmp / 'board-assignments.json').write_text(json.dumps({
                '0': {'primary': 'p-dcr', 'failover': None},
                '1': {'primary': 'p-sia', 'failover': None},
                '2': {'primary': 'p-blc', 'failover': None},
            }))
            # Introducing a brand-new 4th algo (lbry) is still rejected (409)
            bad_new_algo_cat = json.loads(json.dumps(three_mixed_cat))
            bad_new_algo_cat['categories'][1]['algo'] = 'lbry'
            bad_new_algo_cat['categories'][1]['pools'][0]['algo'] = 'lbry'
            assert post('save_pools', bad_new_algo_cat, 409).get('code') == 'mixed_primary_algorithms'
            # Repairing SIA -> blake256r8 (reducing 3 mixed primaries down to 2) succeeds (200)
            two_mixed_cat = json.loads(json.dumps(three_mixed_cat))
            two_mixed_cat['categories'][1]['algo'] = 'blake256r8'
            two_mixed_cat['categories'][1]['pools'][0]['algo'] = 'blake256r8'
            assert post('save_pools', two_mixed_cat, 200)['ok'] is True
            # Completing repair DCR -> blake256r8 (all 3 boards identical) succeeds (200)
            all_blc_cat = json.loads(json.dumps(two_mixed_cat))
            all_blc_cat['categories'][0]['algo'] = 'blake256r8'
            all_blc_cat['categories'][0]['pools'][0]['algo'] = 'blake256r8'
            assert post('save_pools', all_blc_cat, 200)['ok'] is True
            # Restore V2 identity + blc/dcr catalog for rollback test below
            fw_identity.write_text(fw_saved_v2)
            (tmp / 'saved-pools.json').write_text(json.dumps({'categories': [
                {'id': 'cat-blc', 'name': 'BLAKE', 'algo': 'blake256r8', 'pools': [
                    {'id': 'blc-b0', 'name': 'BLC', 'url': 'stratum+tcp://blc.example:3331', 'user': 'u', 'pass': 'x', 'algo': 'blake256r8'},
                ]},
                {'id': 'cat-dcr', 'name': 'DCR', 'algo': 'decred', 'pools': [
                    {'id': 'dcr-b1', 'name': 'DCR', 'url': 'stratum+tcp://dcr.example:3332', 'user': 'u', 'pass': 'x', 'algo': 'decred'},
                ]},
            ]}))
            (tmp / 'board-assignments.json').write_text(json.dumps({
                '0': {'primary': 'dcr-b1', 'failover': None}, '1': {'primary': 'dcr-b1', 'failover': None}, '2': None,
            }))

            # Regression (true 2nd-file multi-file fault-injection):
            # Write #1 (board-assignments.json in writable dir) SUCCEEDS and publishes, then
            # Write #2 (miner.options.json in 0300 dir) RENAMES and FAILS dir-sync -> BOTH files roll back!
            if os.geteuid() != 0:
                opts_iso_dir = tmp / 'opts_fail_dir'
                opts_iso_dir.mkdir()
                iso_opts = opts_iso_dir / 'miner.options.json'
                iso_opts.write_text((tmp / 'miner.options.json').read_text())
                orig_script = (tmp / 'f_blakestream.php').read_text()
                (tmp / 'f_blakestream.php').write_text(
                    orig_script.replace("$MINER_OPTIONS = $ETC . '/miner.options.json';",
                                        "$MINER_OPTIONS = " + json.dumps(str(iso_opts)) + ";")
                )
                assign_before_rb = (tmp / 'board-assignments.json').read_text()
                opts_before_rb = iso_opts.read_text()
                rules_before_rb = (tmp / 'clock-rules.json').read_text()
                os.chmod(opts_iso_dir, 0o300)
                try:
                    res_dirfail = post('save_clock_and_assignments', {
                        'experimental': True, 'explicit_reset': False, 'edited_boards': [True, False, False],
                        'manual_base_indices': [24, None, None],
                        'mode': 'individual', 'scope': 'individual',
                        'clock_indices': [24, 30, 24], 'recover': 40, 'cutoff': 55,
                        'assignments': {'0': {'primary': 'blc-b0', 'failover': None}, '1': None, '2': None},
                    }, 500)
                    assert res_dirfail.get('ok') is False and not res_dirfail.get('rollback_failed'), res_dirfail
                    assert 'miner.options.json' in str(res_dirfail.get('error', '')), res_dirfail
                finally:
                    os.chmod(opts_iso_dir, 0o755)
                    (tmp / 'f_blakestream.php').write_text(orig_script)
                assert (tmp / 'board-assignments.json').read_text() == assign_before_rb
                assert iso_opts.read_text() == opts_before_rb
                assert (tmp / 'clock-rules.json').read_text() == rules_before_rb
                print('PASS post-rename dir-sync 2nd-file multi-file rollback (save_clock_and_assignments)')

            # Regression: explicit delete_category_id / delete_pool_id applies
            # against the locked server catalog, preserves concurrently added pools + assignments,
            # rejects legacy unassign_removed, and handles legacy pool/category ID "0".
            atomic_cat = {'categories': [
                {'id': 'cat-keep', 'name': 'Keep', 'algo': 'blake256r8', 'pools': [
                    {'id': 'p-keep', 'name': 'Keep 0', 'url': 'stratum+tcp://keep.example:3334', 'algo': 'blake256r8'},
                    {'id': 'p-other', 'name': 'Other 1', 'url': 'stratum+tcp://other.example:3334', 'algo': 'blake256r8'},
                ]},
                {'id': 'cat-del', 'name': 'Delete Me', 'algo': 'blake256r8', 'pools': [
                    {'id': 'p-del', 'name': 'Del 0', 'url': 'stratum+tcp://del.example:3334', 'algo': 'blake256r8'}
                ]},
                {'id': '0', 'name': 'Zero Cat', 'algo': 'blake256r8', 'pools': [
                    {'id': '0', 'name': 'Zero Pool', 'url': 'stratum+tcp://zero.example:3334', 'algo': 'blake256r8'}
                ]},
            ]}
            post('save_assignments', {'0': None, '1': None, '2': None}, 200)
            post('save_pools', {'categories': atomic_cat['categories']}, 200)
            post('save_assignments', {
                '0': {'primary': 'p-del', 'failover': None},
                '1': {'primary': '0', 'failover': None},
                '2': {'primary': None, 'failover': None},
            }, 200)
            # Legacy unassign_removed is rejected fail-closed with HTTP 400.
            post('save_pools', {'categories': [atomic_cat['categories'][0]], 'unassign_removed': True}, 400)
            # Full catalog omitting assigned cat-del is still rejected with 409.
            post('save_pools', {'categories': [atomic_cat['categories'][0]]}, 409)
            # Simulate a concurrent Tab B adding p-concurrent and assigning Board 2 before Tab A deletes cat-del.
            disk_cats = json.loads(pools.read_text())
            disk_cats['categories'][0]['pools'].append({
                'id': 'p-concurrent', 'name': 'Tab B Pool', 'url': 'stratum+tcp://tabb.example:3334', 'algo': 'blake256r8'
            })
            pools.write_text(json.dumps(disk_cats))
            post('save_assignments', {
                '0': {'primary': 'p-del', 'failover': None},
                '1': {'primary': '0', 'failover': None},
                '2': {'primary': 'p-concurrent', 'failover': None},
            }, 200)
            restarts_before = marker.read_text().count('restart') if marker.exists() else 0
            res_atomic = post('save_pools', {'delete_category_id': 'cat-del'}, 200)
            assert res_atomic.get('ok') is True and res_atomic.get('catalog_only') is False
            cats_after = json.loads(pools.read_text())['categories']
            surviving_ids = {p['id'] for c in cats_after for p in c.get('pools', [])}
            assert 'p-del' not in surviving_ids, 'deleted category pool removed'
            assert 'p-concurrent' in surviving_ids, 'concurrently added pool preserved under lock'
            assert '0' in surviving_ids, 'legacy pool ID "0" preserved'
            # Deleting preceding category stamps surviving legacy category's pre-delete slot color.
            cat_zero = [c for c in cats_after if c['id'] == '0'][0]
            assert cat_zero.get('color') == '#c87d0a', f'legacy category slot 2 color preserved: {cat_zero}'
            saved_after_del = json.loads(assignments.read_text())
            assert saved_after_del['0']['primary'] is None, 'deleted pool unassigned on board 0'
            assert saved_after_del['1']['primary'] == '0', 'legacy pool ID "0" assignment preserved on board 1'
            assert saved_after_del['2']['primary'] == 'p-concurrent', 'concurrent board 2 assignment preserved untouched'
            assert marker.read_text().count('restart') == restarts_before + 1
            # Explicit delete_pool_id on legacy ID "0" removes ONLY pool "0" and unassigns ONLY board 1.
            # First verify same-endpoint failover sanitization also recognizes legacy pool ID "0".
            res_fo0 = post('save_assignments', {
                '0': {'primary': None, 'failover': None},
                '1': {'primary': '0', 'failover': '0'},
                '2': {'primary': 'p-concurrent', 'failover': None},
            }, 200)
            assert res_fo0.get('sanitized_failovers') == 1, res_fo0
            assert json.loads(assignments.read_text())['1']['failover'] is None, 'same-endpoint failover cleared for legacy ID "0"'
            res_del0 = post('save_pools', {'delete_pool_id': '0'}, 200)
            assert res_del0.get('ok') is True and res_del0.get('catalog_only') is False
            saved_after_del0 = json.loads(assignments.read_text())
            assert saved_after_del0['1']['primary'] is None, 'deleted pool "0" unassigned on board 1'
            assert saved_after_del0['2']['primary'] == 'p-concurrent', 'concurrent board 2 still untouched after pool delete'
            post('save_pools', {'delete_pool_id': 'nonexistent'}, 404)
            # Regression: pool-settings.lock created by f_blakestream.php has no world bits.
            assert (os.stat(tmp / 'pool-settings.lock').st_mode & 0o007) == 0, 'pool-settings.lock must not be world-readable'
            print('PASS atomic explicit delete_category_id / delete_pool_id preserves concurrent additions, handles ID "0" and restricts lock mode')

            # Regression: deleting auto-split legacy categories resolves against the
            # normalized load_pools catalog so deleting "one" preserves split "one-sia" + its board,
            # and deleting generated "one-sia" succeeds with HTTP 200 and preserves slot colors.
            v2_id_backup = (tmp / 'bkb-firmware-identity.json').read_text() if (tmp / 'bkb-firmware-identity.json').exists() else None
            (tmp / 'bkb-firmware-identity.json').write_text(json.dumps({
                'identity': 'CUSTOM V2', 'chip_md5': 'f3970aba479665c8677b75135eb2698b',
                'adjustable_clocks': True, 'ok': True,
            }))
            legacy_split_raw = {'categories': [
                {'id': 'one', 'name': 'One', 'pools': [
                    {'id': 'a', 'name': 'A', 'url': 'stratum+tcp://a.example:3334', 'algo': 'blake256r8'},
                    {'id': 's', 'name': 'S', 'url': 'stratum+tcp://s.example:3334', 'algo': 'sia'},
                ]},
                {'id': 'two', 'name': 'Two', 'algo': 'blake256r8', 'pools': [
                    {'id': 'b', 'name': 'B', 'url': 'stratum+tcp://b.example:3334', 'algo': 'blake256r8'},
                ]},
            ]}
            pools.write_text(json.dumps(legacy_split_raw))
            assignments.write_text(json.dumps({
                '0': {'primary': 'a', 'failover': None},
                '1': {'primary': 's', 'failover': None},
                '2': {'primary': 'b', 'failover': None},
            }))
            res_del_one = post('save_pools', {'delete_category_id': 'one'}, 200)
            assert [c['id'] for c in res_del_one['categories']] == ['one-sia', 'two'], res_del_one
            assert res_del_one['categories'][0]['color'] == '#109b6c', 'split one-sia retains displayed slot 1 color'
            assert res_del_one['categories'][1]['color'] == '#c87d0a', 'two retains displayed slot 2 color'
            asg_del_one = json.loads(assignments.read_text())
            assert asg_del_one['0']['primary'] is None and asg_del_one['1']['primary'] == 's' and asg_del_one['2']['primary'] == 'b'
            # Now re-seed and delete the generated split category ID "one-sia" (must return 200, NOT 404).
            pools.write_text(json.dumps(legacy_split_raw))
            assignments.write_text(json.dumps({
                '0': {'primary': 'a', 'failover': None},
                '1': {'primary': 's', 'failover': None},
                '2': {'primary': 'b', 'failover': None},
            }))
            res_del_split = post('save_pools', {'delete_category_id': 'one-sia'}, 200)
            assert [c['id'] for c in res_del_split['categories']] == ['one', 'two'], res_del_split
            assert res_del_split['categories'][1]['color'] == '#c87d0a', 'two retains slot 2 color after deleting split one-sia'
            asg_del_split = json.loads(assignments.read_text())
            assert asg_del_split['0']['primary'] == 'a' and asg_del_split['1']['primary'] is None and asg_del_split['2']['primary'] == 'b'

            # An unsupported category later in the catalog already owns both
            # the natural split ID and its display name (case insensitive).
            collision_raw = {'categories': [legacy_split_raw['categories'][0], {
                'id': 'one-sia', 'name': 'ONE (SIA)', 'algo': 'x11', 'pools': [
                    {'id': 'old', 'url': 'stratum+tcp://old.example:3334'},
                ],
            }]}
            pools.write_text(json.dumps(collision_raw))
            assignments.write_text(json.dumps({'0': 'a', '1': 's', '2': 'old'}))
            with urllib.request.urlopen(req_load, timeout=5) as resp:
                collision_loaded = json.load(resp)['categories']
            assert [(c['id'], c['name']) for c in collision_loaded] == [
                ('one', 'One'), ('one-sia-2', 'One (Sia 2)'), ('one-sia', 'ONE (SIA)')]
            assert collision_loaded[2]['unsupported_algo'] is True
            assert collision_loaded[1]['pools'][0]['id'] == 's'
            deleted_legacy = post('save_pools', {'delete_category_id': 'one-sia'}, 200)
            survivors = json.loads(pools.read_text())['categories']
            assert survivors == deleted_legacy['categories']
            assert [(c['id'], c['algo'], [p['id'] for p in c['pools']]) for c in survivors] == [
                ('one', 'blake256r8', ['a']), ('one-sia-2', 'sia', ['s'])]
            surviving_assignments = json.loads(assignments.read_text())
            assert [surviving_assignments[str(i)]['primary'] for i in range(3)] == ['a', 's', None]

            # Duplicate targets already present on disk must fail before any
            # mutation, even when legacy algorithm validation fails first.
            for field, target, duplicate in (
                ('delete_category_id', 'one-sia', {'id': 'one-sia', 'name': 'Duplicate', 'pools': []}),
                ('delete_pool_id', 's', {'id': 'other', 'name': 'Other', 'pools': [dict(s)]}),
            ):
                pools.write_text(json.dumps({'categories': collision_raw['categories'] + [duplicate]}))
                before = pools.read_bytes(), assignments.read_bytes(), marker.read_bytes()
                rejected = post('save_pools', {field: target}, 409)
                assert 'ambiguous' in rejected['error']
                assert (pools.read_bytes(), assignments.read_bytes(), marker.read_bytes()) == before
            post('save_pools', {'delete_category_id': 'one'}, 422)

            # Restore p-concurrent setup for Clock Rules tests below.
            pools.write_text(json.dumps({'categories': [
                {'id': 'cat-keep', 'name': 'Keep', 'algo': 'blake256r8', 'pools': [
                    {'id': 'p-keep', 'name': 'Keep 0', 'url': 'stratum+tcp://keep.example:3334', 'algo': 'blake256r8'},
                    {'id': 'p-other', 'name': 'Other 1', 'url': 'stratum+tcp://other.example:3334', 'algo': 'blake256r8'},
                    {'id': 'p-concurrent', 'name': 'Tab B Pool', 'url': 'stratum+tcp://tabb.example:3334', 'algo': 'blake256r8'},
                ]},
            ]}))
            assignments.write_text(json.dumps({
                '0': {'primary': None, 'failover': None},
                '1': {'primary': None, 'failover': None},
                '2': {'primary': 'p-concurrent', 'failover': None},
            }))
            print('PASS auto-split legacy category deletion resolves against normalized load_pools catalog')

            # Regression: save_clock_rules(apply_now=True) REQUIRES strict valid preview expectations
            # (rejecting missing, extra keys, string-typed indices, malformed or stale previews with HTTP 409)
            # and returns updated options when expectations match.
            (tmp / 'clock-rules.json').write_text(json.dumps({
                'version': 1, 'categories': {}, 'pools': {}, 'base_indices': [30, 30, 30], 'base_experimental': False
            }))
            (tmp / 'miner.options.json').write_text(json.dumps([
                {'key': 'baikal-options', 'value': '400:40:55'},
                {'key': 'baikal-clock-mode', 'value': 'individual'},
                {'key': 'blakestream-clock-scope', 'value': 'individual'},
            ]))
            post('save_clock_rules', {'rules': {'version': 1, 'categories': {}, 'pools': {'p-concurrent': 26}}, 'apply_now': False}, 200)
            rules_before_conflict = (tmp / 'clock-rules.json').read_text() if (tmp / 'clock-rules.json').exists() else ''
            opts_before_conflict = (tmp / 'miner.options.json').read_text() if (tmp / 'miner.options.json').exists() else ''
            for bad_preview in (
                {'rules': {'version': 1, 'categories': {}, 'pools': {'p-concurrent': 26}}, 'apply_now': True},
                {'rules': {'version': 1, 'categories': {}, 'pools': {'p-concurrent': 26}}, 'apply_now': True,
                 'expected_assignments': {'0': None, '1': None, '2': 'p-concurrent'}},
                {'rules': {'version': 1, 'categories': {}, 'pools': {'p-concurrent': 26}}, 'apply_now': True,
                 'expected_indices': [30, 30, 26]},
                {'rules': {'version': 1, 'categories': {}, 'pools': {'p-concurrent': 26}}, 'apply_now': True,
                 'expected_assignments': {'0': None, '1': None}, 'expected_indices': [30, 30, 26]},
                {'rules': {'version': 1, 'categories': {}, 'pools': {'p-concurrent': 26}}, 'apply_now': True,
                 'expected_assignments': {'0': None, '1': None, '2': 'p-concurrent', '3': None}, 'expected_indices': [30, 30, 26]},
                {'rules': {'version': 1, 'categories': {}, 'pools': {'p-concurrent': 26}}, 'apply_now': True,
                 'expected_assignments': {'0': None, '1': None, '2': 'p-concurrent'}, 'expected_indices': ['30', 30, 26]},
                {'rules': {'version': 1, 'categories': {}, 'pools': {'p-concurrent': 26}}, 'apply_now': True,
                 'expected_assignments': {'0': None, '1': None, '2': 'p-concurrent'}, 'expected_indices': [30, True, 26]},
                {'rules': {'version': 1, 'categories': {}, 'pools': {'p-concurrent': 26}}, 'apply_now': True,
                 'expected_assignments': {'0': None, '1': None, '2': 'p-concurrent'}, 'expected_indices': [30, 99, 26]},
            ):
                res_bad = post('save_clock_rules', bad_preview, 409)
                assert res_bad.get('conflict') is True, res_bad
            res_assign_conflict = post('save_clock_rules', {
                'rules': {'version': 1, 'categories': {}, 'pools': {'p-concurrent': 26}},
                'apply_now': True,
                'expected_assignments': {'0': 'p-keep', '1': None, '2': 'p-concurrent'},
                'expected_indices': [30, 30, 26],
            }, 409)
            assert res_assign_conflict.get('conflict') is True
            res_idx_conflict = post('save_clock_rules', {
                'rules': {'version': 1, 'categories': {}, 'pools': {'p-concurrent': 26}},
                'apply_now': True,
                'expected_assignments': {'0': None, '1': None, '2': 'p-concurrent'},
                'expected_indices': [30, 30, 24],
            }, 409)
            assert res_idx_conflict.get('conflict') is True
            if rules_before_conflict:
                assert (tmp / 'clock-rules.json').read_text() == rules_before_conflict
            if opts_before_conflict:
                assert (tmp / 'miner.options.json').read_text() == opts_before_conflict
            # Matching strict expectations succeed and return updated options.
            (tmp / 'scripta.conf').write_text(json.dumps({'userAdjustableClocks': True, 'userAutoFan': False}))
            res_ok_rules = post('save_clock_rules', {
                'rules': {'version': 1, 'categories': {}, 'pools': {'p-concurrent': 26}},
                'apply_now': True,
                'expected_assignments': {'0': None, '1': None, '2': 'p-concurrent'},
                'expected_indices': [30, 30, 26],
            }, 200)
            assert res_ok_rules.get('ok') is True and isinstance(res_ok_rules.get('options'), list), res_ok_rules
            assert any(o.get('key') == 'baikal-board-clock-index' and o.get('value') == '30:30:26' for o in res_ok_rules['options']), res_ok_rules
            # Regression: legacy profile without fan_mode omits userAutoFan from applied_settings.
            (tmp / 'clock-profiles.json').write_text(json.dumps({'profiles': [{
                'id': 'legacy-no-fanmode', 'version': 2, 'mapping': 'bkb-v1-clock-index-1',
                'name': 'Legacy Curve Only', 'experimental': False, 'mode': 'global', 'scope': 'global',
                'clock_indices': [30, 30, 30], 'recover': 40, 'cutoff': 55,
                'fan_min': 42, 'fan_target': 36, 'fan_mid_temp': 43, 'fan_mid_fan': 75, 'fan_full': 50,
            }]}))
            res_leg_prof = post('apply_clock_profile', {'id': 'legacy-no-fanmode', 'apply_assignments': False}, 200)
            assert res_leg_prof.get('ok') is True
            assert isinstance(res_leg_prof.get('applied_settings'), dict)
            assert 'userAutoFan' not in res_leg_prof['applied_settings'], 'legacy profile without fan_mode must not include userAutoFan in applied_settings'
            assert res_leg_prof['applied_settings'].get('userAutoFanMin') == 42
            if v2_id_backup is not None:
                (tmp / 'bkb-firmware-identity.json').write_text(v2_id_backup)
            print('PASS save_clock_rules strict expectations + immediate apply and legacy profile applied_settings')

            # catalog whose serialized JSON exceeds 262,144 bytes is rejected with HTTP 413
            # before committing saved-pools.json so build-miner-runtime.py / firmware helpers never reject it.
            post('save_assignments', {'0': None, '1': None, '2': None}, 200)
            before_oversize = (tmp / 'saved-pools.json').read_text()
            huge_pools = [
                {'id': f'p-big-{i}', 'name': 'Pool ' + ('X' * 55) + str(i),
                 'url': f'stratum+tcp://pool-{i}.' + ('a' * 180) + '.example:3334',
                 'user': 'u' * 180, 'pass': 'x' * 180, 'algo': 'blake256r8'}
                for i in range(420)
            ]
            oversize_res = post('save_pools', {'categories': [{'id': 'cat-big', 'name': 'Big', 'algo': 'blake256r8', 'pools': huge_pools}]}, 413)
            assert '256 KiB' in str(oversize_res.get('error', '')), oversize_res
            assert (tmp / 'saved-pools.json').read_text() == before_oversize
            print('PASS saved-pools 256 KiB serialized cap enforced cleanly')
        except Exception:
            log.seek(0)
            print(log.read())
            raise
        finally:
            server.terminate()
            server.wait(timeout=5)
print('PASS endpoint rejects conflicting saves without changing files or restarting, and accepts coordinated switches and idle recovery')
