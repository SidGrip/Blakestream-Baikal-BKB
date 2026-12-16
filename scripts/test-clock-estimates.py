#!/usr/bin/env python3
"""Tests for SD-persisted, RAM-buffered per-board/algo/index clock estimates."""

import json
import os
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'overlay', 'opt', 'scripta', 'bin'))
import clock_estimates as ce


def mk_rec(board, algo, index, seconds=60.0, accepted=10, difficulty=80.0, hw=0,
           verified=True, bridge='f3970aba479665c8677b75135eb2698b'):
    return {
        'context': {
            'board': board,
            'algorithm': algo,
            'index': index,
            'clock_verified': verified,
            'bridge': bridge,
        },
        'seconds': seconds,
        'accepted': accepted,
        'difficulty': difficulty,
        'hw': hw,
    }


class ClockEstimatesTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix='bkb-clock-est-')
        self.sd = os.path.join(self.root, 'sd')
        self.ram = os.path.join(self.root, 'ram')
        os.makedirs(self.sd)
        os.makedirs(self.ram)

    def tearDown(self):
        shutil.rmtree(self.root)

    def test_milestones_1h_2w_4w_and_stop_collecting(self):
        sd_file = os.path.join(self.sd, 'clock-estimates.json')
        ram_file = os.path.join(self.ram, 'clock-estimates-live.json')

        # 59 minutes (3540s) stays RAM-only and unqualified; zero SD writes.
        t0 = 1796000000
        for i in range(59):
            state = ce.record_intervals(
                [mk_rec(1, 'Decred', 28, seconds=60.0, accepted=10, difficulty=744.0)],
                now=t0 + i * 60, sd_dir=self.sd, ram_dir=self.ram)
        entry = state['entries']['1:decred:28']
        self.assertFalse(entry['qualified'])
        self.assertFalse(entry['finalized'])
        self.assertEqual(entry['stage'], 'collecting')
        self.assertEqual(entry['seconds'], 3540.0)
        self.assertEqual(entry['accepted'], 590)
        self.assertTrue(os.path.isfile(ram_file))
        self.assertFalse(os.path.exists(sd_file), 'must not write SD before 1h milestone')

        # Minute 60 (3600s) crosses 1h milestone -> qualifies & flushes once to SD.
        t_1h = t0 + 59 * 60
        state = ce.record_intervals(
            [mk_rec(1, 'Decred', 28, seconds=60.0, accepted=10, difficulty=744.0)],
            now=t_1h, sd_dir=self.sd, ram_dir=self.ram)
        entry = state['entries']['1:decred:28']
        self.assertTrue(entry['qualified'])
        self.assertFalse(entry['finalized'])
        self.assertEqual(entry['stage'], '1h')
        self.assertAlmostEqual(entry['ghs'], 744.0 * 60 * 4.294967296 / 3600.0, places=3)
        self.assertTrue(os.path.isfile(sd_file))
        with open(sd_file) as f:
            self.assertEqual(json.load(f)['flushed'], t_1h)

        # Between 1h and 2w stays RAM-only (zero extra SD writes!).
        t_mid = t_1h + 86400
        state = ce.record_intervals(
            [mk_rec(1, 'Decred', 28, seconds=1200000.0, accepted=200000, difficulty=14880000.0)],
            now=t_mid, sd_dir=self.sd, ram_dir=self.ram)
        entry = state['entries']['1:decred:28']
        self.assertEqual(entry['stage'], '1h')
        self.assertFalse(entry['finalized'])
        with open(sd_file) as f:
            self.assertEqual(json.load(f)['flushed'], t_1h, 'no SD write between 1h and 2w')
        with open(ram_file) as f:
            self.assertEqual(json.load(f)['entries']['1:decred:28']['seconds'], 1203600.0)

        # Crossing 2 weeks (1,209,600s) advances stage to '2w' and flushes once to SD.
        t_2w = t_1h + 14 * 86400
        state = ce.record_intervals(
            [mk_rec(1, 'Decred', 28, seconds=6000.0, accepted=1000, difficulty=74400.0)],
            now=t_2w, sd_dir=self.sd, ram_dir=self.ram)
        entry = state['entries']['1:decred:28']
        self.assertEqual(entry['stage'], '2w')
        self.assertFalse(entry['finalized'])
        with open(sd_file) as f:
            sd_data = json.load(f)
        self.assertEqual(sd_data['flushed'], t_2w)
        self.assertEqual(sd_data['entries']['1:decred:28']['stage'], '2w')

        # Between 2w and 4w stays RAM-only (zero extra SD writes!).
        state = ce.record_intervals(
            [mk_rec(1, 'Decred', 28, seconds=1200000.0, accepted=200000, difficulty=14880000.0)],
            now=t_2w + 86400, sd_dir=self.sd, ram_dir=self.ram)
        self.assertEqual(state['entries']['1:decred:28']['stage'], '2w')
        with open(sd_file) as f:
            self.assertEqual(json.load(f)['flushed'], t_2w, 'no SD write between 2w and 4w')

        # Crossing 4 weeks (2,419,200s) finalizes and flushes once to SD.
        t_4w = t_1h + 28 * 86400
        state = ce.record_intervals(
            [mk_rec(1, 'Decred', 28, seconds=9600.0, accepted=1600, difficulty=119040.0)],
            now=t_4w, sd_dir=self.sd, ram_dir=self.ram)
        entry = state['entries']['1:decred:28']
        self.assertEqual(entry['stage'], '4w')
        self.assertTrue(entry['finalized'])
        final_sec = entry['seconds']
        final_ghs = entry['ghs']
        with open(sd_file) as f:
            sd_data = json.load(f)
        self.assertEqual(sd_data['flushed'], t_4w)
        self.assertTrue(sd_data['entries']['1:decred:28']['finalized'])

        # Once finalized, further intervals for 1:decred:28 stop collecting completely (no RAM or SD updates!).
        ram_mtime_before = os.stat(ram_file).st_mtime_ns
        sd_mtime_before = os.stat(sd_file).st_mtime_ns
        state = ce.record_intervals(
            [mk_rec(1, 'Decred', 28, seconds=600.0, accepted=100, difficulty=99999.0)],
            now=t_4w + 3600, sd_dir=self.sd, ram_dir=self.ram)
        self.assertEqual(state['entries']['1:decred:28']['seconds'], final_sec)
        self.assertEqual(state['entries']['1:decred:28']['ghs'], final_ghs)
        self.assertEqual(state['updated'], t_4w)
        self.assertEqual(os.stat(ram_file).st_mtime_ns, ram_mtime_before, 'finalized entry does not rewrite RAM')
        self.assertEqual(os.stat(sd_file).st_mtime_ns, sd_mtime_before, 'finalized entry does not rewrite SD')

        # Switching to a different index on the same board still collects without disturbing finalized 1:decred:28.
        state = ce.record_intervals(
            [mk_rec(1, 'Decred', 24, seconds=3600.0, accepted=500, difficulty=38000.0)],
            now=t_4w + 7200, sd_dir=self.sd, ram_dir=self.ram)
        self.assertTrue(state['entries']['1:decred:24']['qualified'])
        self.assertEqual(state['entries']['1:decred:24']['stage'], '1h')
        self.assertEqual(state['entries']['1:decred:28']['ghs'], final_ghs)

    def test_reboot_recovery_and_shutdown_flush(self):
        t0 = 1796100000
        # Accumulate qualified entry + extra RAM-only work, then force shutdown flush.
        ce.record_intervals(
            [mk_rec(2, 'sia', 30, seconds=3600.0, accepted=240, difficulty=22800.0)],
            now=t0, sd_dir=self.sd, ram_dir=self.ram)
        ce.record_intervals(
            [mk_rec(2, 'sia', 30, seconds=300.0, accepted=20, difficulty=1900.0)],
            now=t0 + 300, sd_dir=self.sd, ram_dir=self.ram)
        ce.flush_to_sd(now=t0 + 305, sd_dir=self.sd, ram_dir=self.ram)

        # Simulate reboot (wipe RAM dir completely).
        shutil.rmtree(self.ram)
        os.makedirs(self.ram)

        # Next tick continues accumulating from SD state instead of resetting to 0.
        state = ce.record_intervals(
            [mk_rec(2, 'sia', 30, seconds=60.0, accepted=5, difficulty=380.0)],
            now=t0 + 400, sd_dir=self.sd, ram_dir=self.ram)
        entry = state['entries']['2:sia:30']
        self.assertEqual(entry['seconds'], 3960.0)
        self.assertEqual(entry['accepted'], 265)
        self.assertTrue(entry['qualified'])

    def test_unverified_and_low_share_count_guards(self):
        t0 = 1796200000
        # Unverified clock intervals ignored completely.
        state = ce.record_intervals(
            [mk_rec(0, 'blakecoin', 30, seconds=3600.0, accepted=500, difficulty=52000.0, verified=False)],
            now=t0, sd_dir=self.sd, ram_dir=self.ram)
        self.assertEqual(state['entries'], {})

        # 3600s with only 49 shares stays unqualified until 50th share arrives.
        state = ce.record_intervals(
            [mk_rec(0, 'Blakecoin', 30, seconds=3600.0, accepted=49, difficulty=52000.0)],
            now=t0 + 60, sd_dir=self.sd, ram_dir=self.ram)
        self.assertFalse(state['entries']['0:blake256r8:30']['qualified'])
        state = ce.record_intervals(
            [mk_rec(0, 'blake256r8', 30, seconds=60.0, accepted=1, difficulty=860.0)],
            now=t0 + 120, sd_dir=self.sd, ram_dir=self.ram)
        self.assertTrue(state['entries']['0:blake256r8:30']['qualified'])

    def test_reset_board(self):
        t0 = 1796300000
        ce.record_intervals(
            [mk_rec(0, 'blake256r8', 30, seconds=3600.0, accepted=240, difficulty=52000.0),
             mk_rec(1, 'decred', 28, seconds=3600.0, accepted=240, difficulty=44000.0)],
            now=t0, sd_dir=self.sd, ram_dir=self.ram)
        state = ce.reset_estimates(board=0, now=t0 + 10, sd_dir=self.sd, ram_dir=self.ram)
        self.assertNotIn('0:blake256r8:30', state['entries'])
        self.assertIn('1:decred:28', state['entries'])

    def test_wall_clock_rollback_preserves_ram_progress_via_revision(self):
        # Regression: NTP rollback after SD write must not discard RAM progress.
        t0 = 1796400000
        ce.record_intervals(
            [mk_rec(0, 'decred', 20, seconds=3600.0, accepted=120, difficulty=36000.0)],
            now=t0, sd_dir=self.sd, ram_dir=self.ram)
        # Wall clock jumps backward by 1 hour; RAM progress must still advance via revision.
        state = ce.record_intervals(
            [mk_rec(0, 'decred', 20, seconds=300.0, accepted=20, difficulty=3000.0)],
            now=t0 - 3600, sd_dir=self.sd, ram_dir=self.ram)
        self.assertEqual(state['entries']['0:decred:20']['seconds'], 3900.0)
        self.assertGreater(state['revision'], state['flushed_revision'])
        # Next tick still keeps 3900s + 60s instead of reverting to SD's 3600s.
        state2 = ce.record_intervals(
            [mk_rec(0, 'decred', 20, seconds=60.0, accepted=5, difficulty=600.0)],
            now=t0 - 3540, sd_dir=self.sd, ram_dir=self.ram)
        self.assertEqual(state2['entries']['0:decred:20']['seconds'], 3960.0)

    def test_failed_milestone_sd_write_retries_and_stage_behind_flushes(self):
        # Regression: live .253 upgrade-boundary gap.
        t0 = 1796500000
        real_write = ce._write_atomic
        fail_sd = {'boom': True}

        def flaky_write(path, state, sync=False):
            if sync and fail_sd['boom']:
                raise OSError('simulated SD write failure')
            return real_write(path, state, sync=sync)

        ce._write_atomic = flaky_write
        try:
            with self.assertRaises(OSError):
                ce.record_intervals(
                    [mk_rec(1, 'sia', 25, seconds=3600.0, accepted=120, difficulty=21600.0)],
                    now=t0, sd_dir=self.sd, ram_dir=self.ram)
            self.assertFalse(os.path.exists(os.path.join(self.sd, 'clock-estimates.json')))
            ram_data = json.load(open(os.path.join(self.ram, 'clock-estimates-live.json')))
            self.assertTrue(ram_data['pending_sd_flush'])
            self.assertEqual(ram_data['entries']['1:sia:25']['stage'], '1h')

            # Once SD recovers, next tick retries and flushes the pending 1h milestone to SD!
            fail_sd['boom'] = False
            ce.record_intervals(
                [mk_rec(1, 'sia', 25, seconds=60.0, accepted=2, difficulty=360.0)],
                now=t0 + 60, sd_dir=self.sd, ram_dir=self.ram)
            self.assertTrue(os.path.exists(os.path.join(self.sd, 'clock-estimates.json')))
            sd_data = json.load(open(os.path.join(self.sd, 'clock-estimates.json')))
            self.assertEqual(sd_data['entries']['1:sia:25']['stage'], '1h')
            self.assertFalse(sd_data['pending_sd_flush'])
        finally:
            ce._write_atomic = real_write

        # Upgrade-boundary case: SD has pre-1h entry (900s), RAM already has 1h (9000s) -> flushes to SD.
        sd_old = {
            'version': 1, 'updated': t0 + 100, 'flushed': t0 + 100,
            'entries': {'2:decred:20': {
                'board': 2, 'algo': 'decred', 'clock_index': 20,
                'seconds': 900.0, 'difficulty': 9000.0, 'accepted': 100, 'hw': 0,
            }},
        }
        ram_ahead = {
            'version': 1, 'updated': t0 + 200, 'flushed': t0 + 100,
            'entries': {'2:decred:20': {
                'board': 2, 'algo': 'decred', 'clock_index': 20,
                'seconds': 9000.0, 'difficulty': 90000.0, 'accepted': 1000, 'hw': 0,
            }},
        }
        with open(os.path.join(self.sd, 'clock-estimates.json'), 'w') as f:
            json.dump(sd_old, f)
        with open(os.path.join(self.ram, 'clock-estimates-live.json'), 'w') as f:
            json.dump(ram_ahead, f)
        ce.record_intervals([], now=t0 + 260, sd_dir=self.sd, ram_dir=self.ram)
        sd_after = json.load(open(os.path.join(self.sd, 'clock-estimates.json')))
        self.assertEqual(sd_after['entries']['2:decred:20']['stage'], '1h')
        self.assertGreaterEqual(sd_after['entries']['2:decred:20']['seconds'], 9000.0)

    def test_per_board_estimate_eligibility_with_idle_or_missing_sibling(self):
        # Regression: idle (SentClockIndex=0) or missing board 0
        # must NOT block healthy boards 1 & 2 from producing estimate_records.
        import measured_rates as mr

        meta = {'salt': '0' * 32, 'board_ids': {'0': 'a', '1': 'b', '2': 'c'}}
        fw = {'chip_md5': 'f' * 32, 'at': 100}
        cfg = {'userAutoFan': False}
        opts = [{'key': 'baikal-fan', 'value': '70'}]
        mconf = {'pools': [{'url': 'stratum+tcp://127.0.0.1:3332', 'user': 'w'}]}

        def mk_api(t, drop_b0=False, b0_idx=0):
            stats, devs = [], []
            for b in range(3):
                if drop_b0 and b == 0:
                    continue
                idx = b0_idx if b == 0 else 20
                stats.append({
                    'ID': 'BKLU%d' % b, 'Algo': 'Decred', 'ClockMode': 'individual',
                    'ExperimentalClock': True, 'CommandVerified': (b != 0),
                    'SentClockIndex': idx, 'RequestedClockIndex': idx, 'RequestedClock': 400,
                    'StartupSuccessCount': 64, 'Chip Count': 64, 'FanPercent': 70,
                    'DiagPid': 100, 'DiagStartUnix': 50, 'DiagHostSha256': '1' * 64,
                    'DiagStatEpoch': 1, 'ClockGeneration': 1, 'DiagRouteEpoch': 1, 'DiagEnableEpoch': 1,
                    'DiagShareSnapValid': 1, 'DiagDeviceElapsedValid': 1,
                    'DiagDeviceElapsed': float(t - 1000), 'DiagSnapMonoUs': (t - 1000) * 1000000,
                    'DiagAccepted': (t - 1000) * 2, 'DiagDiffAccepted': float((t - 1000) * 16),
                    'DiagRejected': 0, 'DiagHwErrors': 0,
                    'GlobalClockPending': False, 'GlobalClockInflight': False,
                    'ClockRetryPending': False, 'ClockReapplyPending': False,
                })
                devs.append({
                    'ASC': b, 'Enabled': 'N' if b == 0 else 'Y', 'Status': 'Alive',
                    'Temperature': 40.0, 'Effective Pool': 0,
                })
            pools = {'POOLS': [{'POOL': 0, 'URL': 'stratum+tcp://127.0.0.1:3332', 'User': 'w'}]}
            return {'STATS': stats}, {'DEVS': devs}, pools

        for drop_b0 in (False, True):
            runtime = {}
            hist_recs, est_recs = [], []
            for t in range(1060, 1421, 60):
                st, dv, pl = mk_api(t, drop_b0=drop_b0, b0_idx=0)
                samples = mr.samples_from_api(st, st, dv, pl, cfg, opts, fw, mconf, meta, t, 'boot-1')
                self.assertFalse(samples['1']['history_verified'])
                self.assertTrue(samples['1']['estimate_verified'])
                self.assertTrue(samples['2']['estimate_verified'])
                hist_recs.extend(mr.reduce_samples(meta, runtime, samples, estimate_records=est_recs))
            self.assertEqual(hist_recs, [])
            self.assertGreaterEqual(len(est_recs), 4)
            boards_seen = set(r['context']['board'] for r in est_recs)
            self.assertEqual(boards_seen, set([1, 2]))

    def test_service_clear_propagates_clock_estimate_reset_error(self):
        # Regression: failed clock_estimates reset must fail Service.command('clear').
        import measured_rate_service as mrs

        root = tempfile.mkdtemp(prefix='bkb-svc-err-')
        try:
            os.makedirs(os.path.join(root, 'run/blakestream'))
            os.makedirs(os.path.join(root, 'opt/scripta/var'))
            os.makedirs(os.path.join(root, 'opt/scripta/etc'))
            svc = mrs.Service(root=root)
            orig_reset = mrs.clock_estimates.reset_estimates
            def fail_reset(*args, **kwargs):
                raise OSError('sd-readonly')
            mrs.clock_estimates.reset_estimates = fail_reset
            try:
                with self.assertRaises(OSError):
                    svc.command('clear', now=1796600000)
            finally:
                mrs.clock_estimates.reset_estimates = orig_reset
        finally:
            shutil.rmtree(root, ignore_errors=True)

    def test_extreme_overflow_values_do_not_crash_replica_fallback(self):
        # Regression: 1e308 / overflowing values in one replica must not crash
        # _read_state_file or prevent fallback to the healthy replica.
        t0 = 1796700000
        ce.record_intervals(
            [mk_rec(1, 'decred', 20, seconds=3600.0, accepted=120, difficulty=36000.0)],
            now=t0, sd_dir=self.sd, ram_dir=self.ram)
        ram_file = os.path.join(self.ram, 'clock-estimates-live.json')
        sd_file = os.path.join(self.sd, 'clock-estimates.json')
        self.assertTrue(os.path.isfile(sd_file))

        # Corrupt RAM top-level metadata with 1e308 -> loader falls back cleanly to healthy SD replica.
        with open(ram_file, 'w') as f:
            json.dump({
                'version': 1, 'revision': 1e308, 'updated': 1e308, 'started': 0, 'flushed': 0,
                'entries': {'1:decred:20': {'board': 1e308, 'algo': 'decred', 'clock_index': 20,
                                            'seconds': 1e308, 'difficulty': 1e308, 'accepted': 1e308}},
            }, f)
        loaded, _, _ = ce._load_best_state(sd_file, ram_file)
        self.assertIn('1:decred:20', loaded['entries'])
        self.assertTrue(loaded['entries']['1:decred:20']['qualified'])

        # Corrupt a single entry with 1e308 / fractional board in a newer RAM file -> bad entry skipped,
        # healthy entry preserved without crashing.
        with open(ram_file, 'w') as f:
            json.dump({
                'version': 1, 'revision': 50, 'flushed_revision': 1, 'started': t0, 'updated': t0 + 60, 'flushed': t0,
                'entries': {
                    '0:blake256r8:30': {'board': 0, 'algo': 'blake256r8', 'clock_index': 30,
                                        'seconds': 1e308, 'difficulty': 1e308, 'accepted': 100},
                    '1:decred:20': {'board': 1.5, 'algo': 'decred', 'clock_index': 20,
                                    'seconds': 3600, 'difficulty': 36000, 'accepted': 100},
                    '2:sia:25': {'board': 2, 'algo': 'sia', 'clock_index': 25,
                                 'seconds': 3600.0, 'difficulty': 21000.0, 'accepted': 100},
                },
            }, f)
        loaded2, _, _ = ce._load_best_state(sd_file, ram_file)
        self.assertNotIn('0:blake256r8:30', loaded2['entries'])
        self.assertNotIn('1:decred:20', loaded2['entries'])
        self.assertIn('2:sia:25', loaded2['entries'])
        self.assertTrue(loaded2['entries']['2:sia:25']['qualified'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
