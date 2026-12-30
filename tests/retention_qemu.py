"""Model controller PM in virtual RAM. Reads still use the guest UFS disks."""

from pathlib import Path

from boot_ram import extend
from crypt_menu import extension, menu, pack
from titan2_ufs import guarded_init
from ufs_inventory import require

ROOT = Path(__file__).resolve().parents[1]
FAULTS = {'stay-active': b'ufs-idle', 'no-resume': b'ufs-readback',
          'bad-read': b'ufs-readback'}


def retention_probe(phase: str) -> bytes:
    src = (ROOT / 'tools/ufs_retention.sh').read_text()
    initial = 'active' if phase == 'stay-active' else 'suspended'
    state = 'suspended' if phase == 'no-resume' else 'active'
    setup = f'''test -f /tinux-virtual
host=/run/fixture
mkdir -p "$host/of_node" "$host/power"
: >"$host/of_node/mediatek,ufs-rtff-mtcmos"
: >"$host/of_node/mediatek,ufs-disable-mcq"
echo auto >"$host/power/control"
echo {initial} >"$host/power/runtime_status"'''
    after = f'    echo {state} >"$host/power/runtime_status"\n'
    if phase == 'bad-read':
        after += '    if [ "$count" = 4 ]; then expected=bad; fi\n'
    marker = '    if [ "$count" = 0 ]; then'
    for old, new in (
        ('test "$kind" = board', 'test "$kind" = pci'),
        ('host=/sys/bus/platform/devices/112b0000.ufshci', setup),
        (marker, after + marker),
    ):
        require(src.count(old) == 1, 'retention fixture drift')
        src = src.replace(old, new)
    return src.encode()


def prepare_retention(args, phase: str):
    folder = args.out / ('fixture-' + phase)
    folder.mkdir()
    base = args.out / 'rescue/receiver.img'
    disk = (args.out / 'disk/initrd').read_bytes()
    files = extension(base.read_bytes(), disk)
    require(files.get('tinux-virtual') == b'pci\n', 'virtual disks only')
    files['tinux-crypt'] = guarded_init(files['tinux-crypt'])
    files['tinux-retention'] = retention_probe(phase)
    image = folder / 'initrd'
    extend(base, image, files)
    return folder, pack(args, folder, image, menu(True, False), True)


def verify_probe(phase: str, report: bytes) -> None:
    begin = b'TINUX_UFS_IDLE_WAIT'
    end = b'TINUX_UFS_READBACK_OK'
    rw = b'TINUX_USERDATA_RW'
    require(report.count(begin) == 1, 'missing retention check')
    if phase in FAULTS:
        require(b'TINUX_REJECT ' + FAULTS[phase] in report and
                rw not in report and end not in report and
                b'Enter passphrase' not in report, 'late guard rejection')
    else:
        require(report.count(end) == report.count(rw) == 1 and
                report.index(begin) < report.index(end) < report.index(rw),
                'invalid guard order')
