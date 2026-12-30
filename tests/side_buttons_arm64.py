"""Debian ARM64 guest only. Exercise two synthetic button-only devices."""

from pathlib import Path
import os
import re
import subprocess
import time

from evdev import UInput, ecodes as ec


def check(name, keys, button):
    with UInput({ec.EV_KEY: keys + [button]}, name='Tinux lab ' + name,
                bustype=ec.BUS_HOST) as dev:
        path = dev.device.path
        subprocess.run(['udevadm', 'settle', '--timeout=5'], check=True)
        props = subprocess.check_output(
            ['udevadm', 'info', '-q', 'property', '-n', path], text=True)
        flags = ('ID_INPUT_MOUSE=1', 'ID_INPUT_KEY=1')
        if not all(flag in props.splitlines() for flag in flags):
            raise ValueError('failed udev key + mouse classification')
        if ec.KEY_POWER in keys and ':power-switch:' not in props:
            raise ValueError('lost power switch tag')
        cmd = ['stdbuf', '-oL', 'libinput', 'debug-events', '--device', path]
        process = subprocess.Popen(cmd, text=True, stdout=subprocess.PIPE,
                                   stderr=subprocess.STDOUT)
        try:
            time.sleep(1)
            for value in (1, 0):
                dev.write(ec.EV_KEY, button, value)
                dev.syn()
                time.sleep(0.5)
        finally:
            process.terminate()
            log = process.communicate(timeout=5)[0]
        print(log, flush=True)
        matches = re.findall(r'POINTER_BUTTON\s+.*?\b(BTN_LEFT|BTN_RIGHT)\b'
                             r'.*?\b(pressed|released)\b', log)
        label = 'BTN_LEFT' if button == ec.BTN_LEFT else 'BTN_RIGHT'
        if matches != [(label, 'pressed'), (label, 'released')]:
            raise ValueError('missing or unexpected button transition')
        if 'cap:kp' not in log:
            raise ValueError('missing libinput keyboard or pointer capability')


if __name__ == '__main__':
    model = Path('/sys/class/dmi/id/sys_vendor')
    if (os.uname().machine != 'aarch64'
            or model.read_text().strip() != 'QEMU'
            or not Path('/sys/block/vda').is_dir()
            or os.listdir('/sys/class/net') != ['lo']):
        raise SystemExit('requires a disk-isolated offline virt guest')
    check('PMIC', [ec.KEY_POWER], ec.BTN_LEFT)
    check('GPIO', [ec.KEY_VOLUMEDOWN, ec.KEY_VOLUMEUP], ec.BTN_RIGHT)
    print('TINUX_BUTTONS_OK')
