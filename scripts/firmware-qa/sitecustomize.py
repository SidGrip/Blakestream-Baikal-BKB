"""Container-only GPIO/controller-ID redirection and shorter hardware settling delays."""
import os
import sys

if os.path.isfile('/etc/bkb-firmware-qa-container'):
    try:
        import __builtin__ as _builtins
        _str_types = (basestring,)
    except ImportError:
        import builtins as _builtins
        _str_types = (str,)
    import errno
    import json
    import time

    original_open = _builtins.open
    original_sleep = time.sleep
    original_unlink = os.unlink
    original_fsync = os.fsync
    recovery_unlinked = [False]

    def fixture_unlink(path):
        if path == '/var/lib/blakestream-firstboot/firmware-recovery-required':
            recovery_unlinked[0] = True
        return original_unlink(path)

    def fixture_fsync(fd):
        if recovery_unlinked[0]:
            try:
                target = os.readlink('/proc/self/fd/%d' % fd)
            except OSError:
                target = ''
            if target == '/var/lib/blakestream-firstboot':
                try:
                    with original_open('/run/qa-hardware/control.json', 'r') as ctl_f:
                        ctl = json.load(ctl_f)
                except Exception:
                    ctl = {}
                if ctl.get('fault_clear_fsync_once'):
                    ctl['fault_clear_fsync_once'] = False
                    with original_open('/run/qa-hardware/control.json', 'w') as ctl_f:
                        json.dump(ctl, ctl_f)
                    recovery_unlinked[0] = False
                    raise OSError(errno.EIO, 'injected recovery-clear dir fsync failure')
        return original_fsync(fd)

    class GPIOFile(object):
        def __init__(self, handle, pin, node):
            self.handle, self.pin, self.node = handle, pin, node

        def write(self, value):
            result = self.handle.write(value)
            with original_open('/run/qa-hardware/gpio.jsonl', 'a') as trace:
                trace.write(json.dumps([self.pin, self.node, str(value)]) + '\n')
            return result

        def __getattr__(self, name):
            return getattr(self.handle, name)

    def fixture_open(path, *args, **kwargs):
        if isinstance(path, _str_types):
            if path.startswith('/sys/class/gpio_sw/'):
                pin, node = path.rsplit('/', 2)[-2:]
                path = path.replace('/sys/class/gpio_sw/', '/run/qa-hardware/gpio/', 1)
                return GPIOFile(original_open(path, *args, **kwargs), pin, node)
            if path == '/sys/class/sunxi_info/sys_info':
                return original_open('/run/qa-hardware/sunxi_info', *args, **kwargs)
        return original_open(path, *args, **kwargs)

    def fixture_sleep(seconds):
        args = getattr(sys, 'argv', [])
        if args and args[0] == '/opt/scripta/firmware/dfu_flash.py':
            seconds = min(seconds, 0.02)
        return original_sleep(seconds)

    _builtins.open = fixture_open
    time.sleep = fixture_sleep
    os.unlink = fixture_unlink
    os.fsync = fixture_fsync
