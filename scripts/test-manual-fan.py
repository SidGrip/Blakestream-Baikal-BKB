#!/usr/bin/env python3
import os
import runpy
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.path.join(ROOT, 'overlay', 'opt', 'scripta', 'bin')


class ManualFanTests(unittest.TestCase):
    def test_curve_defaults_and_saved_values(self):
        fan = runpy.run_path(os.path.join(BIN, 'fan-controller.py'))
        saved = {}
        fan['load_config'].__globals__['load_json'] = lambda path, default: [] if path.endswith('miner.options.json') else saved
        cfg = fan['load_config']()
        self.assertEqual([cfg[k] for k in ('min_fan', 'target_temp', 'mid_fan', 'mid_temp', 'full_temp')],
                         [40, 36, 75, 43, 50])
        saved.update(userAutoFanMin=30, userAutoFanTarget=35, userAutoFanMidFan=65,
                     userAutoFanMidTemp=42, userAutoFanFull=49)
        cfg = fan['load_config']()
        self.assertEqual([cfg[k] for k in ('min_fan', 'target_temp', 'mid_fan', 'mid_temp', 'full_temp')],
                         [30, 35, 65, 42, 49])
        for value in (-1, 0, 19, 20):
            saved.update(userAutoFanTarget=value, userAutoFanMidTemp=value)
            cfg = fan['load_config']()
            self.assertEqual(cfg['target_temp'], 20)
            self.assertGreater(cfg['mid_temp'], cfg['target_temp'])
        self.assertEqual(fan['parse_baikal_options'](''), (40, 55))
        self.assertEqual(fan['parse_baikal_options']('400:40:120'), (40, 99))
        runtime = runpy.run_path(os.path.join(BIN, 'build-miner-runtime.py'))
        self.assertEqual(runtime['normalize_baikal_options']('400:40:120'), '400:40:99')

    def test_queued_countdown_keeps_its_start_until_acknowledged(self):
        fan = runpy.run_path(os.path.join(BIN, 'fan-controller.py'))
        saved = {}
        env = fan['write_state'].__globals__
        env['load_json'] = lambda path, default: saved.copy()
        def write(path, data):
            saved.clear()
            saved.update(data)
        env['write_json_atomic'] = write
        cfg = {'request_revision': 'first', 'requested_at': 1000}
        fan['write_state'](True, 'queued', cfg, 80)
        self.assertEqual(saved['pending_since'], 1000)
        fan['write_state'](True, 'queued', cfg, 80)
        self.assertEqual(saved['pending_since'], 1000)
        cfg.update(request_revision='second', requested_at=1010)
        fan['write_state'](True, 'queued', cfg, 80)
        self.assertEqual(saved['pending_since'], 1010)
        fan['write_state'](True, 'ok', cfg, 80)
        self.assertEqual(saved['pending_since'], 0)

    def test_runtime_and_controller_floor(self):
        runtime = runpy.run_path(os.path.join(BIN, 'build-miner-runtime.py'))
        fan = runpy.run_path(os.path.join(BIN, 'fan-controller.py'))
        for value, expected in ((0, 40), (-1, 40), (39, 40), (40, 40),
                                (70, 70), (100, 100), (101, 100), ('bad', 70)):
            options = [{'key': 'baikal-fan', 'value': str(value)}]
            if str(value).isdigit() and 40 <= int(value) <= 100:
                self.assertEqual(runtime['load_saved_options'](options)['baikal-fan'], str(expected))
            else:
                with self.assertRaises(runtime['ExperimentalClockError']):
                    runtime['load_saved_options'](options)
            def load(path, default):
                return options if path.endswith('miner.options.json') else {}
            fan['load_config'].__globals__['load_json'] = load
            self.assertEqual(fan['load_config']()['manual_fan'], expected)
            self.assertEqual(fan['load_config']()['min_fan'], 40)

    def test_automatic_floor_is_independent_of_manual_default(self):
        fan = runpy.run_path(os.path.join(BIN, 'fan-controller.py'))
        for value, expected in ((0, 20), (19, 20), (20, 20), (30, 30),
                                (40, 40), (101, 100), ('bad', 40)):
            def load(path, default):
                return [] if path.endswith('miner.options.json') else {'userAutoFanMin': value}
            fan['load_config'].__globals__['load_json'] = load
            cfg = fan['load_config']()
            self.assertEqual(cfg['min_fan'], expected)
            self.assertEqual(cfg['manual_fan'], 70)
            self.assertEqual(fan['compute_fan'](cfg, cfg['target_temp'], expected)[0], expected)
            self.assertEqual(fan['compute_fan'](cfg, cfg['full_temp'], expected)[0], 100)

    def test_live_request_uses_the_constrained_fan_verb(self):
        fan = runpy.run_path(os.path.join(BIN, 'fan-controller.py'))
        calls = []

        def call_api(command, parameter=None, timeout=4):
            calls.append((command, parameter, timeout))
            return {'STATUS': [{'STATUS': 'S', 'Code': 0}]}, None

        env = fan['set_fan_for_boards'].__globals__
        env['LIVE_FAN_API_ENABLED'] = True
        env['call_api'] = call_api
        ok, detail = fan['set_fan_for_boards']([2, 0, 1], 20)
        self.assertTrue(ok, detail)
        self.assertEqual(calls, [('bkbfan', '0,20', 4)])
        self.assertNotIn('ascset', repr(calls))

    def test_manual_safety_ramp_interpolates_last_five_degrees_and_cools_down(self):
        fan = runpy.run_path(os.path.join(BIN, 'fan-controller.py'))
        cfg = {
            'manual_fan': 60,
            'cutoff_temp': 55,
            'step_percent': 5,
            'max_down_step': 10,
        }
        # Below cutoff - 5C: stays at manual_fan, override inactive
        target, active, _ = fan['compute_manual_safety_fan'](cfg, 49.0, 60, was_override=False)
        self.assertEqual((target, active), (60, False))

        # Inside [50, 55): ramps linearly from 60% to 100% rounded to 5%
        target, active, _ = fan['compute_manual_safety_fan'](cfg, 51.0, 60, was_override=False)
        self.assertEqual((target, active), (70, True))
        target, active, _ = fan['compute_manual_safety_fan'](cfg, 52.5, 70, was_override=True)
        self.assertEqual((target, active), (80, True))
        target, active, _ = fan['compute_manual_safety_fan'](cfg, 54.0, 80, was_override=True)
        self.assertEqual((target, active), (90, True))

        # At/above cutoff: hits 100% safety override
        target, active, _ = fan['compute_manual_safety_fan'](cfg, 55.0, 90, was_override=True)
        self.assertEqual((target, active), (100, True))

        # Cooldown below 50C steps down smoothly by max_down_step until manual_fan
        target, active, _ = fan['compute_manual_safety_fan'](cfg, 45.0, 100, was_override=True)
        self.assertEqual((target, active), (90, True))
        target, active, _ = fan['compute_manual_safety_fan'](cfg, 45.0, 70, was_override=True)
        self.assertEqual((target, active), (60, False))

        # Already at 100% manual fan inside ramp stays non-override until cutoff
        cfg100 = dict(cfg, manual_fan=100)
        target, active, _ = fan['compute_manual_safety_fan'](cfg100, 53.0, 100, was_override=False)
        self.assertEqual((target, active), (100, False))
        target, active, _ = fan['compute_manual_safety_fan'](cfg100, 55.0, 100, was_override=False)
        self.assertEqual((target, active), (100, True))

    def test_manual_mode_main_only_writes_bkbfan_during_safety_and_recovery(self):
        fan = runpy.run_path(os.path.join(BIN, 'fan-controller.py'))
        env = fan['main'].__globals__
        saved = {}
        fan_writes = []
        state = {'devs': [{'id': 0, 'temp': 40.0}, {'id': 1, 'temp': 42.0}, {'id': 2, 'temp': 41.0}],
                 'fan': 60, 'err': None}

        env['acquire_lock'] = lambda: True
        env['release_lock'] = lambda: None
        env['LIVE_FAN_API_ENABLED'] = True
        env['load_json'] = lambda path, default: (
            [{'key': 'baikal-fan', 'value': '60'}, {'key': 'baikal-options', 'value': '400:40:55'}]
            if path.endswith('miner.options.json')
            else ({'userAutoFan': False} if path.endswith('scripta.conf') else saved.copy())
        )
        def write(path, data):
            saved.clear()
            saved.update(data)
        env['write_json_atomic'] = write
        env['query_devs'] = lambda: (None, state['err']) if state['err'] else (state['devs'], None)
        env['query_current_fan'] = lambda default_fan: state['fan']
        def set_fan(board_ids, target):
            fan_writes.append((list(board_ids), target))
            state['fan'] = target
            return True, 'queued'
        env['set_fan_for_boards'] = set_fan

        # Normal cool manual operation: never touches bkbfan
        self.assertEqual(fan['main'](), 0)
        self.assertEqual(fan_writes, [])
        self.assertEqual(saved['status'], 'disabled')
        self.assertFalse(saved['safety_override'])
        self.assertEqual(saved['config']['safety_start_temp'], 50.0)

        # Hottest board enters last 5C before cutoff (52.5C -> 80%)
        state['devs'][1]['temp'] = 52.5
        self.assertEqual(fan['main'](), 0)
        self.assertEqual(fan_writes, [([0, 1, 2], 80)])
        self.assertEqual(saved['status'], 'safety')
        self.assertTrue(saved['safety_override'])
        self.assertEqual(saved['fan'], 80)

        # Reaches cutoff (55.0C -> 100%, emergency)
        state['devs'][1]['temp'] = 55.0
        self.assertEqual(fan['main'](), 0)
        self.assertEqual(fan_writes[-1], ([0, 1, 2], 100))
        self.assertEqual(saved['status'], 'emergency')
        self.assertTrue(saved['safety_override'])

        # Cools back below 50C -> ramps down by 10% per tick to 60% then clears
        state['devs'][1]['temp'] = 44.0
        for expected_fan, expected_status, expected_ov in (
            (90, 'safety', True),
            (80, 'safety', True),
            (70, 'safety', True),
            (60, 'disabled', False),
        ):
            self.assertEqual(fan['main'](), 0)
            self.assertEqual(saved['fan'], expected_fan)
            self.assertEqual(saved['status'], expected_status)
            self.assertEqual(saved['safety_override'], expected_ov)
        # Subsequent cool tick writes no further bkbfan commands
        count_before = len(fan_writes)
        self.assertEqual(fan['main'](), 0)
        self.assertEqual(len(fan_writes), count_before)

        # Miner offline while in manual mode exits 0 with disabled status
        state['err'] = 'connection refused'
        self.assertEqual(fan['main'](), 0)
        self.assertEqual(saved['status'], 'disabled')
        self.assertFalse(saved['safety_override'])

    def test_manual_safety_never_lowers_fan_after_deferred_lower_save(self):
        # Regression: running at 80%, deferred save of 40%
        # without restart, then heating into the last 5C before cutoff.
        for with_runtime_conf in (True, False):
            fan = runpy.run_path(os.path.join(BIN, 'fan-controller.py'))
            env = fan['main'].__globals__
            saved = {}
            fan_writes = []
            state = {'devs': [{'id': 0, 'temp': 51.0}, {'id': 1, 'temp': 42.0}, {'id': 2, 'temp': 41.0}],
                     'fan': 80, 'err': None}

            env['acquire_lock'] = lambda: True
            env['release_lock'] = lambda: None
            env['LIVE_FAN_API_ENABLED'] = True
            def load_j(path, default, has_rt=with_runtime_conf):
                if path.endswith('miner.options.json'):
                    return [{'key': 'baikal-fan', 'value': '40'}, {'key': 'baikal-options', 'value': '400:40:55'}]
                if path.endswith('scripta-runtime-miner.conf'):
                    return {'baikal-fan': '80', 'baikal-options': '400:40:55'} if has_rt else {}
                if path.endswith('scripta.conf'):
                    return {'userAutoFan': False}
                return saved.copy()
            env['load_json'] = load_j
            def write(path, data):
                saved.clear()
                saved.update(data)
            env['write_json_atomic'] = write
            env['query_devs'] = lambda: (None, state['err']) if state['err'] else (state['devs'], None)
            env['query_current_fan'] = lambda default_fan: state['fan']
            def set_fan(board_ids, target):
                fan_writes.append((list(board_ids), target))
                state['fan'] = target
                return True, 'queued'
            env['set_fan_for_boards'] = set_fan

            # At 51C (cutoff 55C), must ramp UP from 80% -> 85%, never down to 50%
            self.assertEqual(fan['main'](), 0)
            self.assertEqual(fan_writes, [([0, 1, 2], 85)])
            self.assertEqual(saved['status'], 'safety')
            self.assertTrue(saved['safety_override'])
            self.assertEqual(saved['fan'], 85)

            # Heating further to 52.5C stays monotonic (90%)
            state['devs'][0]['temp'] = 52.5
            self.assertEqual(fan['main'](), 0)
            self.assertEqual(fan_writes[-1], ([0, 1, 2], 90))

            # Cooling back below 50C steps down to the applied 80% floor (NOT deferred 40%)
            state['devs'][0]['temp'] = 44.0
            self.assertEqual(fan['main'](), 0)
            self.assertEqual(fan_writes[-1], ([0, 1, 2], 80))
            self.assertEqual(saved['status'], 'disabled')
            self.assertFalse(saved['safety_override'])

        # Restarting into the new 40% manual fan after an emergency clears cleanly
        fan = runpy.run_path(os.path.join(BIN, 'fan-controller.py'))
        env = fan['main'].__globals__
        saved = {'enabled': False, 'status': 'emergency', 'safety_override': True,
                 'override_base_fan': 80, 'fan': 100}
        fan_writes = []
        env['acquire_lock'] = lambda: True
        env['release_lock'] = lambda: None
        env['LIVE_FAN_API_ENABLED'] = True
        env['load_json'] = lambda path, default: (
            [{'key': 'baikal-fan', 'value': '40'}, {'key': 'baikal-options', 'value': '400:40:55'}]
            if path.endswith('miner.options.json') else (
                {'baikal-fan': '40'} if path.endswith('scripta-runtime-miner.conf') else (
                    {'userAutoFan': False} if path.endswith('scripta.conf') else saved.copy()
                )
            )
        )
        env['write_json_atomic'] = lambda path, data: (saved.clear(), saved.update(data))
        env['query_devs'] = lambda: ([{'id': 0, 'temp': 36.0}, {'id': 1, 'temp': 37.0}, {'id': 2, 'temp': 35.0}], None)
        env['query_current_fan'] = lambda default_fan: 40
        env['set_fan_for_boards'] = lambda bids, target: (fan_writes.append((list(bids), target)) or (True, 'queued'))
        self.assertEqual(fan['main'](), 0)
        self.assertEqual(fan_writes, [])
        self.assertEqual(saved['status'], 'disabled')
        self.assertFalse(saved['safety_override'])

    def test_invalid_telemetry_rejected_and_fails_safe_to_100(self):
        # Regression: non-finite/out-of-range/bad-board
        # telemetry is rejected and queues a 100% failsafe fan command.
        fan = runpy.run_path(os.path.join(BIN, 'fan-controller.py'))
        env = fan['query_devs'].__globals__
        bad_payloads = [
            {'DEVS': [{'ASC': 0, 'Temperature': float('nan')}, {'ASC': 1, 'Temperature': 40.0}, {'ASC': 2, 'Temperature': 40.0}]},
            {'DEVS': [{'ASC': 0, 'Temperature': float('inf')}, {'ASC': 1, 'Temperature': 40.0}, {'ASC': 2, 'Temperature': 40.0}]},
            {'DEVS': [{'ASC': 0, 'Temperature': -50.0}, {'ASC': 1, 'Temperature': 40.0}, {'ASC': 2, 'Temperature': 40.0}]},
            {'DEVS': [{'ASC': 0, 'Temperature': 200.0}, {'ASC': 1, 'Temperature': 40.0}, {'ASC': 2, 'Temperature': 40.0}]},
            {'DEVS': [{'ASC': 3, 'Temperature': 40.0}, {'ASC': 1, 'Temperature': 40.0}, {'ASC': 2, 'Temperature': 40.0}]},
            {'DEVS': [{'ASC': True, 'Temperature': 40.0}, {'ASC': 1, 'Temperature': 40.0}, {'ASC': 2, 'Temperature': 40.0}]},
            {'DEVS': [{'ASC': 0.5, 'Temperature': 35.0}, {'ASC': 1, 'Temperature': 40.0}, {'ASC': 2, 'Temperature': 40.0}]},
            {'DEVS': [{'ASC': -0.5, 'Temperature': 35.0}, {'ASC': 1, 'Temperature': 40.0}, {'ASC': 2, 'Temperature': 40.0}]},
            {'DEVS': [{'ASC': '0.5', 'Temperature': 35.0}, {'ASC': 1, 'Temperature': 40.0}, {'ASC': 2, 'Temperature': 40.0}]},
            {'DEVS': [{'ASC': 0, 'Temperature': 40.0}, {'ASC': 0, 'Temperature': 41.0}, {'ASC': 2, 'Temperature': 40.0}]},
            {'DEVS': [{'ASC': 0, 'Temperature': 35.0}]},
            {'DEVS': [{'ASC': 0, 'Temperature': 35.0}, {'ASC': 1, 'Temperature': 36.0}]},
        ]
        for payload in bad_payloads:
            env['call_api'] = lambda cmd, p=payload: (p, None)
            devs, err = fan['query_devs']()
            self.assertIsNone(devs, 'expected rejection for %r' % (payload,))
            self.assertIsNotNone(err)

        # Complete 3-board payload with valid integers passes
        env['call_api'] = lambda cmd: ({'DEVS': [
            {'ASC': 0, 'Temperature': 39.0}, {'ASC': 1, 'Temperature': 42.0}, {'ASC': 2, 'Temperature': 40.0}
        ]}, None)
        devs, err = fan['query_devs']()
        self.assertIsNone(err)
        self.assertEqual([d['id'] for d in devs], [0, 1, 2])

        # In both manual and auto mode, corrupt live telemetry queues 100% failsafe
        # targeting the lowest last-known board ID from previous state.
        for auto_enabled in (False, True):
            fan2 = runpy.run_path(os.path.join(BIN, 'fan-controller.py'))
            env2 = fan2['main'].__globals__
            saved = {'temps': {'1': 41.0, '2': 42.0}}
            fan_writes = []
            env2['acquire_lock'] = lambda: True
            env2['release_lock'] = lambda: None
            env2['LIVE_FAN_API_ENABLED'] = True
            env2['load_json'] = lambda path, default, auto=auto_enabled: (
                [{'key': 'baikal-fan', 'value': '60'}, {'key': 'baikal-options', 'value': '400:40:55'}]
                if path.endswith('miner.options.json') else (
                    {'userAutoFan': auto} if path.endswith('scripta.conf') else saved.copy()
                )
            )
            env2['write_json_atomic'] = lambda path, data: (saved.clear(), saved.update(data))
            env2['query_devs'] = lambda: (None, 'invalid board temperature')
            env2['query_current_fan'] = lambda default_fan: 60
            env2['set_fan_for_boards'] = lambda bids, target: (fan_writes.append((list(bids), target)) or (True, 'queued'))
            self.assertEqual(fan2['main'](), 1)
            self.assertEqual(fan_writes, [([1], 100)])
            self.assertEqual(saved['fan'], 100)

    def test_manual_safety_holds_on_reheat_uses_applied_cutoff_latches_100_and_retries_failed_bkbfan(self):
        fan = runpy.run_path(os.path.join(BIN, 'fan-controller.py'))
        cfg = {'manual_fan': 80, 'applied_manual_fan': 80, 'cutoff_temp': 55, 'step_percent': 5, 'max_down_step': 10}
        # Regression: active override at 100% inside [50, 55) must NOT step down at 50.1C or 50.2C
        t1, a1, _ = fan['compute_manual_safety_fan'](cfg, 55.0, 80, was_override=False)
        self.assertEqual((t1, a1), (100, True))
        t2, a2, _ = fan['compute_manual_safety_fan'](cfg, 50.1, 100, was_override=True)
        self.assertEqual((t2, a2), (100, True))
        t3, a3, _ = fan['compute_manual_safety_fan'](cfg, 50.2, 100, was_override=True)
        self.assertEqual((t3, a3), (100, True))
        # Steps down only once temperature drops below 50C
        t4, a4, _ = fan['compute_manual_safety_fan'](cfg, 49.5, 100, was_override=True)
        self.assertEqual((t4, a4), (90, True))

        # Regression: entering safety band already at 100% while manual_fan is 70 latches override
        cfg70 = dict(cfg, manual_fan=70, applied_manual_fan=70)
        t5, a5, _ = fan['compute_manual_safety_fan'](cfg70, 51.0, 100, was_override=False)
        self.assertEqual((t5, a5), (100, True))

        # Runtime applied cutoff wins over deferred raised cutoff in saved options
        fan['load_config'].__globals__['load_json'] = lambda path, default: (
            [{'key': 'baikal-fan', 'value': '70'}, {'key': 'baikal-options', 'value': '400:40:65'}]
            if path.endswith('miner.options.json') else (
                {'baikal-fan': '70', 'baikal-options': '400:40:55'}
                if path.endswith('scripta-runtime-miner.conf') else {}
            )
        )
        loaded = fan['load_config']()
        self.assertEqual(loaded['cutoff_temp'], 55)

        # Regression: failed bkbfan must NOT record fan=100 so next tick retries
        for auto_enabled in (False, True):
            fan3 = runpy.run_path(os.path.join(BIN, 'fan-controller.py'))
            env3 = fan3['main'].__globals__
            saved = {}
            env3['acquire_lock'] = lambda: True
            env3['release_lock'] = lambda: None
            env3['LIVE_FAN_API_ENABLED'] = True
            env3['load_json'] = lambda path, default, auto=auto_enabled: (
                [{'key': 'baikal-fan', 'value': '60'}, {'key': 'baikal-options', 'value': '400:40:55'}]
                if path.endswith('miner.options.json') else (
                    {'userAutoFan': auto} if path.endswith('scripta.conf') else saved.copy()
                )
            )
            env3['write_json_atomic'] = lambda path, data: (saved.clear(), saved.update(data))
            env3['query_devs'] = lambda: ([{'id': 0, 'temp': 53.0}, {'id': 1, 'temp': 40.0}, {'id': 2, 'temp': 40.0}], None)
            env3['query_current_fan'] = lambda default_fan: 60
            env3['set_fan_for_boards'] = lambda bids, target: (False, 'timeout')
            self.assertEqual(fan3['main'](), 1)
            self.assertEqual(saved['fan'], 60)
            self.assertEqual(saved['status'], 'error')

        # Regression: repeated invalid telemetry ticks in Manual mode
        # must preserve original override_base_fan (70) and command fan back down on recovery.
        fan4 = runpy.run_path(os.path.join(BIN, 'fan-controller.py'))
        env4 = fan4['main'].__globals__
        saved4 = {'enabled': False, 'fan': 70, 'temps': {'0': 40.0, '1': 41.0, '2': 42.0}}
        writes4 = []
        env4['acquire_lock'] = lambda: True
        env4['release_lock'] = lambda: None
        env4['LIVE_FAN_API_ENABLED'] = True
        env4['load_json'] = lambda path, default: (
            [{'key': 'baikal-fan', 'value': '70'}, {'key': 'baikal-options', 'value': '400:40:55'}]
            if path.endswith('miner.options.json') else (
                {'userAutoFan': False} if path.endswith('scripta.conf') else saved4.copy()
            )
        )
        env4['write_json_atomic'] = lambda path, data: (saved4.clear(), saved4.update(data))
        env4['query_devs'] = lambda: (None, 'partial telemetry')
        env4['query_current_fan'] = lambda default_fan: saved4.get('fan', default_fan)
        env4['set_fan_for_boards'] = lambda bids, target: (writes4.append((list(bids), target)) or (True, 'queued'))
        # Tick 1: bad telemetry -> 100% failsafe, base preserved at 70
        self.assertEqual(fan4['main'](), 1)
        self.assertEqual(saved4['fan'], 100)
        self.assertTrue(saved4['safety_override'])
        self.assertEqual(saved4['override_base_fan'], 70)
        # Tick 2: repeated bad telemetry -> stays 100%, base MUST stay 70 (not 100!)
        self.assertEqual(fan4['main'](), 1)
        self.assertEqual(saved4['fan'], 100)
        self.assertTrue(saved4['safety_override'])
        self.assertEqual(saved4['override_base_fan'], 70)
        # Tick 3+: cool valid telemetry returns -> steps down and commands fan back to 70%
        env4['query_devs'] = lambda: ([{'id': 0, 'temp': 40.0}, {'id': 1, 'temp': 41.0}, {'id': 2, 'temp': 42.0}], None)
        for _ in range(5):
            self.assertEqual(fan4['main'](), 0)
        self.assertEqual(saved4['fan'], 70)
        self.assertFalse(saved4['safety_override'])
        self.assertEqual(writes4[-1][1], 70)

        # Regression: if the final cooldown step-down to manual fan fails,
        # keep safety_override=True and override_base_fan preserved so next tick retries.
        fan5 = runpy.run_path(os.path.join(BIN, 'fan-controller.py'))
        env5 = fan5['main'].__globals__
        saved5 = {'enabled': False, 'fan': 75, 'safety_override': True, 'override_base_fan': 70, 'status': 'safety'}
        attempts5 = []
        fail_once = [True]
        env5['acquire_lock'] = lambda: True
        env5['release_lock'] = lambda: None
        env5['LIVE_FAN_API_ENABLED'] = True
        env5['load_json'] = lambda path, default: (
            [{'key': 'baikal-fan', 'value': '70'}, {'key': 'baikal-options', 'value': '400:40:55'}]
            if path.endswith('miner.options.json') else (
                {'userAutoFan': False} if path.endswith('scripta.conf') else saved5.copy()
            )
        )
        env5['write_json_atomic'] = lambda path, data: (saved5.clear(), saved5.update(data))
        env5['query_devs'] = lambda: ([{'id': 0, 'temp': 40.0}, {'id': 1, 'temp': 41.0}, {'id': 2, 'temp': 42.0}], None)
        env5['query_current_fan'] = lambda default_fan: saved5.get('fan', default_fan)
        def write_fan5(bids, target):
            attempts5.append(target)
            if fail_once[0]:
                fail_once[0] = False
                return False, 'transient timeout'
            return True, 'queued'
        env5['set_fan_for_boards'] = write_fan5
        self.assertEqual(fan5['main'](), 1)
        self.assertEqual(attempts5, [70])
        self.assertEqual(saved5['status'], 'error')
        self.assertEqual(saved5['fan'], 75)
        self.assertTrue(saved5['safety_override'])
        self.assertEqual(saved5['override_base_fan'], 70)
        # Next cool tick retries stepping down to 70% and clears safety_override on success
        self.assertEqual(fan5['main'](), 0)
        self.assertEqual(attempts5, [70, 70])
        self.assertEqual(saved5['fan'], 70)
        self.assertFalse(saved5['safety_override'])
        self.assertEqual(saved5['status'], 'disabled')

    def test_auto_fan_all_boards_idle_writes_idle_not_error(self):
        fan = runpy.run_path(os.path.join(BIN, 'fan-controller.py'))
        env = fan['main'].__globals__
        saved = {'enabled': True, 'status': 'ok', 'fan': 95}
        assignments = [
            {'0': {'primary': None, 'failover': None},
             '1': {'primary': None, 'failover': None},
             '2': {'primary': None, 'failover': None}}
        ]
        env['acquire_lock'] = lambda: True
        env['release_lock'] = lambda: None
        env['LIVE_FAN_API_ENABLED'] = True
        env['load_json'] = lambda path, default: (
            [{'key': 'baikal-fan', 'value': '70'}, {'key': 'baikal-options', 'value': '400:40:55'}]
            if path.endswith('miner.options.json') else (
                {'userAutoFan': True, 'userAutoFanMin': 40} if path.endswith('scripta.conf') else (
                    assignments[0] if path.endswith('board-assignments.json') else saved.copy()
                )
            )
        )
        env['write_json_atomic'] = lambda path, data: (saved.clear(), saved.update(data))
        env['query_devs'] = lambda: (None, '[Errno 111] Connection refused')
        env['query_current_fan'] = lambda default_fan: default_fan
        self.assertEqual(fan['main'](), 0)
        self.assertEqual(saved['status'], 'idle')
        self.assertEqual(saved['fan'], 0)
        self.assertIn('all boards idle', saved['reason'])

        # If any board is assigned, connection refused remains a real Fan Error.
        assignments[0] = {
            '0': {'primary': 'p-blc-0', 'failover': None},
            '1': {'primary': None, 'failover': None},
            '2': {'primary': None, 'failover': None},
        }
        self.assertEqual(fan['main'](), 1)
        self.assertEqual(saved['status'], 'error')

        # Non-connection-refused failure while idle still triggers failsafe error.
        assignments[0] = {'0': None, '1': None, '2': None}
        env['query_devs'] = lambda: (None, 'incomplete board telemetry')
        env['set_fan_for_boards'] = lambda bids, target: (True, 'queued')
        self.assertEqual(fan['main'](), 1)
        self.assertEqual(saved['status'], 'error')
        self.assertEqual(saved['fan'], 100)


if __name__ == '__main__':
    unittest.main()
