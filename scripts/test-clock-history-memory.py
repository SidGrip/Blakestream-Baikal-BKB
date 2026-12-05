#!/usr/bin/env python3
"""Compare a full week's recorder memory in isolated child interpreters."""
from __future__ import print_function
import hashlib
import json
import os
import resource
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RECORDER = os.path.join(ROOT, 'overlay/opt/scripta/bin/clock-history-recorder.py')
try:
    import importlib.util
except ImportError:
    import imp
    recorder = imp.load_source('clock_memory', RECORDER)
else:
    spec = importlib.util.spec_from_file_location('clock_memory', RECORDER)
    recorder = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(recorder)


def sample(t):
    return dict(t=t, c=400, rc=400, cc=400, fcc=240, scc=30, xp=1, pi=30,
                pid=1234, hs='a' * 64, ds=1, re=2, ee=0, cv=1, cm='global',
                rec=40, cut=55, fan=75, fm='auto', prof='global:400:40:55:75:auto',
                tmp=40.0, m5=56000.0, ma=56000.0, a=t, da=float(t * 32),
                de=t, se=1, cg=1, en=1, r=0, hw=0, u=26.0, pp=0, ep=0,
                fo=False, st='Alive', ls=t, pool='pool.example:3334')


def write_week_fixture(path):
    history = recorder.empty_history()
    history['boards'] = [
        {'id': bid, 'samples': [sample(1000000 + i * 60) for i in range(10081)]}
        for bid in range(3)
    ]
    with open(path, 'w') as handle:
        json.dump(history, handle, separators=(',', ':'))


class ClockHistoryMemory(unittest.TestCase):
    def test_batched_atomic_output_and_interrupted_write(self):
        directory = tempfile.mkdtemp(prefix='clock batches ')
        original_dumps = json.dumps
        try:
            path = os.path.join(directory, 'history.json')
            for count in (0, 1, 127, 128, 129, 257):
                data = {'boards': [{'samples': [sample(i) for i in range(count)]}],
                        'label': 'quotes " and slash \\'}
                recorder.write_json_atomic(path, data)
                with open(path) as handle:
                    self.assertEqual(json.load(handle), data)
            with open(path, 'rb') as handle:
                previous = handle.read()
            calls = [0]

            def fail_second_batch(*args, **kwargs):
                calls[0] += 1
                if calls[0] == 4:
                    raise RuntimeError('interrupted batch')
                return original_dumps(*args, **kwargs)

            json.dumps = fail_second_batch
            with self.assertRaises(RuntimeError):
                recorder.write_json_atomic(path, data)
            with open(path, 'rb') as handle:
                self.assertEqual(handle.read(), previous)
            self.assertEqual(os.listdir(directory), ['history.json'])
        finally:
            json.dumps = original_dumps
            shutil.rmtree(directory)

    def test_clock_changes_freeze_old_telemetry_and_archive_legacy_history(self):
        directory = tempfile.mkdtemp(prefix='clock runs ')
        names = ['SCRIPTA_CONF', 'MINER_OPTIONS', 'FAN_STATE', 'RAM_HISTORY',
                 'SD_HISTORY', 'SD_BUFFER_HISTORY', 'call_api', 'Service']
        saved = dict((name, getattr(recorder, name)) for name in names)
        original_time = recorder.time.time
        now = [1800000000]
        calls = []

        class FakeService(object):
            def record(self, *args, **kwargs):
                calls.append(True)
                return {'boards': {'0': {'15m': {'valid': True, 'ghs': 60.0}}}}

        devs = [{'ASC': bid, 'Enabled': 'Y', 'Accepted': 100, 'Temperature': 40,
                 'Device Elapsed': 500, 'Hardware Errors': 2} for bid in range(3)]
        stats = [{'ID': 'BKLU%d' % bid, 'ClockMode': 'global', 'CommandVerified': True,
                  'SentClockIndex': 30, 'DiagPid': 100} for bid in range(3)]
        responses = {'devs': {'DEVS': devs}, 'stats': {'STATS': stats}, 'pools': {}}

        def read(path):
            with open(path, 'rb') as handle:
                return handle.read()

        try:
            for name in names[:6]:
                setattr(recorder, name, os.path.join(directory, name + '.json'))
            recorder.call_api = responses.get
            recorder.Service = FakeService
            recorder.time.time = lambda: now[0]
            for sd in (False, True):
                del calls[:]
                for name in ('RAM_HISTORY', 'SD_HISTORY', 'SD_BUFFER_HISTORY'):
                    recorder._try_remove(getattr(recorder, name))
                with open(recorder.SCRIPTA_CONF, 'w') as handle:
                    json.dump({'userAdjustableClocks': True, 'userPersistClockHistory': sd}, handle)
                target = recorder.SD_HISTORY if sd else recorder.RAM_HISTORY
                old_path = recorder.SD_BUFFER_HISTORY if sd else target
                legacy = b'{"version":2,"boards":[{"id":0,"samples":[{"t":9,"tmp":24}]}]}'
                with open(old_path, 'wb') as handle:
                    handle.write(legacy)
                stats[1].update(SentClockIndex=30, CommandVerified=True)
                devs[0].update(Accepted=100, Temperature=40)
                self.assertEqual(recorder.main(), 0)
                archive = os.path.join(directory, 'clock-history-legacy-%s.json' %
                                       hashlib.sha256(legacy).hexdigest())
                self.assertEqual(read(archive), legacy)
                first = read(target)
                self.assertEqual(len(json.loads(first)['runs']), 1)
                now[0] += 599
                devs[0].update(Accepted=120, Temperature=44)
                stats[0]['FanPercent'] = 75
                self.assertEqual(recorder.main(), 0)
                self.assertEqual(read(target), first, 'no history write before ten minutes')
                now[0] += 1
                self.assertEqual(recorder.main(), 0)
                stable = json.loads(read(target))['runs']
                self.assertEqual(len(stable), 1)
                old = stable[0]
                row = old['boards'][0]
                self.assertEqual(row['summary']['count'], 2)
                self.assertEqual(row['summary']['accepted_delta'], 20)
                self.assertEqual(row['summary']['min_temp'], 40)
                self.assertEqual(row['summary']['max_temp'], 44)
                self.assertEqual(row['rate_15m'], 60)
                self.assertEqual(row['fan'], 75)

                now[0] += 60
                stats[1].update(SentClockIndex=27, CommandVerified=False)
                self.assertEqual(recorder.main(), 0)
                self.assertEqual(json.loads(read(target))['runs'], stable)
                stats[1]['CommandVerified'] = True
                devs[0].update(Accepted=130, Temperature=50)
                self.assertEqual(recorder.main(), 0)
                changed = json.loads(read(target))['runs']
                self.assertEqual(len(changed), 2)
                self.assertEqual(changed[0]['boards'], old['boards'])
                self.assertEqual(changed[0]['end_ts'], changed[1]['start_ts'])
                self.assertEqual(changed[1]['boards'][0]['summary']['count'], 1)
                self.assertEqual(changed[1]['clocks'][1], [1, 'index', 27])
                self.assertEqual(changed[1]['boards'][0]['tmp'], 50)
                self.assertEqual(len(calls), 5, 'measured work collects on every tick')
                if sd:
                    self.assertFalse(os.path.exists(recorder.SD_BUFFER_HISTORY))
        finally:
            recorder.time.time = original_time
            for name, value in saved.items():
                setattr(recorder, name, value)
            shutil.rmtree(directory)

    def test_full_week_round_trip_and_peak_memory(self):
        directory = tempfile.mkdtemp(prefix='clock memory ')
        try:
            path = os.path.join(directory, 'history.json')
            # Fixture allocation must not inflate a child's inherited RSS peak.
            subprocess.check_call([sys.executable, __file__, '--seed', path])
            results = {}
            for mode in ('plain', 'compact'):
                output = subprocess.check_output([sys.executable, __file__, '--profile', path, mode])
                results[mode] = json.loads(output.decode('utf-8'))
            self.assertLess(results['compact']['peak_kib'], results['plain']['peak_kib'] * 0.8)
            with open(path + '.plain') as handle:
                expected = json.load(handle)
            with open(path + '.compact') as handle:
                self.assertEqual(json.load(handle), expected)
            self.assertEqual([len(b['samples']) for b in expected['boards']], [10081] * 3)
            print('Week peak RSS KiB: %s' % json.dumps(results, sort_keys=True))
        finally:
            shutil.rmtree(directory)

    def test_compact_samples_keep_unknown_fields_and_rate_boundaries(self):
        source = [sample(1000 + i * 60) for i in range(16)]
        source[0]['future_field'] = {'text': 'quoted " text', 'values': [1, True, None]}
        compact = json.loads(json.dumps(source), object_hook=recorder.compact_sample_hook())
        self.assertTrue(all(isinstance(s, recorder.HistorySample) for s in compact))
        encoded = json.dumps(compact, default=recorder.encode_history_sample)
        self.assertEqual(json.loads(encoded), source)
        self.assertEqual(recorder.accepted_work_rate(compact, 900),
                         recorder.accepted_work_rate(source, 900))
        self.assertIs(compact[1].fields, compact[2].fields)
        self.assertIs(compact[1].get('pool'), compact[2].get('pool'))
        self.assertEqual(compact[0].get('missing', 42), 42)
        self.assertEqual(recorder.compact_sample_hook()({'id': 1}), {'id': 1})

    def test_fan_state_path_matches_fan_controller_and_records_mode(self):
        fan_path = os.path.join(ROOT, 'overlay/opt/scripta/bin/fan-controller.py')
        try:
            import importlib.util as _iu
            _spec = _iu.spec_from_file_location('fan_ctl_check', fan_path)
            fan_mod = _iu.module_from_spec(_spec)
            _spec.loader.exec_module(fan_mod)
        except ImportError:
            import imp as _imp
            fan_mod = _imp.load_source('fan_ctl_check', fan_path)
        self.assertEqual(recorder.FAN_STATE, fan_mod.STATE)
        self.assertEqual(recorder.FAN_STATE, '/run/blakestream-control/fan-control-state.json')

        directory = tempfile.mkdtemp(prefix='clock fan ')
        names = ['SCRIPTA_CONF', 'MINER_OPTIONS', 'FAN_STATE', 'RAM_HISTORY',
                 'SD_HISTORY', 'SD_BUFFER_HISTORY', 'call_api', 'Service']
        saved = dict((name, getattr(recorder, name)) for name in names)
        now = int(time.time())

        class FakeService(object):
            def record(self, *args, **kwargs):
                return None

        responses = {
            'devs': {'DEVS': [{'ASC': 0, 'Enabled': 'Y', 'Status': 'Alive', 'Temperature': 62.0}]},
            'stats': {'STATS': [{'ID': 'BKLU0', 'ClockMode': 'global', 'RequestedClock': 400,
                                'CommandVerified': True, 'SentClockIndex': 30}]},
            'pools': {'POOLS': []},
        }
        try:
            for name in names[:6]:
                setattr(recorder, name, os.path.join(directory, name + '.json'))
            recorder.call_api = responses.get
            recorder.Service = FakeService
            with open(recorder.SCRIPTA_CONF, 'w') as handle:
                json.dump({'userAdjustableClocks': True, 'userAutoFan': True, 'userPersistClockHistory': False}, handle)
            with open(recorder.MINER_OPTIONS, 'w') as handle:
                json.dump([{'key': 'baikal-fan', 'value': '70'}], handle)
            with open(recorder.FAN_STATE, 'w') as handle:
                json.dump({'enabled': True, 'mode': 'emergency', 'fan': 100, 'emergency': True}, handle)
            self.assertEqual(recorder.main(), 0)
            with open(recorder.RAM_HISTORY) as handle:
                latest = json.load(handle)['runs'][0]['boards'][0]
            self.assertEqual(latest['fm'], 'emergency')
            self.assertEqual(latest['fan'], 100)
        finally:
            for name, value in saved.items():
                setattr(recorder, name, value)
            shutil.rmtree(directory)

    def test_idle_board_does_not_block_active_clock_history_and_splits_when_enabled(self):
        directory = tempfile.mkdtemp(prefix='clock idle ')
        names = ['SCRIPTA_CONF', 'MINER_OPTIONS', 'FAN_STATE', 'RAM_HISTORY',
                 'SD_HISTORY', 'SD_BUFFER_HISTORY', 'call_api', 'Service']
        saved = dict((name, getattr(recorder, name)) for name in names)
        original_time = recorder.time.time
        now = [1800000000]

        class FakeService(object):
            def record(self, *args, **kwargs):
                return {'boards': {'0': {'15m': {'valid': True, 'ghs': 56.0}}}}

        devs = [
            {'ASC': 0, 'Enabled': 'Y', 'Status': 'Alive', 'Accepted': 100, 'Temperature': 38, 'Device Elapsed': 500},
            {'ASC': 1, 'Enabled': 'Y', 'Status': 'Alive', 'Accepted': 110, 'Temperature': 42, 'Device Elapsed': 500},
            {'ASC': 2, 'Enabled': 'N', 'Status': 'Alive', 'Accepted': 0, 'Temperature': 0, 'Device Elapsed': 500},
        ]
        stats = [
            {'ID': 'BKLU0', 'ClockMode': 'global', 'CommandVerified': True, 'SentClockIndex': 30, 'DiagPid': 200, 'GlobalClockPending': False},
            {'ID': 'BKLU1', 'ClockMode': 'global', 'CommandVerified': True, 'SentClockIndex': 30, 'DiagPid': 200, 'GlobalClockPending': False},
            {'ID': 'BKLU2', 'ClockMode': 'global', 'CommandVerified': False, 'SentClockIndex': 0, 'DiagPid': 200, 'GlobalClockPending': False, 'ClockRetryPending': True},
        ]
        responses = {'devs': {'DEVS': devs}, 'stats': {'STATS': stats}, 'pools': {'POOLS': []}}
        try:
            for name in names[:6]:
                setattr(recorder, name, os.path.join(directory, name + '.json'))
            recorder.call_api = responses.get
            recorder.Service = FakeService
            recorder.time.time = lambda: now[0]
            with open(recorder.SCRIPTA_CONF, 'w') as handle:
                json.dump({'userAdjustableClocks': True, 'userPersistClockHistory': False}, handle)

            # GlobalClockPending still blocks recording even on active boards.
            stats[0]['GlobalClockPending'] = True
            self.assertEqual(recorder.main(), 0)
            self.assertFalse(os.path.exists(recorder.RAM_HISTORY))
            stats[0]['GlobalClockPending'] = False

            def read_text(path):
                with open(path) as handle:
                    return handle.read()

            # Active boards verified + Board 2 idle records a compact run.
            self.assertEqual(recorder.main(), 0)
            runs = json.loads(read_text(recorder.RAM_HISTORY))['runs']
            self.assertEqual(len(runs), 1)
            self.assertEqual(runs[0]['clocks'], [[0, 'index', 30], [1, 'index', 30], [2, 'idle', 0]])
            self.assertEqual([b['en'] for b in runs[0]['boards']], [1, 1, 0])
            self.assertEqual(runs[0]['boards'][0]['rate_15m'], 56.0)
            self.assertIsNone(runs[0]['boards'][2]['rate_15m'])

            # An enabled board with an assigned but unavailable pool is still
            # excluded from global clock verification by the driver.
            devs[2].update(Enabled='Y', **{'Primary Pool': 1, 'Effective Pool': -1})

            # 10-minute refresh updates the same idle-board run.
            now[0] += 600
            devs[0]['Accepted'] = 220
            self.assertEqual(recorder.main(), 0)
            runs = json.loads(read_text(recorder.RAM_HISTORY))['runs']
            self.assertEqual(len(runs), 1)
            self.assertEqual(runs[0]['boards'][0]['summary']['count'], 2)
            self.assertEqual(runs[0]['boards'][0]['summary']['accepted_delta'], 120)
            self.assertEqual(runs[0]['boards'][2]['en'], 0)

            # Restoring Board 2's route and verifying its clock opens a new run.
            now[0] += 60
            devs[2]['Effective Pool'] = 1
            stats[2].update(CommandVerified=True, SentClockIndex=30, ClockRetryPending=False)
            self.assertEqual(recorder.main(), 0)
            runs = json.loads(read_text(recorder.RAM_HISTORY))['runs']
            self.assertEqual(len(runs), 2)
            self.assertEqual(runs[1]['clocks'], [[0, 'index', 30], [1, 'index', 30], [2, 'index', 30]])

            # All boards disabled must not record a new run.
            now[0] += 60
            for d in devs:
                d['Enabled'] = 'N'
            before_text = read_text(recorder.RAM_HISTORY)
            self.assertEqual(recorder.main(), 0)
            self.assertEqual(read_text(recorder.RAM_HISTORY), before_text)
        finally:
            recorder.time.time = original_time
            for name, value in saved.items():
                setattr(recorder, name, value)
            shutil.rmtree(directory)


if __name__ == '__main__':
    if len(sys.argv) == 3 and sys.argv[1] == '--seed':
        write_week_fixture(sys.argv[2])
    elif len(sys.argv) == 4 and sys.argv[1] == '--profile':
        path, mode = sys.argv[2:]
        data = recorder.load_json(path, {}, compact=(mode == 'compact'))
        recorder.write_json_atomic(path + '.' + mode, data)
        print(json.dumps({'peak_kib': resource.getrusage(resource.RUSAGE_SELF).ru_maxrss}))
    else:
        unittest.main(verbosity=2)
