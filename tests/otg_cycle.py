"""Read-only post-check for two keyboard cycles on an awake Titan 2."""

from pathlib import Path
import re
import subprocess
import time


XHCI = r'xhci-mtk 11200000\.xhci0: '
BOOST = r'mt6375-charger .*: OTG boost '
EVENTS = {
    'up': XHCI + r'new USB bus registered',
    'on': BOOST + r'on\b',
    'key': r'USB HID \S+ Keyboard\b.*usb-11200000\.xhci0-1/',
    'detach': r'usb \d+-1: USB disconnect,',
    'off': BOOST + r'off\b',
    'down': XHCI + r'USB bus \d+ deregistered',
}
FAULT = re.compile(
    r'HC died|stop endpoint command|xHCI host (controller )?not responding|'
    r'could not (register|retire) xHCI|role switch resume failed|'
    r'WARNING: CPU:|BUG:|Call trace:', re.I)


def check(log: str, now: float) -> list[float]:
    """Return teardown times only. Never include raw event text in errors."""
    events = {name: [] for name in EVENTS}
    for line in log.splitlines():
        if FAULT.search(line):
            raise ValueError('controller or kernel fault')
        timestamp = re.match(r'^\[\s*(\d+\.\d+)\]', line)
        if not timestamp:
            continue
        for name, pattern in EVENTS.items():
            if re.search(pattern, line):
                events[name].append(float(timestamp[1]))
                break
    if any(len(times) != 2 for times in events.values()):
        raise ValueError('need a clean boot and exactly two keyboard cycles')

    durations = []
    earliest = 0.0
    for i in range(2):
        up, on, key, detach, off, down = (
            events[name][i] for name in
            ('up', 'on', 'key', 'detach', 'off', 'down'))
        # TCPM and the role worker can progress independently.
        if not (earliest <= min(up, on) <= max(up, on) < key
                and key < min(off, detach) and detach <= down):
            raise ValueError('unexpected host or boost event order')
        durations.append(round(1000 * (down - detach), 1))
        earliest = max(down, off) + 10
    if now < earliest:
        raise ValueError('wait ten seconds after the last host removal')
    return durations


def one(pattern: str) -> str:
    paths = list(Path('/sys').glob(pattern))
    if len(paths) != 1:
        raise ValueError('unexpected sysfs layout')
    return paths[0].read_text().strip()


def main() -> None:
    if 'unihertz,titan2' not in one('firmware/devicetree/base/compatible').split('\0'):
        raise ValueError('expected Titan 2')
    devices = Path('/sys/class/regulator').glob('regulator*')
    states = [(d / 'state').read_text().strip() for d in devices
              if (d / 'name').read_text().strip() == 'usb-otg-vbus']
    if (states != ['disabled'] or one('class/usb_role/*/role') != 'device'
            or '[sink]' not in one('class/typec/port0/power_role')
            or '[device]' not in one('class/typec/port0/data_role')
            or one('class/power_supply/mt6375*/online') != '1'
            or Path('/sys/bus/platform/devices/11200000.xhci0').exists()):
        raise ValueError('check the return to the computer port')
    raw = subprocess.check_output(['dmesg', '--color=never'])
    times = check(raw.decode('utf-8', 'replace'), time.monotonic())
    print('Two host cycles passed. Disconnect to bus removal (ms):', *times)


if __name__ == '__main__':
    main()
