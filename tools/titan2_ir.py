"""Titan 2 infrared diagnostics. No transmit operation or access to input."""

import fcntl
import os
from pathlib import Path
import stat
import struct
import sys

# Linux arm64 _IOR('i', 0, __u32), pulse, carrier and duty cycle.
GET_FEATURES = 0x80046900
TX = 0x002 | 0x100 | 0x200
PWM = '/soc@0/pwm@11008000'
KEY = '/keyboard-backlight/led-keyboard'
IR = '/ir-transmitter'


def check_tree(path: Path) -> None:
    """Offline checks for both consumers of the MT6878 PWM controller."""
    from titan2_gauge import read_property

    def get(node, prop, fmt='u'):
        return read_property(path, node, prop, fmt)

    ref = get(PWM, 'phandle')
    pins = ['/soc@0/pinctrl/' + pin for pin in ('kbd-led-pins', 'ir-tx-pins')]
    handles = [get(node, 'phandle') for node in pins]
    if any(int(i) in (0, 0xffffffff) for i in [ref, *handles]):
        raise ValueError('invalid PWM reference')
    if (get(PWM, 'status', 's') != 'okay'
            or get(PWM, '#pwm-cells') != '2'
            or get(IR, 'compatible', 's') != 'pwm-ir-tx'
            or get(IR, 'pwms') != f'{ref} 1 26316'
            or get(KEY, 'pwms') != f'{ref} 2 50000'
            or len(set(handles)) != 2
            or get(PWM, 'pinctrl-0').split() != handles
            or get(pins[0] + '/pins-pwm', 'pinmux', 'x') != '1501'
            or get(pins[1] + '/pins-pwm', 'pinmux', 'x') != '1401'):
        raise ValueError('unexpected IR or keyboard PWM wiring')


def capabilities(fd: int) -> int:
    """Query the driver without submitting a command or a pulse train."""
    flags, = struct.unpack('=I', fcntl.ioctl(fd, GET_FEATURES, bytes(4)))
    if flags & TX != TX:
        raise ValueError('incomplete LIRC transmit support')
    return flags


def check_live() -> None:
    sysfs = Path('/sys')
    board = sysfs / 'firmware/devicetree/base'
    if (os.uname().machine != 'aarch64'
            or b'unihertz,titan2' not in (board / 'compatible').read_bytes().split(b'\0')
            or Path('/proc/sys/kernel/modules_disabled').read_text().strip() != '1'):
        raise ValueError('expected the locked Titan 2 kernel')
    found = []
    for node in (sysfs / 'class/lirc').glob('lirc[0-9]*'):
        device = node / 'device/device'
        if ((device / 'driver').resolve().name == 'pwm-ir-tx'
                and (device / 'of_node').resolve() == board / IR[1:]):
            found.append(node)
    if len(found) != 1:
        raise ValueError('expected a single bound onboard IR transmitter')
    node = found[0]
    major, minor = map(int, (node / 'dev').read_text().split(':'))
    fd = os.open(Path('/dev') / node.name,
                 os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        status = os.fstat(fd)
        if (not stat.S_ISCHR(status.st_mode)
                or status.st_rdev != os.makedev(major, minor)):
            raise ValueError('unexpected LIRC device')
        flags = capabilities(fd)
    finally:
        os.close(fd)
    print(f'Onboard PWM IR features {flags:#x}. No pulses sent.')


if __name__ == '__main__':
    if len(sys.argv) != 1:
        raise SystemExit('Use without arguments on the handset.')
    check_live()
