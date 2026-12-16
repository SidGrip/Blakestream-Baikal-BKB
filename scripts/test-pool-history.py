#!/usr/bin/env python3
"""Exercise recorder migration and the PHP view against the old totals."""

import copy
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parent.parent
BIN = ROOT / 'overlay/opt/scripta/bin'
VIEW = ROOT / 'overlay/var/www/inc/pool-history.php'
spec = importlib.util.spec_from_file_location('pool_recorder', BIN / 'pool-history-recorder.py')
recorder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(recorder)
HOUR = 3600
COUNTERS = ('a', 'r', 'da', 'dr')
NOW = 500000 * HOUR + 1200


def sample(timestamp, count, status='Alive'):
    return dict(t=timestamp, a=count, r=count // 7, da=count * 0.1,
                dr=count * 0.025, st=status, best=count / 64.0)


def legacy_history():
    start = NOW - 7 * 86400
    daily = [sample(t, ((t - start) // 300) % 901)
             for t in range(start, NOW + 1, 300) if t % 1100]
    # The counters can reset across an hour, within an hour, or after a gap.
    boundary = [sample(NOW - 3 * HOUR, 34), sample(NOW - HOUR - 1, 42),
                sample(NOW - HOUR, 1), sample(NOW - HOUR + 33, 5),
                sample(NOW - HOUR + 33, 2), sample(NOW - 1, 23, 'Dead'),
                sample(NOW, 1)]
    return {'pools': {
        'long': {'samples': daily},
        'boundary': {'name': 'Boundary', 'category': 'BLAKECOIN', 'algo': 'blake256r8',
                     'url': 'pool.example:3334', 'samples': boundary},
        'old': {'samples': [sample(start - 2 * HOUR, 5)]},
        'empty': {'samples': []}
    }, 'updated': NOW}


def legacy_view(history, hours, cutoff):
    result = []
    for key, bucket in history['pools'].items():
        rows = [row for row in bucket['samples'] if row['t'] >= cutoff]
        if not rows:
            continue
        totals = [sum(max(0, b[counter] - a[counter]) for a, b in zip(rows, rows[1:]))
                  for counter in COUNTERS]
        result.append(dict(id=key, name=bucket.get('name', key),
                           category=bucket.get('category', ''), algo=bucket.get('algo', ''),
                           url=bucket.get('url', ''), window_hours=hours, sample_count=len(rows),
                           accepted=totals[0], rejected=totals[1], diff_accepted=totals[2],
                           diff_rejected=totals[3], last_status=rows[-1]['st'], last_best=rows[-1]['best'],
                           first_seen=rows[0]['t'], last_seen=rows[-1]['t']))
    return {'pools': sorted(result, key=lambda row: -row['accepted']),
            'window_hours': hours, 'updated': history['updated']}


def php_views(history, windows):
    code = """
        require $argv[1];
        $input = json_decode(stream_get_contents(STDIN), true);
        $out = array();
        foreach ($input['windows'] as $w)
            $out[] = bs_pool_history_view($input['history'], $w[0], $w[1]);
        echo json_encode($out);
    """
    return json.loads(subprocess.check_output(
        [os.environ.get('BKB_PHP', 'php'), '-r', code, str(VIEW)],
        input=json.dumps(dict(history=history, windows=windows)).encode('utf-8')))


class PoolHistoryTests(unittest.TestCase):
    def assertViewEqual(self, observed, expected):
        self.assertEqual(observed.keys(), expected.keys())
        self.assertEqual(observed['updated'], expected['updated'])
        self.assertEqual(observed['window_hours'], expected['window_hours'])
        self.assertEqual(len(observed['pools']), len(expected['pools']))
        for actual, wanted in zip(observed['pools'], expected['pools']):
            self.assertEqual(actual.keys(), wanted.keys())
            for key in actual:
                if key in ('diff_accepted', 'diff_rejected'):
                    self.assertAlmostEqual(actual[key], wanted[key], places=8)
                else:
                    self.assertEqual(actual[key], wanted[key], key)

    def test_legacy_and_migrated_views_match(self):
        legacy = legacy_history()
        compact = copy.deepcopy(legacy)
        recorder.migrate_history(compact)
        self.assertEqual(compact['version'], 2)
        self.assertEqual(sum(hour['count'] for hour in compact['pools']['long']['hours']),
                         len(legacy['pools']['long']['samples']))
        self.assertLess(len(json.dumps(compact, separators=(',', ':'))),
                        len(json.dumps(legacy, separators=(',', ':'))))
        windows = [(h, NOW - h * HOUR + offset) for h in (1, 24, 168)
                   for offset in (-1200, -1, 0, 1, 33, 300, 1199)]
        windows += [(1, NOW), (1, NOW + 1)]
        for data in (legacy, compact):
            for window, actual in zip(windows, php_views(data, windows)):
                self.assertViewEqual(actual, legacy_view(legacy, *window))

    def test_recorder_migrates_then_keeps_completed_hours(self):
        for target in ('RAM', 'SD'):
            with self.subTest(target=target), tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / 'pool-history.json'
                saved = Path(folder) / 'saved-pools.json'
                original = legacy_history()
                path.write_text(json.dumps(original))
                saved.write_text(json.dumps({'categories': [{'name': 'BLAKECOIN', 'pools': [
                    {'id': 'boundary', 'name': 'Boundary', 'algo': 'blake256r8',
                     'url': 'pool.example:3334'}]}]}))
                pool = {'URL': 'pool.example:3334', 'Accepted': 9, 'Rejected': 1,
                        'Difficulty Accepted': 0.9, 'Difficulty Rejected': 0.225,
                        'Status': 'Alive', 'Best Share': 9 / 64.0}
                current = [NOW + 300]
                with patch.multiple(recorder, HISTORY=str(path), SAVED_POOLS=str(saved),
                                    drop_stale_copy=lambda: None, query_sgminer_pools=lambda: [pool]), \
                        patch.object(recorder.time, 'time', side_effect=lambda: current[0]):
                    self.assertEqual(recorder.main(), 0)
                    first = json.loads(path.read_text())
                    self.assertEqual(first['pools']['boundary']['hours'][-1]['last'],
                                     recorder.compact_sample(sample(current[0], 9)))
                    current[0] += HOUR
                    self.assertEqual(recorder.main(), 0)
                    second = json.loads(path.read_text())
                self.assertEqual(second['pools']['boundary']['hours'][:-1],
                                 first['pools']['boundary']['hours'])
                self.assertEqual(first['pools']['long'], second['pools']['long'])
                for when in (NOW + 300, current[0]):
                    original['pools']['boundary']['samples'].append(sample(when, 9))
                original['updated'] = current[0]
                window = (24, current[0] - 24 * HOUR)
                self.assertViewEqual(php_views(second, [window])[0], legacy_view(original, *window))

    def test_expiry_keeps_exact_partial_hour(self):
        rows = [recorder.compact_sample(sample(NOW + i * 300, i)) for i in range(16)]
        bucket = {'samples': [sample(NOW + i * 300, i) for i in range(16)]}
        recorder.migrate_history({'pools': {'pool': bucket}})
        cutoff = NOW + 901
        next_row = recorder.compact_sample(sample(NOW + 2 * HOUR, 20))
        updated = recorder.update_hours(bucket['hours'], [next_row], cutoff)
        retained = [row for hour in updated for row in json.loads(hour['samples'])]
        self.assertEqual(retained, [row for row in rows if row[0] >= cutoff] + [next_row])

    def test_clear_and_unsupported_version(self):
        empty = {'version': 2, 'updated': NOW, 'pools': {}}
        self.assertEqual(php_views(empty, [(24, NOW - 86400)]),
                         [{'pools': [], 'window_hours': 24, 'updated': NOW}])
        with self.assertRaises(ValueError):
            recorder.migrate_history({'version': 3, 'pools': {}})

    def test_index_saved_by_url_inherits_category_algo(self):
        indexed = recorder.index_saved_by_url({'categories': [{
            'id': 'cat-sia', 'name': 'SIA', 'algo': ' SIA ',
            'pools': [{'id': 'p1', 'name': 'Worker 1', 'url': 'sia.example:3334'}]
        }]})
        pid, entry, cat_name = indexed['sia.example:3334']
        self.assertEqual((pid, cat_name, entry['algo']), ('p1', 'SIA', 'sia'))

    def test_dynamic_target_reload_and_sole_surviving_copy_preservation(self):
        # pool-history-recorder dynamically reloads SCRIPTA_CONF inside main(),
        # never deletes the sole surviving inactive copy when active is absent, and merges it
        # into the active file before retiring the superseded copy.
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            ram = root / 'ram'
            sd = root / 'sd'
            ram.mkdir()
            sd.mkdir()
            conf = root / 'scripta.conf'
            saved = root / 'saved-pools.json'
            saved.write_text(json.dumps({'categories': [{'name': 'BLC', 'pools': [
                {'id': 'p1', 'name': 'Pool 1', 'algo': 'blake256r8', 'url': 'pool.example:3334'}]}]}))
            conf.write_text(json.dumps({'userPersistPoolHistory': False}))
            prior = {'version': 2, 'updated': NOW - 600, 'pools': {
                'p1': {'name': 'Pool 1', 'category': 'BLC', 'algo': 'blake256r8', 'url': 'pool.example:3334',
                       'hours': [recorder.summarize_hour([recorder.compact_sample(sample(NOW - 600, 5))])]}
            }}
            (sd / 'pool-history.json').write_text(json.dumps(prior))
            pool = {'URL': 'pool.example:3334', 'Accepted': 10, 'Rejected': 0,
                    'Difficulty Accepted': 1.0, 'Difficulty Rejected': 0.0,
                    'Status': 'Alive', 'Best Share': 1.0}
            with patch.multiple(recorder, SCRIPTA_CONF=str(conf), RUNTIME_RAM=str(ram), RUNTIME_SD=str(sd),
                                SAVED_POOLS=str(saved), query_sgminer_pools=lambda: []), \
                    patch.object(recorder.time, 'time', return_value=NOW):
                self.assertEqual(recorder.main(), 0)
                self.assertTrue((sd / 'pool-history.json').exists(),
                                'sole surviving SD copy must not be deleted when RAM is absent and sgminer returns no pools')
            with patch.multiple(recorder, SCRIPTA_CONF=str(conf), RUNTIME_RAM=str(ram), RUNTIME_SD=str(sd),
                                SAVED_POOLS=str(saved), query_sgminer_pools=lambda: [pool]), \
                    patch.object(recorder.time, 'time', return_value=NOW):
                self.assertEqual(recorder.main(), 0)
                ram_data = json.loads((ram / 'pool-history.json').read_text())
                self.assertEqual(len(ram_data['pools']['p1']['hours'][0]['last']), 7)
                self.assertGreaterEqual(ram_data['pools']['p1']['hours'][0]['count'], 2,
                                        'prior SD history must be preserved when seeding RAM')
                self.assertFalse((sd / 'pool-history.json').exists(),
                                 'superseded SD copy cleaned up only after RAM write succeeded')
                # Flip scripta.conf to SD mid-process without re-importing recorder -> writes to SD!
                conf.write_text(json.dumps({'userPersistPoolHistory': True}))
                self.assertEqual(recorder.main(), 0)
                self.assertTrue((sd / 'pool-history.json').exists(),
                                'dynamic SCRIPTA_CONF reload writes to newly configured SD path')
                self.assertFalse((ram / 'pool-history.json').exists())

    def test_round33_all_recorders_preserve_newer_and_unreadable_inactive_copies(self):
        # across pool-history, hashrate-history, and failover-history recorders:
        # 1) Never delete a strictly newer inactive copy before writing (including when API/source fails).
        # 2) On next successful run, load & merge the strictly newer inactive copy before retiring it.
        # 3) On corrupt JSON or read IOError of a sole surviving or newer inactive copy, abort cleanly
        # without overwriting active or deleting the surviving copy.
        hr_spec = importlib.util.spec_from_file_location('hr_recorder', BIN / 'hashrate-history-recorder.py')
        hr = importlib.util.module_from_spec(hr_spec)
        hr_spec.loader.exec_module(hr)
        fo_spec = importlib.util.spec_from_file_location('fo_recorder', BIN / 'failover-history-recorder.py')
        fo = importlib.util.module_from_spec(fo_spec)
        fo_spec.loader.exec_module(fo)
        import time as _time
        wall_now = int(_time.time())

        # A) pool-history-recorder.py
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            ram, sd = root / 'ram', root / 'sd'
            ram.mkdir(); sd.mkdir()
            conf, saved = root / 'scripta.conf', root / 'saved-pools.json'
            conf.write_text(json.dumps({'userPersistPoolHistory': False}))
            saved.write_text(json.dumps({'categories': [{'name': 'BLC', 'pools': [
                {'id': 'p1', 'name': 'Pool 1', 'algo': 'blake256r8', 'url': 'pool.example:3334'}]}]}))
            old_ram = {'version': 2, 'updated': NOW - 900, 'pools': {
                'p1': {'name': 'OldRAM', 'category': 'BLC', 'algo': 'blake256r8', 'url': 'pool.example:3334',
                       'hours': [recorder.summarize_hour([recorder.compact_sample(sample(NOW - 900, 1))])]}
            }}
            newer_sd = {'version': 2, 'updated': NOW - 300, 'pools': {
                'p1': {'name': 'NewerSD', 'category': 'BLC', 'algo': 'blake256r8', 'url': 'pool.example:3334',
                       'hours': [recorder.summarize_hour([
                           recorder.compact_sample(sample(NOW - 600, 5)),
                           recorder.compact_sample(sample(NOW - 300, 12)),
                       ])]}
            }}
            (ram / 'pool-history.json').write_text(json.dumps(old_ram))
            (sd / 'pool-history.json').write_text(json.dumps(newer_sd))
            os.utime(str(ram / 'pool-history.json'), (wall_now - 120, wall_now - 120))
            os.utime(str(sd / 'pool-history.json'), (wall_now - 5, wall_now - 5))
            pool = {'URL': 'pool.example:3334', 'Accepted': 20, 'Rejected': 0,
                    'Difficulty Accepted': 2.0, 'Difficulty Rejected': 0.0,
                    'Status': 'Alive', 'Best Share': 2.0}
            with patch.multiple(recorder, SCRIPTA_CONF=str(conf), RUNTIME_RAM=str(ram), RUNTIME_SD=str(sd),
                                SAVED_POOLS=str(saved), query_sgminer_pools=lambda: []), \
                    patch.object(recorder.time, 'time', return_value=NOW):
                self.assertEqual(recorder.main(), 0)
                self.assertTrue((sd / 'pool-history.json').exists(),
                                'pool-history must not delete newer SD copy when sgminer API fails')
            with patch.multiple(recorder, SCRIPTA_CONF=str(conf), RUNTIME_RAM=str(ram), RUNTIME_SD=str(sd),
                                SAVED_POOLS=str(saved), query_sgminer_pools=lambda: [pool]), \
                    patch.object(recorder.time, 'time', return_value=NOW):
                self.assertEqual(recorder.main(), 0)
                merged = json.loads((ram / 'pool-history.json').read_text())
                self.assertEqual(merged['pools']['p1']['hours'][0]['count'], 3,
                                 'pool-history must merge from strictly newer inactive SD copy')
                self.assertFalse((sd / 'pool-history.json').exists(),
                                 'pool-history cleans superseded SD copy after RAM write')
            # Corrupt sole surviving SD copy must not be deleted or overwritten by empty RAM file
            (ram / 'pool-history.json').unlink()
            (sd / 'pool-history.json').write_text('{corrupt-json')
            with patch.multiple(recorder, SCRIPTA_CONF=str(conf), RUNTIME_RAM=str(ram), RUNTIME_SD=str(sd),
                                SAVED_POOLS=str(saved), query_sgminer_pools=lambda: [pool]), \
                    patch.object(recorder.time, 'time', return_value=NOW):
                self.assertEqual(recorder.main(), 0)
                self.assertTrue((sd / 'pool-history.json').exists(), 'corrupt sole SD pool-history retained')
                self.assertFalse((ram / 'pool-history.json').exists(), 'corrupt sole SD pool-history never overwritten by fresh RAM')
            # Transient IOError on valid sole surviving SD copy must also preserve it intact
            (sd / 'pool-history.json').write_text(json.dumps(newer_sd))
            real_open = open
            def fail_sd_open(path, *args, **kwargs):
                if str(path) == str(sd / 'pool-history.json'):
                    raise OSError(5, 'simulated EIO')
                return real_open(path, *args, **kwargs)
            with patch.multiple(recorder, SCRIPTA_CONF=str(conf), RUNTIME_RAM=str(ram), RUNTIME_SD=str(sd),
                                SAVED_POOLS=str(saved), query_sgminer_pools=lambda: [pool]), \
                    patch('builtins.open', side_effect=fail_sd_open), \
                    patch.object(recorder.time, 'time', return_value=NOW):
                self.assertEqual(recorder.main(), 0)
                self.assertTrue((sd / 'pool-history.json').exists(), 'transient EIO sole SD pool-history retained')
                self.assertFalse((ram / 'pool-history.json').exists(), 'transient EIO sole SD pool-history never overwritten')

        # B) hashrate-history-recorder.py
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            ram, sd = root / 'ram', root / 'sd'
            ram.mkdir(); sd.mkdir()
            conf = root / 'scripta.conf'
            conf.write_text(json.dumps({'userChartsSaveTo': 'RAM'}))
            old_hr = {'version': 1, 'step_seconds': 60, 'max_age_seconds': 7 * 86400, 'updated': NOW - 900,
                      'boards': [{'id': 0, 'samples': [[NOW - 900, 1000]]}]}
            new_hr = {'version': 1, 'step_seconds': 60, 'max_age_seconds': 7 * 86400, 'updated': NOW - 60,
                      'boards': [{'id': 0, 'samples': [[NOW - 120, 40000], [NOW - 60, 41000]]}]}
            (ram / 'hashrate-history.json').write_text(json.dumps(old_hr))
            (sd / 'hashrate-history.json').write_text(json.dumps(new_hr))
            os.utime(str(ram / 'hashrate-history.json'), (wall_now - 120, wall_now - 120))
            os.utime(str(sd / 'hashrate-history.json'), (wall_now - 5, wall_now - 5))
            def hr_api_ok(cmd):
                if cmd == 'devs':
                    return {'DEVS': [{'ASC': 0, 'MHS 5s': 42000, 'Primary Pool': 0, 'Effective Pool': 0, 'Enabled': 'Y'}]}
                return {'POOLS': [{'POOL': 0, 'URL': 'pool.example:3334', 'Status': 'Alive', 'Stratum Active': True}]}
            with patch.multiple(hr, SCRIPTA_CONF=str(conf), RUNTIME_RAM=str(ram), RUNTIME_SD=str(sd),
                                ACCEPTED_RATES=str(root / 'missing-acc.json'), call_api=lambda cmd: None), \
                    patch.object(hr.time, 'time', return_value=NOW):
                self.assertEqual(hr.main(), 0)
                self.assertTrue((sd / 'hashrate-history.json').exists(),
                                'hashrate-history must not delete newer SD copy on API failure')
            with patch.multiple(hr, SCRIPTA_CONF=str(conf), RUNTIME_RAM=str(ram), RUNTIME_SD=str(sd),
                                ACCEPTED_RATES=str(root / 'missing-acc.json'), call_api=hr_api_ok), \
                    patch.object(hr.time, 'time', return_value=NOW):
                self.assertEqual(hr.main(), 0)
                merged = json.loads((ram / 'hashrate-history.json').read_text())
                self.assertEqual(len(merged['boards'][0]['samples']), 3,
                                 'hashrate-history must merge from strictly newer inactive SD copy')
                self.assertFalse((sd / 'hashrate-history.json').exists())
            (ram / 'hashrate-history.json').unlink()
            (sd / 'hashrate-history.json').write_text('{corrupt-hr')
            with patch.multiple(hr, SCRIPTA_CONF=str(conf), RUNTIME_RAM=str(ram), RUNTIME_SD=str(sd),
                                ACCEPTED_RATES=str(root / 'missing-acc.json'), call_api=hr_api_ok), \
                    patch.object(hr.time, 'time', return_value=NOW):
                self.assertEqual(hr.main(), 0)
                self.assertTrue((sd / 'hashrate-history.json').exists(), 'corrupt sole SD hashrate-history retained')
                self.assertFalse((ram / 'hashrate-history.json').exists(), 'corrupt sole SD hashrate-history never overwritten')

        # C) failover-history-recorder.py
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            ram, sd = root / 'ram', root / 'sd'
            ram.mkdir(); sd.mkdir()
            conf = root / 'scripta.conf'
            saved = root / 'saved-pools.json'
            assigns = root / 'board-assignments.json'
            conf.write_text(json.dumps({'userChartsSaveTo': 'RAM', 'userPersistFailoverHistory': False}))
            saved.write_text(json.dumps({'categories': []}))
            assigns.write_text('{}')
            old_fo = {'version': 1, 'updated': NOW - 900, 'max_age_seconds': 7 * 86400, 'open': {}, 'events': []}
            new_fo = {'version': 1, 'updated': NOW - 60, 'max_age_seconds': 7 * 86400, 'open': {},
                      'events': [{'board_id': 0, 'start_ts': NOW - 300, 'end_ts': NOW - 60, 'duration_seconds': 240}]}
            (ram / 'failover-events.json').write_text(json.dumps(old_fo))
            (sd / 'failover-events.json').write_text(json.dumps(new_fo))
            os.utime(str(ram / 'failover-events.json'), (wall_now - 120, wall_now - 120))
            os.utime(str(sd / 'failover-events.json'), (wall_now - 5, wall_now - 5))
            # Missing hashrate-history.json -> returns early without deleting newer SD copy!
            with patch.multiple(fo, SCRIPTA_CONF=str(conf), RUNTIME_RAM=str(ram), RUNTIME_SD=str(sd),
                                SAVED_POOLS=str(saved), ASSIGNMENTS=str(assigns)), \
                    patch.object(fo.time, 'time', return_value=NOW):
                self.assertEqual(fo.main(), 0)
                self.assertTrue((sd / 'failover-events.json').exists(),
                                'failover-history must not delete newer SD copy when hashrate-history is absent')
            (ram / 'hashrate-history.json').write_text(json.dumps({
                'boards': [{'id': 0, 'failover_active': False, 'samples': [[NOW, 42000]]}], 'pools_health': {},
            }))
            with patch.multiple(fo, SCRIPTA_CONF=str(conf), RUNTIME_RAM=str(ram), RUNTIME_SD=str(sd),
                                SAVED_POOLS=str(saved), ASSIGNMENTS=str(assigns)), \
                    patch.object(fo.time, 'time', return_value=NOW):
                self.assertEqual(fo.main(), 0)
                merged = json.loads((ram / 'failover-events.json').read_text())
                self.assertEqual(len(merged['events']), 1,
                                 'failover-history must merge from strictly newer inactive SD copy')
                self.assertFalse((sd / 'failover-events.json').exists())
            (ram / 'failover-events.json').unlink()
            (sd / 'failover-events.json').write_text('{corrupt-fo')
            with patch.multiple(fo, SCRIPTA_CONF=str(conf), RUNTIME_RAM=str(ram), RUNTIME_SD=str(sd),
                                SAVED_POOLS=str(saved), ASSIGNMENTS=str(assigns)), \
                    patch.object(fo.time, 'time', return_value=NOW):
                self.assertEqual(fo.main(), 0)
                self.assertTrue((sd / 'failover-events.json').exists(), 'corrupt sole SD failover-events retained')
                self.assertFalse((ram / 'failover-events.json').exists(), 'corrupt sole SD failover-events never overwritten')

    def test_round34_metadata_errors_and_inactive_zero_byte_clears_for_all_recorders(self):
        # across ALL THREE recorders:
        # 1) Transient lstat EIO on the sole surviving (or newer) inactive copy must abort cleanly
        # before writing active or deleting the surviving copy, even when lstat recovers immediately.
        # 2) Clearing an inactive copy to 0 bytes (newer mtime) must NEVER erase populated active history.
        # 3) Intentionally clearing the active copy to 0 bytes (newer mtime) IS preserved without
        # resurrecting older inactive history.
        import errno as _errno
        import time as _time
        hr_spec = importlib.util.spec_from_file_location('hr_rec_r34', BIN / 'hashrate-history-recorder.py')
        hr = importlib.util.module_from_spec(hr_spec)
        hr_spec.loader.exec_module(hr)
        fo_spec = importlib.util.spec_from_file_location('fo_rec_r34', BIN / 'failover-history-recorder.py')
        fo = importlib.util.module_from_spec(fo_spec)
        fo_spec.loader.exec_module(fo)
        wall_now = int(_time.time())
        real_lstat = os.lstat

        def transient_lstat_fail_once(target_path):
            state = {'tripped': False}
            def _lstat(p):
                if str(p) == str(target_path) and not state['tripped']:
                    state['tripped'] = True
                    raise OSError(_errno.EIO, 'transient metadata EIO', p)
                return real_lstat(p)
            return _lstat

        # A) pool-history-recorder.py
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            ram, sd = root / 'ram', root / 'sd'
            ram.mkdir(); sd.mkdir()
            conf, saved = root / 'scripta.conf', root / 'saved-pools.json'
            conf.write_text(json.dumps({'userPersistPoolHistory': False}))
            saved.write_text(json.dumps({'categories': [{'name': 'BLC', 'pools': [
                {'id': 'p1', 'name': 'Pool 1', 'algo': 'blake256r8', 'url': 'pool.example:3334'}]}]}))
            pool = {'URL': 'pool.example:3334', 'Accepted': 20, 'Rejected': 0,
                    'Difficulty Accepted': 2.0, 'Difficulty Rejected': 0.0,
                    'Status': 'Alive', 'Best Share': 2.0}
            populated = {'version': 2, 'updated': NOW - 300, 'pools': {
                'p1': {'name': 'Pool 1', 'category': 'BLC', 'algo': 'blake256r8', 'url': 'pool.example:3334',
                       'hours': [recorder.summarize_hour([
                           recorder.compact_sample(sample(NOW - 600, 5)),
                           recorder.compact_sample(sample(NOW - 300, 12)),
                       ])]}
            }}
            # 1) Transient lstat EIO on sole surviving SD copy -> aborts, neither writes RAM nor deletes SD
            (sd / 'pool-history.json').write_text(json.dumps(populated))
            with patch.multiple(recorder, SCRIPTA_CONF=str(conf), RUNTIME_RAM=str(ram), RUNTIME_SD=str(sd),
                                SAVED_POOLS=str(saved), query_sgminer_pools=lambda: [pool]), \
                    patch.object(recorder.os, 'lstat', side_effect=transient_lstat_fail_once(sd / 'pool-history.json')), \
                    patch.object(recorder.time, 'time', return_value=NOW):
                self.assertEqual(recorder.main(), 0)
            self.assertTrue((sd / 'pool-history.json').exists(), 'pool: transient lstat EIO must retain surviving SD copy')
            self.assertFalse((ram / 'pool-history.json').exists(), 'pool: transient lstat EIO must not overwrite RAM')

            # 2) Clearing inactive SD file to 0 bytes with newer mtime must NOT erase populated active RAM
            (ram / 'pool-history.json').write_text(json.dumps(populated))
            (sd / 'pool-history.json').write_text('')
            os.utime(str(ram / 'pool-history.json'), (wall_now - 60, wall_now - 60))
            os.utime(str(sd / 'pool-history.json'), (wall_now - 1, wall_now - 1))
            with patch.multiple(recorder, SCRIPTA_CONF=str(conf), RUNTIME_RAM=str(ram), RUNTIME_SD=str(sd),
                                SAVED_POOLS=str(saved), query_sgminer_pools=lambda: [pool]), \
                    patch.object(recorder.time, 'time', return_value=NOW):
                self.assertEqual(recorder.main(), 0)
            after_clear_inactive = json.loads((ram / 'pool-history.json').read_text())
            self.assertEqual(after_clear_inactive['pools']['p1']['hours'][0]['count'], 3,
                             'pool: newer 0-byte inactive SD copy must not erase populated active RAM history')
            self.assertFalse((sd / 'pool-history.json').exists())

            # 3) Intentional clear of active RAM (0 bytes, newer mtime) with older populated SD starts fresh
            (ram / 'pool-history.json').write_text('')
            (sd / 'pool-history.json').write_text(json.dumps(populated))
            os.utime(str(sd / 'pool-history.json'), (wall_now - 60, wall_now - 60))
            os.utime(str(ram / 'pool-history.json'), (wall_now - 1, wall_now - 1))
            with patch.multiple(recorder, SCRIPTA_CONF=str(conf), RUNTIME_RAM=str(ram), RUNTIME_SD=str(sd),
                                SAVED_POOLS=str(saved), query_sgminer_pools=lambda: [pool]), \
                    patch.object(recorder.time, 'time', return_value=NOW):
                self.assertEqual(recorder.main(), 0)
            after_clear_active = json.loads((ram / 'pool-history.json').read_text())
            self.assertEqual(after_clear_active['pools']['p1']['hours'][0]['count'], 1,
                             'pool: intentional active clear must not resurrect older SD history')

        # B) hashrate-history-recorder.py
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            ram, sd = root / 'ram', root / 'sd'
            ram.mkdir(); sd.mkdir()
            conf = root / 'scripta.conf'
            conf.write_text(json.dumps({'userChartsSaveTo': 'RAM'}))
            def hr_api_ok(cmd):
                if cmd == 'devs':
                    return {'DEVS': [{'ASC': 0, 'MHS 5s': 42000, 'Primary Pool': 0, 'Effective Pool': 0, 'Enabled': 'Y'}]}
                return {'POOLS': [{'POOL': 0, 'URL': 'pool.example:3334', 'Status': 'Alive', 'Stratum Active': True}]}
            populated_hr = {'version': 1, 'step_seconds': 60, 'max_age_seconds': 7 * 86400, 'updated': NOW - 60,
                            'boards': [{'id': 0, 'samples': [[NOW - 120, 40000], [NOW - 60, 41000]]}]}
            # 1) Transient lstat EIO on sole surviving SD copy
            (sd / 'hashrate-history.json').write_text(json.dumps(populated_hr))
            with patch.multiple(hr, SCRIPTA_CONF=str(conf), RUNTIME_RAM=str(ram), RUNTIME_SD=str(sd),
                                ACCEPTED_RATES=str(root / 'missing-acc.json'), call_api=hr_api_ok), \
                    patch.object(hr.os, 'lstat', side_effect=transient_lstat_fail_once(sd / 'hashrate-history.json')), \
                    patch.object(hr.time, 'time', return_value=NOW):
                self.assertEqual(hr.main(), 0)
            self.assertTrue((sd / 'hashrate-history.json').exists(), 'hashrate: transient lstat EIO must retain SD copy')
            self.assertFalse((ram / 'hashrate-history.json').exists(), 'hashrate: transient lstat EIO must not overwrite RAM')

            # 2) Newer 0-byte inactive SD copy preserves populated active RAM
            (ram / 'hashrate-history.json').write_text(json.dumps(populated_hr))
            (sd / 'hashrate-history.json').write_text('')
            os.utime(str(ram / 'hashrate-history.json'), (wall_now - 60, wall_now - 60))
            os.utime(str(sd / 'hashrate-history.json'), (wall_now - 1, wall_now - 1))
            with patch.multiple(hr, SCRIPTA_CONF=str(conf), RUNTIME_RAM=str(ram), RUNTIME_SD=str(sd),
                                ACCEPTED_RATES=str(root / 'missing-acc.json'), call_api=hr_api_ok), \
                    patch.object(hr.time, 'time', return_value=NOW):
                self.assertEqual(hr.main(), 0)
            self.assertEqual(len(json.loads((ram / 'hashrate-history.json').read_text())['boards'][0]['samples']), 3,
                             'hashrate: newer 0-byte inactive SD copy must not erase populated active RAM')
            self.assertFalse((sd / 'hashrate-history.json').exists())

            # 3) Intentional active clear (0-byte RAM newer than older SD) starts fresh
            (ram / 'hashrate-history.json').write_text('')
            (sd / 'hashrate-history.json').write_text(json.dumps(populated_hr))
            os.utime(str(sd / 'hashrate-history.json'), (wall_now - 60, wall_now - 60))
            os.utime(str(ram / 'hashrate-history.json'), (wall_now - 1, wall_now - 1))
            with patch.multiple(hr, SCRIPTA_CONF=str(conf), RUNTIME_RAM=str(ram), RUNTIME_SD=str(sd),
                                ACCEPTED_RATES=str(root / 'missing-acc.json'), call_api=hr_api_ok), \
                    patch.object(hr.time, 'time', return_value=NOW):
                self.assertEqual(hr.main(), 0)
            self.assertEqual(len(json.loads((ram / 'hashrate-history.json').read_text())['boards'][0]['samples']), 1,
                             'hashrate: intentional active clear must not resurrect older SD history')

        # C) failover-history-recorder.py
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            ram, sd = root / 'ram', root / 'sd'
            ram.mkdir(); sd.mkdir()
            conf = root / 'scripta.conf'
            saved = root / 'saved-pools.json'
            assigns = root / 'board-assignments.json'
            conf.write_text(json.dumps({'userChartsSaveTo': 'RAM', 'userPersistFailoverHistory': False}))
            saved.write_text(json.dumps({'categories': []}))
            assigns.write_text('{}')
            (ram / 'hashrate-history.json').write_text(json.dumps({
                'boards': [{'id': 0, 'failover_active': False, 'samples': [[NOW, 42000]]}], 'pools_health': {},
            }))
            populated_fo = {'version': 1, 'updated': NOW - 60, 'max_age_seconds': 7 * 86400, 'open': {},
                            'events': [{'board_id': 0, 'start_ts': NOW - 300, 'end_ts': NOW - 60, 'duration_seconds': 240}]}
            # 1) Transient lstat EIO on sole surviving SD copy
            (sd / 'failover-events.json').write_text(json.dumps(populated_fo))
            with patch.multiple(fo, SCRIPTA_CONF=str(conf), RUNTIME_RAM=str(ram), RUNTIME_SD=str(sd),
                                SAVED_POOLS=str(saved), ASSIGNMENTS=str(assigns)), \
                    patch.object(fo.os, 'lstat', side_effect=transient_lstat_fail_once(sd / 'failover-events.json')), \
                    patch.object(fo.time, 'time', return_value=NOW):
                self.assertEqual(fo.main(), 0)
            self.assertTrue((sd / 'failover-events.json').exists(), 'failover: transient lstat EIO must retain SD copy')
            self.assertFalse((ram / 'failover-events.json').exists(), 'failover: transient lstat EIO must not overwrite RAM')

            # 2) Newer 0-byte inactive SD copy preserves populated active RAM
            (ram / 'failover-events.json').write_text(json.dumps(populated_fo))
            (sd / 'failover-events.json').write_text('')
            os.utime(str(ram / 'failover-events.json'), (wall_now - 60, wall_now - 60))
            os.utime(str(sd / 'failover-events.json'), (wall_now - 1, wall_now - 1))
            with patch.multiple(fo, SCRIPTA_CONF=str(conf), RUNTIME_RAM=str(ram), RUNTIME_SD=str(sd),
                                SAVED_POOLS=str(saved), ASSIGNMENTS=str(assigns)), \
                    patch.object(fo.time, 'time', return_value=NOW):
                self.assertEqual(fo.main(), 0)
            self.assertEqual(len(json.loads((ram / 'failover-events.json').read_text())['events']), 1,
                             'failover: newer 0-byte inactive SD copy must not erase populated active RAM')
            self.assertFalse((sd / 'failover-events.json').exists())

            # 3) Intentional active clear (0-byte RAM newer than older SD) starts fresh
            (ram / 'failover-events.json').write_text('')
            (sd / 'failover-events.json').write_text(json.dumps(populated_fo))
            os.utime(str(sd / 'failover-events.json'), (wall_now - 60, wall_now - 60))
            os.utime(str(ram / 'failover-events.json'), (wall_now - 1, wall_now - 1))
            with patch.multiple(fo, SCRIPTA_CONF=str(conf), RUNTIME_RAM=str(ram), RUNTIME_SD=str(sd),
                                SAVED_POOLS=str(saved), ASSIGNMENTS=str(assigns)), \
                    patch.object(fo.time, 'time', return_value=NOW):
                self.assertEqual(fo.main(), 0)
            self.assertEqual(len(json.loads((ram / 'failover-events.json').read_text())['events']), 0,
                             'failover: intentional active clear must not resurrect older SD history')

    def test_round35_unreadable_config_skips_cycle_and_malformed_bools_match_ram(self):
        # across ALL FOUR recorders:
        # 1) Unreadable or corrupt scripta.conf skips the recording cycle cleanly without
        # interpreting a cleared inactive RAM copy as active or touching SD history.
        # 2) Malformed persistence settings (e.g. "false" / "invalid") consistently select RAM.
        import time as _time
        hr_spec = importlib.util.spec_from_file_location('hr_rec_r35', BIN / 'hashrate-history-recorder.py')
        hr = importlib.util.module_from_spec(hr_spec); hr_spec.loader.exec_module(hr)
        fo_spec = importlib.util.spec_from_file_location('fo_rec_r35', BIN / 'failover-history-recorder.py')
        fo = importlib.util.module_from_spec(fo_spec); fo_spec.loader.exec_module(fo)
        ck_spec = importlib.util.spec_from_file_location('ck_rec_r35', BIN / 'clock-history-recorder.py')
        ck = importlib.util.module_from_spec(ck_spec); ck_spec.loader.exec_module(ck)
        wall_now = int(_time.time())

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            ram, sd = root / 'ram', root / 'sd'
            ram.mkdir(); sd.mkdir()
            conf = root / 'scripta.conf'
            saved = root / 'saved-pools.json'
            assigns = root / 'board-assignments.json'
            saved.write_text(json.dumps({'categories': [{'name': 'BLC', 'pools': [
                {'id': 'p1', 'name': 'Pool 1', 'algo': 'blake256r8', 'url': 'pool.example:3334'}]}]}))
            assigns.write_text('{}')
            conf.write_text('{corrupt-json')

            # Populated SD + newer 0-byte cleared RAM for all 3 recorders -> corrupt config MUST skip cycle!
            sd_pool = {'version': 2, 'updated': NOW - 300, 'pools': {
                'p1': {'name': 'Pool 1', 'category': 'BLC', 'algo': 'blake256r8', 'url': 'pool.example:3334',
                       'hours': [recorder.summarize_hour([recorder.compact_sample(sample(NOW - 300, 9))])]}
            }}
            sd_hr = {'version': 1, 'step_seconds': 60, 'max_age_seconds': 7 * 86400, 'updated': NOW - 60,
                     'boards': [{'id': 0, 'samples': [[NOW - 60, 41000]]}]}
            sd_fo = {'version': 1, 'updated': NOW - 60, 'max_age_seconds': 7 * 86400, 'open': {},
                     'events': [{'board_id': 0, 'start_ts': NOW - 300, 'end_ts': NOW - 60, 'duration_seconds': 240}]}
            (sd / 'pool-history.json').write_text(json.dumps(sd_pool))
            (ram / 'pool-history.json').write_text('')
            (sd / 'hashrate-history.json').write_text(json.dumps(sd_hr))
            (ram / 'hashrate-history.json').write_text('')
            (sd / 'failover-events.json').write_text(json.dumps(sd_fo))
            (ram / 'failover-events.json').write_text('')
            for name in ('pool-history.json', 'hashrate-history.json', 'failover-events.json'):
                os.utime(str(sd / name), (wall_now - 60, wall_now - 60))
                os.utime(str(ram / name), (wall_now - 1, wall_now - 1))

            pool = {'URL': 'pool.example:3334', 'Accepted': 20, 'Rejected': 0,
                    'Difficulty Accepted': 2.0, 'Difficulty Rejected': 0.0,
                    'Status': 'Alive', 'Best Share': 2.0}
            def hr_api(cmd):
                if cmd == 'devs':
                    return {'DEVS': [{'ASC': 0, 'MHS 5s': 42000, 'Primary Pool': 0, 'Effective Pool': 0, 'Enabled': 'Y'}]}
                return {'POOLS': [{'POOL': 0, 'URL': 'pool.example:3334', 'Status': 'Alive', 'Stratum Active': True}]}

            with patch.multiple(recorder, SCRIPTA_CONF=str(conf), RUNTIME_RAM=str(ram), RUNTIME_SD=str(sd),
                                SAVED_POOLS=str(saved), query_sgminer_pools=lambda: [pool]), \
                    patch.object(recorder.time, 'time', return_value=NOW):
                self.assertEqual(recorder.main(), 0)
            self.assertEqual((ram / 'pool-history.json').read_text(), '', 'corrupt config must not populate RAM pool history')
            self.assertEqual(json.loads((sd / 'pool-history.json').read_text())['pools']['p1']['hours'][0]['count'], 1)

            with patch.multiple(hr, SCRIPTA_CONF=str(conf), RUNTIME_RAM=str(ram), RUNTIME_SD=str(sd),
                                ACCEPTED_RATES=str(root / 'missing-acc.json'), call_api=hr_api), \
                    patch.object(hr.time, 'time', return_value=NOW):
                self.assertEqual(hr.main(), 0)
            self.assertEqual((ram / 'hashrate-history.json').read_text(), '', 'corrupt config must not populate RAM hashrate')
            self.assertEqual(len(json.loads((sd / 'hashrate-history.json').read_text())['boards'][0]['samples']), 1)

            # supply a valid non-empty RAM hashrate history so failover-history-recorder would
            # genuinely write RAM failover-events.json if the strict config guard regressed!
            (ram / 'hashrate-history.json').write_text(json.dumps(sd_hr))
            with patch.multiple(fo, SCRIPTA_CONF=str(conf), RUNTIME_RAM=str(ram), RUNTIME_SD=str(sd),
                                SAVED_POOLS=str(saved), ASSIGNMENTS=str(assigns)), \
                    patch.object(fo.time, 'time', return_value=NOW):
                self.assertEqual(fo.main(), 0)
            self.assertEqual((ram / 'failover-events.json').read_text(), '', 'corrupt config must not populate RAM failover')
            self.assertEqual(len(json.loads((sd / 'failover-events.json').read_text())['events']), 1)

            # clock-history-recorder skips cycle on corrupt scripta.conf
            with patch.multiple(ck, SCRIPTA_CONF=str(conf), call_api=lambda cmd: (_ for _ in ()).throw(AssertionError('must skip before API'))):
                self.assertEqual(ck.main(), 0)

            # oversized (>262144 bytes) and hardlinked (st_nlink > 1) scripta.conf must be
            # rejected by all four recorders to match PHP bs_read_regular_file_bounded().
            oversized = root / 'oversized-scripta.conf'
            oversized.write_text('{"userChartsSaveTo":"SD","userPersistPoolHistory":true,"userPersistFailoverHistory":true,"userPersistClockHistory":true,"pad":"' + ('a' * 270000) + '"}')
            hard_base = root / 'hardlink-scripta.conf'
            hard_alias = root / 'hardlink-alias.conf'
            hard_base.write_text(json.dumps({
                'userChartsSaveTo': 'SD',
                'userPersistPoolHistory': True,
                'userPersistFailoverHistory': True,
                'userPersistClockHistory': True,
            }))
            os.link(str(hard_base), str(hard_alias))
            for bad_conf_label, bad_conf in (('oversized', oversized), ('hardlink', hard_base)):
                with patch.multiple(recorder, SCRIPTA_CONF=str(bad_conf)):
                    self.assertEqual(recorder._load_scripta_conf_strict(str(bad_conf)), ('error', None), bad_conf_label + ' pool')
                with patch.multiple(hr, SCRIPTA_CONF=str(bad_conf)):
                    self.assertEqual(hr._load_scripta_conf_strict(str(bad_conf)), ('error', None), bad_conf_label + ' hashrate')
                with patch.multiple(fo, SCRIPTA_CONF=str(bad_conf)):
                    self.assertEqual(fo._load_cfg_strict(str(bad_conf)), ('error', None), bad_conf_label + ' failover')
                with patch.multiple(ck, SCRIPTA_CONF=str(bad_conf)):
                    self.assertEqual(ck._load_scripta_conf_strict(), ('error', None), bad_conf_label + ' clock')

            # 0-byte RAM-cleared clock-history-sd-buffer.json with newer mtime must NOT
            # supersede populated SD clock-history.json in clock-history-recorder.open_runs(True).
            sd_ck_path = sd / 'clock-history.json'
            buf_ck_path = ram / 'clock-history-sd-buffer.json'
            ram_ck_path = ram / 'clock-history.json'
            ck.write_runs(str(sd_ck_path), [{'id': 'keep-sd-run', 'start_ts': NOW - 600, 'end_ts': NOW - 60, 'boards': []}], NOW - 60)
            buf_ck_path.write_text('')
            os.utime(str(sd_ck_path), (wall_now - 60, wall_now - 60))
            os.utime(str(buf_ck_path), (wall_now - 1, wall_now - 1))
            with patch.multiple(ck, SD_HISTORY=str(sd_ck_path), SD_BUFFER_HISTORY=str(buf_ck_path),
                                RAM_HISTORY=str(ram_ck_path)):
                got_runs, _legacy = ck.open_runs(True)
                self.assertEqual(len(got_runs), 1, '0-byte SD buffer must not erase populated SD clock history')
                self.assertEqual(got_runs[0]['id'], 'keep-sd-run')

            # Malformed settings ("invalid" / "false") consistently select RAM across recorders,
            # including full ck.main() destination routing.
            conf.write_text(json.dumps({
                'userAdjustableClocks': True,
                'userChartsSaveTo': 'invalid',
                'userPersistPoolHistory': 'false',
                'userPersistFailoverHistory': 'false',
                'userPersistClockHistory': 'false',
            }))
            with patch.multiple(hr, SCRIPTA_CONF=str(conf), RUNTIME_RAM=str(ram), RUNTIME_SD=str(sd)):
                self.assertEqual(hr.runtime_var_dir(), str(ram))
            with patch.multiple(recorder, SCRIPTA_CONF=str(conf), RUNTIME_RAM=str(ram), RUNTIME_SD=str(sd)):
                self.assertEqual(recorder.runtime_var_dir(), str(ram))
            with patch.multiple(fo, SCRIPTA_CONF=str(conf), RUNTIME_RAM=str(ram), RUNTIME_SD=str(sd)):
                c = fo._load_cfg()
                self.assertEqual(fo._dir_for(c, 'userPersistFailoverHistory'), str(ram))
                self.assertEqual(fo._hashrate_dir_for(c), str(ram))
            seen_persist = []
            seen_dest = []
            class _DummySvc(object):
                def record(self, *a, **kw):
                    return {'boards': {}}
            def _ck_api(cmd):
                if cmd == 'stats':
                    return {'STATS': [{'ID': 'BKLU0', 'Clock': 400, 'RequestedClock': 400, 'ReportedClock': 400,
                                       'ClockMode': 'global', 'CommandVerified': True}]}
                if cmd == 'devs':
                    return {'DEVS': [{'ASC': 0, 'Enabled': 'Y', 'Status': 'Alive', 'Temperature': 40,
                                      'MHS 5s': 50000, 'MHS av': 50000, 'Accepted': 1, 'Primary Pool': 0, 'Effective Pool': 0}]}
                return {'POOLS': [{'POOL': 0, 'URL': 'pool.example:3334'}]}
            with patch.multiple(ck, SCRIPTA_CONF=str(conf), RAM_HISTORY=str(ram_ck_path),
                                SD_HISTORY=str(sd_ck_path), SD_BUFFER_HISTORY=str(buf_ck_path),
                                MINER_OPTIONS=str(root / 'missing-opts.json'), FAN_STATE=str(root / 'missing-fan.json'),
                                Service=_DummySvc, call_api=_ck_api,
                                open_runs=lambda p: (seen_persist.append(p), ([], None))[1],
                                update_runs=lambda runs, rows, rates, now, force=False: True,
                                write_runs=lambda dst, runs, now: seen_dest.append(dst)), \
                    patch.object(ck.sys, 'argv', ['clock-history-recorder.py']):
                self.assertEqual(ck.main(), 0)
            self.assertEqual(seen_persist, [False], 'ck.main() must pass persist_sd=False for string "false"')
            self.assertEqual(seen_dest, [str(ram_ck_path)], 'ck.main() must write to RAM_HISTORY for string "false"')


if __name__ == '__main__':
    unittest.main()
