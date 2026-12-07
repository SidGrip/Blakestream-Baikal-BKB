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


if __name__ == '__main__':
    unittest.main()
