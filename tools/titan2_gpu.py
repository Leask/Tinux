"""Offline Panthor build for the encrypted Debian Type-C menu."""

import argparse
import gzip
import os
import subprocess
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from boot_ram import check_file, extend  # noqa: E402
from crypt_menu import extension  # noqa: E402
from menu_lab import DISPLAY_NAMES, GAUGE_NAMES, RAM_NAMES, audit, v4  # noqa: E402
from preflight_menu import pack  # noqa: E402
import ram_window  # noqa: E402
from titan2_ccci import MODEM, enable as enable_ccci  # noqa: E402
import titan2_gauge as gauge  # noqa: E402
from titan2_gauge import check_disk, gauge_menu, read_property  # noqa: E402
from titan2_ir import check_tree as check_ir  # noqa: E402
from titan2_port import (  # noqa: E402
    change, check_delta, check_drivers, check_wiring, inspect_menu,
    properties,
)
from titan2_sspm import MCUPM_DRIVERS, enable as enable_sspm  # noqa: E402
from titan2_ufs import enable as enable_retention  # noqa: E402
from titan2_wifi import CONN, WIFI, validate_kernel, wifi_tree  # noqa: E402
from ufs_inventory import require  # noqa: E402
from usb_wire import sha  # noqa: E402

# Pinned Wi-Fi DTS with the upstream GPU include. No panel or radio edits.
REFERENCE = '79c8157e67955c60bfeb6bf881f7b09958c2671c68d44419c982aada4d5c02ca'
FIRMWARE = '98ef32f43f05d03711580fb78f44a5b24dcd1f8a2f3ab09a25410fb3d39d7e1d'
# Build from the pinned loader using menu_policy.py --installed.
INSTALLED = 'fb06e3c8f7ac2093125552364f687bfd6352d5d5097d0fb1139aaeeeafe22dfa'
GPU = '/soc@0/gpu@13000000'
FREQ = '/soc@0/power-controller@13c3fd1c'
MAILBOX = '/soc@0/mailbox@13c3fd80'
ZONE = '/thermal-zones/gpu-thermal'
MODULES = ('DRM_EXEC', 'DRM_GPUVM', 'DRM_SCHED', 'DRM_PANTHOR')
DESKTOP = ('FUSE_FS', 'PWM_MEDIATEK')
DISPLAY = ('DRM_MEDIATEK', 'DRM_PANEL_UNIHERTZ_TITAN2_MAIN',
           'PHY_MTK_MIPI_DSI', 'DRM_DISPLAY_HELPER', 'DRM_GEM_DMA_HELPER',
           'CEC_CORE')
DISPLAY_LOADER = '2cd06d207d00d5e5422c45855862b27fb98a6172888775fe72e2710b16380158'
NATIVE = '2ac7ddf5b23ae6e4414018315b32d6aef93595775aafe03df9bca6a1b1c06d43'
AUDIO_TREE = '1f554fc51e6fc1f1fabf2e385a8b3a9d48084b3407ef7fb0e7cb42915f6d6712'
SPEAKER_MODEL = '0a15dae1890e08a2948e691b4c4567555267cfa88c4bb340eafb4418335b4f81'
AUDIO = ('SND_SOC_FS199X', 'SND_SOC_FS_AMP_LIB')

BT = '/bt@18800000'
BLUETOOTH = ('BT', 'BT_MTK', 'BT_MTKBGF', 'CRYPTO_ECC', 'CRYPTO_ECDH',
             'CRYPTO_KPP', 'CRYPTO_KPP2')
# IKCONFIG alone cannot distinguish an early probe from the guarded build.
GUARDED_BGF = 'e2ef4afbcac2150e52d1acc839c5c45e5b264e7e9ccc8d62db169c0a3aa7173a'
BOOT_PROBES = '184aca66f91ab52635943f9be6f66db1e9fbd1df8f2063e518256af7b5bc41de'
OTG_HANDOVER = '4022ede749506060dc59b4cbe59d2cb40c6dec58e990cd079c8642e9f345e514'
INFRARED = '52002e5915774f6f0b263cf0b2cc3a9e2176e8d909d62283cb314b308a31f143'
PMIC_KEYS = '45708373b4515a9d98cb408ede852263bc20b45c9973f71799843c4c09df7766'
MCUPM_KERNEL = 'ebfbabe4afd914fc038bd50f7a268099bec4c08ca178cddb7451b025dd660829'


def check_config(old: bytes, new: bytes, *, desktop: bool = False,
                 native: bool = False, audio: bool = False,
                 bluetooth: bool = False, infrared: bool = False,
                 mcupm: bool = False) -> None:
    """Keep the tested kernel profile, including its module lock prerequisites."""
    before = set(old.splitlines())
    after = set(new.splitlines())
    drivers = MODULES
    if desktop:
        drivers += DESKTOP
    if native:
        drivers += DISPLAY
    firmware = 'arm/mali/arch11.8/mali_csffw.bin'
    if audio:
        require(native, 'audio requires the native display profile')
        drivers += AUDIO
        firmware += ' frsm-spk1.bin'
        for name in ('MT6878', 'MT6878_TITAN2', 'MT6369'):
            require(f'CONFIG_SND_SOC_{name}=y'.encode() in after,
                    'missing audio driver: ' + name)
    if bluetooth:
        require(desktop and native and audio, 'need native desktop audio')
        drivers += BLUETOOTH
        for name in ('BT_BREDR', 'HID_GENERIC'):
            require(f'CONFIG_{name}=y'.encode() in after, 'missing ' + name)
    if infrared:
        require(bluetooth, 'IR requires the Bluetooth profile')
        drivers += ('RC_CORE', 'IR_PWM_TX')
        for name in ('PWM', 'LIRC', 'RC_DEVICES'):
            require(f'CONFIG_{name}=y'.encode() in after, 'missing ' + name)
    if mcupm:
        require(infrared, 'MCUPM requires the IR profile')
        drivers += MCUPM_DRIVERS
    removed = {f'CONFIG_{name}=m'.encode() for name in drivers}
    added = {f'CONFIG_{name}=y'.encode() for name in drivers}
    if bluetooth:
        for flag in ('BT_LE', 'BT_RFCOMM', 'UHID'):
            removed.add(f'# CONFIG_{flag} is not set'.encode())
            added.add(f'CONFIG_{flag}=y'.encode())
        added.update({b'CONFIG_BT_LE_L2CAP_ECRED=y',
                      b'# CONFIG_BT_RFCOMM_TTY is not set'})
    if infrared:
        added.add(b'# CONFIG_BPF_LIRC_MODE2 is not set')
    elif native:
        # This option disappears when CEC and RC core linkage differ.
        removed.add(b'# CONFIG_MEDIA_CEC_RC is not set')
    removed.add(b'CONFIG_EXTRA_FIRMWARE=""')
    added.update({
        f'CONFIG_EXTRA_FIRMWARE="{firmware}"'.encode(),
        b'CONFIG_EXTRA_FIRMWARE_DIR="tinux-firmware"',
    })
    require(before - after == removed and after - before == added,
            'unexpected GPU kernel config delta')
    for name in ('MTK_GPUEB_MBOX', 'MTK_MFG_PM_DOMAIN',
                 'DEVFREQ_THERMAL', 'DRM_SIMPLEDRM'):
        require(f'CONFIG_{name}=y'.encode() in after, 'missing ' + name)


def check_gpu(path: Path) -> None:
    for node in (GPU, FREQ, MAILBOX):
        require(read_property(path, node, 'status') == 'okay', node)
    sensor = read_property(path, FREQ, 'phandle', 'x')
    gpu = read_property(path, GPU, 'phandle', 'x')
    trip = ZONE + '/trips/trip-alert'
    cooling = ZONE + '/cooling-maps/map0'
    for node, prop, fmt, value in (
        (GPU, 'dynamic-power-coefficient', 'u', '1452'),
        (GPU, 'power-domains', 'x', sensor),
        (ZONE, 'thermal-sensors', 'x', sensor),
        (trip, 'temperature', 'u', '85000'),
        (trip, 'type', 's', 'passive'),
        (ZONE + '/trips/trip-crit', 'temperature', 'u', '110000'),
        (ZONE + '/trips/trip-crit', 'type', 's', 'critical'),
        (cooling, 'trip', 'x', read_property(path, trip, 'phandle', 'x')),
        (cooling, 'cooling-device', 'x', gpu + ' ffffffff ffffffff'),
    ):
        require(read_property(path, node, prop, fmt) == value,
                'incorrect GPU wiring: ' + prop)


def check_audio(path: Path) -> None:
    """Require both back ends of the pinned Titan2 sound card."""
    afe = '/soc@0/audio-controller@11050000'
    codec = '/soc@0/spmi@1cc04000/pmic@5/audio-codec'
    amp = '/soc@0/i2c@11e01000/audio-amplifier@34'
    for node, compatible in (
        (afe, 'mediatek,mt6878-afe'), (codec, 'mediatek,mt6369-sound'),
        (amp, 'foursemi,fs199x'), ('/sound', 'unihertz,titan2-sound'),
    ):
        require(read_property(path, node, 'status') == 'okay' and
                read_property(path, node, 'compatible') == compatible,
                'wrong audio device: ' + node)
    require(read_property(path, amp, 'firmware-name') == 'frsm-spk1.bin'
            and read_property(path, amp, 'foursemi,speaker-re', 'x') == '67fd'
            and read_property(path, amp, 'reg', 'x') == '34',
            'unexpected amplifier configuration')
    for node, prop, destination in (
        ('/sound', 'mediatek,platform', afe),
        ('/sound/dai-link-0/codec', 'sound-dai', codec),
        ('/sound/dai-link-1/codec', 'sound-dai', amp),
    ):
        ref = read_property(path, destination, 'phandle', 'x')
        require(ref not in ('0', 'ffffffff') and
                read_property(path, node, prop, 'x') == ref,
                'incorrect audio link: ' + destination)


def enable_bluetooth(path: Path) -> None:
    """Allow just the BGF status change after the native tree checks."""
    require(read_property(path, BT, 'compatible') == 'mediatek,mt6878-bt'
            and read_property(path, BT, 'status') == 'disabled'
            and read_property(path, MODEM, 'status') == 'disabled',
            'unexpected radio state')
    ref = read_property(path, CONN, 'phandle', 'x')
    require(ref not in ('0', 'ffffffff')
            and read_property(path, CONN, 'status') == 'okay'
            and read_property(path, WIFI, 'status') == 'okay'
            and all(read_property(path, node, 'mediatek,conninfra', 'x') == ref
                    for node in (WIFI, BT)), 'wrong shared connectivity path')
    before = gauge.tree(path)
    subprocess.run(['fdtput', '-t', 's', path, BT, 'status', 'okay'],
                   check=True)
    gauge.check_delta(before, gauge.tree(path))
    require(read_property(path, BT, 'status') == 'okay',
            'unexpected Bluetooth status')


def gpu_tree(source: Path, target: Path, *, native: bool = False,
             audio: bool = False, bluetooth: bool = False) -> bytes:
    # The GPU trip and cooling phandles renumber later nodes. Start with
    # the pinned compiled tree, then replay both already tested edits.
    require(not audio or native, 'unsupported audio tree')
    require(not bluetooth or audio, 'Bluetooth requires the audio tree')
    reference = NATIVE if native else REFERENCE
    check_file(source, AUDIO_TREE if audio else reference)
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        wifi = Path(tmp) / 'wifi.dtb'
        with target.open('xb') as stream:
            stream.write(wifi_tree(source, wifi))
        change(target, reverse=False)
        check_delta(wifi, target)
    check_wiring(target)
    check_gpu(target)
    if native:
        check_display(target)
    if audio:
        check_audio(target)
    if bluetooth:
        enable_bluetooth(target)
    return target.read_bytes()


# Board-specific mapping for the two-entry native IR profile only.
PMIC = '/soc@0/spmi@1cc04000/pmic@4/keys'
BUTTONS = (
    (PMIC + '/home', 'linux,keycodes', 249, 0x110),  # BTN_LEFT
    ('/gpio-keys/key-func2', 'linux,code', 250, 0x111),  # BTN_RIGHT
)
IR_TREE = '446e7718eb20e239b547ba34e806cf90c7a90d8f1e981d08ce7a89fe154aedc2'
BUTTON_TREE = '1307c04fdeabcaac4b62f1634c3bc20baae7ba8616dce176b3e749f38aebac5a'


def pointer_buttons(path: Path) -> None:
    """Map only Func1/2. Leave power, volume and wake sources intact."""
    check_file(path, IR_TREE)
    for node, prop, previous, _ in BUTTONS:
        require(read_property(path, node, prop, 'u') == str(previous),
                'unexpected original function key')
    for node, prop, _, code in BUTTONS:
        subprocess.run(['fdtput', '-t', 'u', path, node, prop, str(code)],
                       check=True)
    check_file(path, BUTTON_TREE)
    for node, prop, _, code in BUTTONS:
        require(read_property(path, node, prop, 'u') == str(code),
                'unexpected pointer button')


def installed_menu() -> bytes:
    """Change only the installed Debian timeout, in tenths of a second."""
    original = gauge_menu()
    old = b'\nTIMEOUT 200\nDEFAULT debian\n'
    require(original.count(old) == 1 and original.count(b'TIMEOUT ') == 1
            and original.count(b'DEFAULT ') == 1
            and b'tinux.stage=disk ' in original and b'install' not in original,
            'unexpected installed Debian menu')
    return original.replace(old, b'\nTIMEOUT 30\nDEFAULT debian\n')


def check_display(path: Path) -> None:
    """Reject a mixed framebuffer/native path or a partial IOMMU setup."""
    soc = '/soc@0/'
    dsi = soc + 'dsi@1401a000'
    panel = dsi + '/panel@0'
    mmsys = soc + 'syscon@14000000'
    m4u = soc + 'iommu@1e802000'
    ovl = soc + 'ovl@14002000'
    for node in ('/chosen/simplefb@fe04f000', soc + 'display-trigger@14001000'):
        require(read_property(path, node, 'status') == 'disabled', node)
    for node in (mmsys, m4u, dsi, ovl, soc + 'dsi-phy@11e50000',
                 soc + 'mutex@14001000', soc + 'smi@1401e000',
                 soc + 'smi@1e801000'):
        require(read_property(path, node, 'status') == 'okay', node)
    require(read_property(path, panel, 'compatible') ==
            'unihertz,titan2-main-panel', 'wrong display panel')
    require(read_property(path, '/chosen', 'bootargs') ==
            'clk_ignore_unused pd_ignore_unused cma=128M', 'display bootargs')
    require({'mediatek,secure-bank', 'mediatek,secure-bank-init-only'}
            <= properties(path, m4u), 'missing display M4U initialization')
    link = read_property(path, m4u, 'phandle', 'x')
    require(link not in ('0', 'ffffffff') and
            read_property(path, mmsys, 'mediatek,disp-va-iommu', 'x') == link,
            'missing display VA setup')
    require(read_property(path, ovl, 'iommus', 'x').split() ==
            [link, '2', link, '1'], 'wrong display ports')
    a = dsi + '/port/endpoint'
    b = panel + '/port/endpoint'
    for src, dst in ((a, b), (b, a)):
        require(read_property(path, src, 'remote-endpoint', 'x') ==
                read_property(path, dst, 'phandle', 'x'), 'panel endpoint')


def display_menu() -> bytes:
    """Use one disk kernel, two display descriptions and independent rescue."""
    menu = installed_menu()
    disk, rescue = menu.split(b'\nLABEL rescue\n')
    header, entry = disk.split(b'\nLABEL debian\n')
    label = b'  MENU LABEL Debian 13\n'
    dtb = b'  FDT /debian/gauge.dtb\n'
    require(entry.count(label) == entry.count(dtb) == 1, 'disk entry')
    primary = entry.replace(label, b'  MENU LABEL Debian 13 (DRM)\n')
    fallback = entry.replace(label, b'  MENU LABEL Debian 13 (simpledrm)\n')
    fallback = fallback.replace(dtb, b'  FDT /debian/simple.dtb\n')
    return (header + b'\nLABEL debian\n' + primary + b'\nLABEL rescue\n'
            + rescue.rstrip(b'\n') + b'\nLABEL simple\n' + fallback + b'\n')


def menu_profile(args: argparse.Namespace) -> tuple[bool, bool, str, bytes]:
    """Use the two-entry loader unless a fallback DTB is explicitly supplied."""
    fallback = getattr(args, 'simple_dtb', None) is not None
    single = getattr(args, 'native', False)
    require(not (single and fallback), 'choose one display layout')
    if fallback:
        return True, True, DISPLAY_LOADER, display_menu()
    return single, False, INSTALLED, installed_menu()


def check_bluetooth_kernel(path: Path, bluetooth: bool, probes: bool,
                           handover: bool = False,
                           infrared: bool = False,
                           pmic_keys: bool = False, *,
                           mcupm: bool = False, lab: bool = False) -> None:
    """Require the exact selected kernel. Exclude sensor images."""
    require(not probes or bluetooth, 'boot probes require Bluetooth build')
    require(not handover or probes, 'OTG builds require boot probes')
    require(not infrared or handover, 'IR builds require OTG handover')
    require(not pmic_keys or infrared, 'PMIC keys require IR profile')
    require(not mcupm or pmic_keys, 'MCUPM requires PMIC interrupts')
    if lab:
        require(mcupm, 'RAM trial requires MCUPM')
        check_file(path, ram_window.KERNEL)
    elif pmic_keys:
        check_file(path, MCUPM_KERNEL if mcupm else PMIC_KEYS)
    elif infrared:
        check_file(path, INFRARED)
    elif handover:
        check_file(path, OTG_HANDOVER)
    elif bluetooth:
        check_file(path, BOOT_PROBES if probes else GUARDED_BGF)


def build(args: argparse.Namespace) -> None:
    out = args.out.resolve()
    for parent in (ROOT, args.source_disk.resolve(), args.pair.resolve()):
        require(parent not in (out, *out.parents), 'use a private directory')
    expected = inspect_menu(args, powered=True)
    board = argparse.Namespace(**vars(args))
    native, fallback, loader, content = menu_profile(args)
    audio = getattr(args, 'speaker_firmware', None) is not None
    if native:
        require(args.installed_loader is not None, 'need display loader')
    if args.installed_loader is not None:
        check_file(args.installed_loader, loader)
        board.loader = args.installed_loader
        expected[GAUGE_NAMES[0]] = content
    for key in ('gpu_kernel', 'gpu_config'):
        check_file(getattr(args, key), getattr(args, key + '_sha256'))
    bluetooth = getattr(args, 'bluetooth', False)
    infrared = getattr(args, 'infrared', False)
    pmic_keys = getattr(args, 'pmic_keys', False)
    sspm = getattr(args, 'sspm', False)
    mcupm = getattr(args, 'mcupm', False)
    retention = getattr(args, 'ufs_retention', False)
    probe = getattr(args, 'ccci_probe', False)
    window = getattr(args, 'ram_window', None)
    if window is not None:
        require(window in ('guard', 'attach'),
                'MD shutdown is restricted to simulation')
        require(native and not fallback and probe, 'need passive native board')
        expected[GAUGE_NAMES[0]] = ram_window.add_entry(content, window)
    require(not probe or retention, 'CCCI probe requires guarded UFS')
    require(not retention or mcupm, 'UFS retention requires MCUPM')
    require(not mcupm or sspm, 'MCUPM requires the SSPM profile')
    require(not sspm or pmic_keys, 'SSPM requires the IRQ-only profile')
    require(not pmic_keys or getattr(args, 'pointer_buttons', False),
            'PMIC key interrupts require the button layout')
    check_bluetooth_kernel(args.gpu_kernel, bluetooth,
                           getattr(args, 'boot_probes', False),
                           getattr(args, 'otg_handover', False), infrared,
                           pmic_keys, mcupm=mcupm, lab=window is not None)
    check_file(args.firmware, FIRMWARE)
    config = args.gpu_config.read_bytes()
    image = args.gpu_kernel.read_bytes()
    check_config(args.disk_config.read_bytes(), config,
                 desktop=getattr(args, 'desktop', False), native=native,
                 audio=audio, bluetooth=bluetooth, infrared=infrared,
                 mcupm=mcupm)
    validate_kernel(config, image)
    check_drivers(config)
    kernel = gzip.decompress(image)
    require(kernel.count(args.firmware.read_bytes()) == 1,
            'missing or duplicate CSF firmware')
    if audio:
        check_file(args.speaker_firmware, SPEAKER_MODEL)
        require(kernel.count(args.speaker_firmware.read_bytes()) == 1,
                'missing or duplicate speaker firmware')
    base = args.pair / 'rescue/receiver.img'
    original = base.read_bytes()
    files = extension(original, expected['linux/initramfs'])
    files['tinux-config'] = sha(config).encode()
    check_disk(files, config)
    out.mkdir(mode=0o700)
    target = out / 'gauge.dtb'
    expected[GAUGE_NAMES[-1]] = gpu_tree(
        args.gpu_dtb, target, native=native, audio=audio, bluetooth=bluetooth)
    if getattr(args, 'pointer_buttons', False):
        require(native and not fallback and infrared,
                'pointer buttons require the two-entry native IR build')
        pointer_buttons(target)
        if sspm:
            enable_sspm(target, BUTTON_TREE, config, mcupm=mcupm)
        if retention:
            enable_retention(target, files)
        if probe:
            enable_ccci(target, config)
        expected[GAUGE_NAMES[-1]] = target.read_bytes()
    if infrared:
        check_ir(target)
    simple = None
    if fallback:
        simple = out / 'simple.dtb'
        expected[DISPLAY_NAMES[-1]] = gpu_tree(args.simple_dtb, simple)
    ram = None
    if window is not None:
        ram = ram_window.prepare(files, target, window)
        expected[RAM_NAMES[-1]] = ram.read_bytes()
    expected['debian/Image.gz'] = image
    initrd = out / 'initrd'
    extend(base, initrd, files)
    expected['linux/initramfs'] = initrd.read_bytes()
    require(extension(original, initrd.read_bytes()) == files,
            'changed rescue or disk payload')
    board.disk_kernel = args.gpu_kernel
    pack(board, out, initrd, expected[GAUGE_NAMES[0]], False,
         gauge=target, simple=simple, ram=ram)
    _, version = v4(args.stock.read_bytes())
    audit((out / 'menu.img').read_bytes(), board.loader.read_bytes(),
          expected, version, 0x40000000)
    print('Unsigned GPU menu checked. No device operation.')


if __name__ == '__main__':
    os.umask(0o077)
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('out', type=Path)
    cli.add_argument('--desktop', action='store_true',
                     help='require the built-in keyboard PWM and FUSE drivers')
    cli.add_argument('--bluetooth', action='store_true',
                     help='allow manual Bluetooth binding on native Debian')
    cli.add_argument('--boot-probes', action='store_true',
                     help='require the pinned Bluetooth kernel with probe fixes')
    cli.add_argument('--otg-handover', action='store_true',
                     help='require the pinned single-port USB handover build')
    cli.add_argument('--pmic-keys', action='store_true',
                     help='require the MT6363 key interrupt fix')
    cli.add_argument('--sspm', action='store_true',
                     help='enable the SSPM client and its SCMI transport')
    cli.add_argument('--mcupm', action='store_true',
                     help='enable the MCUPM time base on the SSPM profile')
    cli.add_argument('--ram-window', choices=('guard', 'attach'),
                     help='add a manual passive RAM trial with the lab kernel')
    cli.add_argument('--ccci-probe', action='store_true',
                     help='check LK modem handoff without Linux power control')
    cli.add_argument('--ufs-retention', action='store_true',
                     help='enable UFS RTFF and verify reads before disk unlock')
    cli.add_argument('--pointer-buttons', action='store_true',
                     help='map Func1/2 to left/right mouse buttons in Debian')
    cli.add_argument('--infrared', action='store_true',
                     help='require the onboard PWM infrared build')
    cli.add_argument('--speaker-firmware', type=Path,
                     help='private frsm-spk1.bin for the native audio build')
    layout = cli.add_mutually_exclusive_group()
    layout.add_argument('--native', action='store_true',
                        help='native DRM with only Debian 13 and USB Rescue')
    layout.add_argument('--simple-dtb', type=Path,
                        help='also offer this fallback in a three-entry menu')
    cli.add_argument('--installed-loader', type=Path,
                     help='use the three-second loader for the installed system')
    for key in ('loader', 'packer', 'pair', 'source-disk', 'stock', 'dtb',
                'kernel', 'disk-kernel', 'disk-config', 'gpu-kernel',
                'gpu-config', 'gpu-dtb', 'firmware'):
        cli.add_argument('--' + key, type=Path, required=True)
    for key in ('boot', 'stock', 'dtb', 'kernel', 'disk-kernel', 'disk-config',
                'gpu-kernel', 'gpu-config'):
        cli.add_argument('--' + key + '-sha256', required=True)
    build(cli.parse_args())
