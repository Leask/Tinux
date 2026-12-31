"""On the host, fault-inject the actual lab C bodies with synthetic devices."""

from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / 'tools'


sys.path[:0] = [str(TOOLS), str(ROOT / 'tests')]


class WindowTest(unittest.TestCase):
    def test_modem_readback(self):
        from titan2_md_lab import observer

        body = (TOOLS / 'md_status.c').read_text()
        with self.assertRaises(ValueError):
            observer('no provider', body)
        for call in ('regmap_write', 'regmap_update_bits', 'regmap_set_bits',
                     'regmap_clear_bits', 'pm_runtime_', 'ioremap', 'writel'):
            self.assertNotIn(call, body)
        fragment = body[body.index('struct tinux_md_sample {'):
                        body.index('static DEVICE_ATTR(')]
        source = Path(__file__).with_name('md_status.c').read_text()
        source = source.replace('/* TINUX_STATUS */', fragment)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / 'status'
            subprocess.run(['cc', '-std=c11', '-Wall', '-Wextra', '-Werror',
                            '-Wno-unused-parameter', '-x', 'c', '-o', out, '-'],
                           check=True, input=source.encode())
            subprocess.run([out], check=True, timeout=5)

    def test_lab_blocks_modem_power(self):
        from titan2_md_lab import block_md_switches

        parts = [
            f'static int scpsys_power_{op}_internal(struct scpsys_domain *pd)'
            '\n{\n\tint ret;\n\n\tCHANGE();\n}\n' for op in ('on', 'off')
        ]
        for broken in (parts[:1], parts[1:], parts + parts):
            with self.assertRaises(ValueError):
                block_md_switches(''.join(broken))
        patched = block_md_switches(''.join(parts))
        for body in patched.split('static int scpsys_power_')[1:]:
            self.assertLess(body.index('return -EPERM;'), body.index('CHANGE'))
        body = (TOOLS / 'ccci_window.c').read_text()
        for forbidden in ('pm_runtime_put', 'pm_runtime_get',
                          'pm_runtime_resume', 'mtk_ccci_sip(',
                          'mtk_ccci_topckgen_md_clk(', 'regmap_write'):
            self.assertNotIn(forbidden, body)

    def test_noirq_hooks(self):
        from titan2_md_lab import sleep_hooks

        sig = ('static int mtk_ccci_{}_noirq(struct device *dev)\n'
               '{{\n\tstruct mtk_ccci *ccci = dev_get_drvdata(dev);\n'
               '\n\tif (READ_ONCE(ccci->hif_on))\n\t\tstart();\n}}\n')
        fixture = sig.format('suspend') + sig.format('resume')
        patched = sleep_hooks(fixture)
        for phase, wake in (('suspend', 'false'), ('resume', 'true')):
            body = patched.split('mtk_ccci_' + phase + '_noirq(')[1].split('}')[0]
            hook = f'tinux_md_noirq(ccci, {wake});'
            self.assertEqual(body.count(hook), 1)
            self.assertLess(body.index(hook), body.index('if (READ_ONCE'))
        with self.assertRaises(ValueError):
            sleep_hooks(sig.format('suspend'))

    def test_rc_snapshots(self):
        from titan2_md_lab import clock_snapshots

        fixture = r"""
#include <linux/interrupt.h>
struct mtk_lpm_entry {
};
struct mtk_lpm_wake {
};
static void mtk_lpm_rc_names(struct mtk_lpm *lpm, bool cfg, u32 bit,
                             struct seq_buf *s)
{
    for (unsigned i = 0; i < 14; ++i) {
        unsigned v = readl(i, cfg);
\t\tif (v & bit)
            s->hits++;
    }
}
static void mtk_lpm_log_rc(struct mtk_lpm *lpm, const char *when)
{
    struct seq_buf s = {0};
\tif (!lpm->rc)
\t\treturn;
    mtk_lpm_rc_names(lpm, false, RC_REQ_FPM, &s);
    mtk_lpm_rc_names(lpm, true, RC_CFG_SW_FPM_EN, &s);
    mtk_lpm_rc_names(lpm, true, RC_CFG_SW_SRCLKEN_RC_EN, &s);
}
static ssize_t last_entry_show(void)
{
    struct mtk_lpm_entry e;
\treturn seq_buf_used(&s);
}
static ssize_t last_wake_show(void)
{
    struct mtk_lpm_wake w;
\treturn seq_buf_used(&s);
}
mtk_lpm_log_rc(lpm, "suspend entry");
mtk_lpm_log_rc(lpm, "suspend wake up");
""".replace(r'\t', '\t')
        patched = clock_snapshots(fixture)
        self.assertEqual(patched.count('readl('), 1)
        self.assertEqual(patched.count('seq_buf_printf(&s, "tinux_rc '), 2)
        self.assertIn('wake up", w.tinux_rc);', patched)
        self.assertIn('entry", e.tinux_rc);', patched)
        with self.assertRaises(ValueError):
            clock_snapshots(fixture.replace('RC_REQ_FPM', 'unknown'))
        code = patched[patched.index('static void mtk_lpm_rc_names('):
                       patched.index('static ssize_t last_entry_show(')]
        harness = r"""
#include <assert.h>
#include <stdbool.h>
#include <string.h>
typedef unsigned u32;
#define BIT(i) (1U << (i))
#define RC_REQ_FPM 1
#define RC_CFG_SW_FPM_EN 2
#define RC_CFG_SW_SRCLKEN_RC_EN 4
struct mtk_lpm { int rc; };
struct seq_buf { int hits; };
static char *saved_command_line = " rdinit=/tinux-ram-test ";
static int reads;
static unsigned readl(unsigned i, bool cfg)
{
    reads++;
    if (cfg || i == 0 || (i > 5 && i < 13))
        return ~0U;
    return i == 1 ? 1 : i == 2 ? 2 : i == 4 ? BIT(15) :
           i == 13 ? BIT(13) : 0;
}
""" + code + r"""
int main(void)
{
    struct mtk_lpm lpm = {1};
    char buf[28];
    mtk_lpm_log_rc(&lpm, "test", buf);
    assert(reads == 42 && !strcmp(buf, "100000/010000/000100/000001"));
    lpm.rc = 0;
    mtk_lpm_log_rc(&lpm, "test", buf);
    assert(reads == 42 && !*buf);
    saved_command_line = " rdinit=/init ";
    lpm.rc = 1;
    mtk_lpm_log_rc(&lpm, "test", buf);
    assert(reads == 84 && !*buf);
    return 0;
}
"""
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / 'rc'
            subprocess.run(['cc', '-std=c11', '-Wall', '-Wextra', '-Werror',
                            '-Wno-unused-parameter', '-x', 'c', '-o', out, '-'],
                           check=True, input=harness.encode())
            subprocess.run([out], check=True, timeout=5)

    def test_faults(self):
        harness = Path(__file__).with_name('ram_window.c').read_text()
        host = (TOOLS / 'ufs_window.c').read_text()
        md = (TOOLS / 'ccci_window.c').read_text()
        host = host[host.index('static bool tinux_idle('):
                    host.rindex('int tinux_ufs_idle_window(')]
        md = md[md.index('static bool tinux_attempted;'):
                md.index('static DEVICE_ATTR_ADMIN_RW(')]
        code = harness.replace('/* TINUX_HOST_BODY */', host)
        code = code.replace('/* TINUX_MODEM_BODY */', md)
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / 'test'
            subprocess.run(['cc', '-I', ROOT / 'tests', '-std=c11', '-Wall', '-Wextra', '-Werror',
                            '-Wno-unused-parameter', '-x', 'c', '-o', binary,
                            '-'], input=code.encode(), check=True)
            subprocess.run([binary], check=True, timeout=5)

    def test_kunit_source_boundary(self):
        from hashlib import sha256
        from unittest.mock import patch

        import ufs_kunit

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            core = root / ufs_kunit.CORE
            core.parent.mkdir(parents=True)
            body = 'static u32 ufshcd_pending_cmds(void) { return 0; }\n'
            body += (
                'void ufshcd_resume_command_processing(struct ufs_hba *hba)\n'
                '{\n'
                '    up_write(&hba->clk_scaling_lock);\n'
                '    blk_mq_unquiesce_tagset(&hba->host->tag_set);\n'
                '    mutex_unlock(&hba->host->scan_mutex);\n'
                '}\n'
            )
            fixture = ('OUTSIDE_FRAGMENT\n' + body +
                       '/**\n * ufshcd_scale_gear - OUTSIDE_FRAGMENT\n').encode()
            core.write_bytes(fixture)
            with self.assertRaisesRegex(ValueError, 'unrecognized UFS core'):
                ufs_kunit.source(root)
            with patch.object(ufs_kunit, 'PIN', sha256(fixture).hexdigest()):
                with (
                    patch.object(ufs_kunit, 'clock_source',
                                 return_value=('REG_SAMPLE', 'CLK_SAMPLE')),
                    patch.object(ufs_kunit, 'record_gated_clock',
                                 return_value='LAB_SAMPLE'),
                ):
                    unit = ufs_kunit.source(root)
                link = core.with_suffix('.source')
                core.rename(link)
                core.symlink_to(link)
                with self.assertRaisesRegex(ValueError, 'pinned UFS core'):
                    ufs_kunit.source(root)

        self.assertEqual(unit.count(ufs_kunit.observe_resume(body)), 1)
        for step in ('SCALE_UNLOCKED', 'QUEUES_RESUMED', 'SCAN_UNLOCKED'):
            self.assertEqual(unit.count(f'release_step(hba, {step});'), 1)
        for bad in ('', 'mutex_unlock(&hba->host->scan_mutex);' * 2):
            broken = body.replace('mutex_unlock(&hba->host->scan_mutex);', bad)
            with self.assertRaises(ValueError):
                ufs_kunit.observe_resume(broken)
        self.assertEqual(unit.count('static int tinux_guard('), 1)
        self.assertNotIn('OUTSIDE_FRAGMENT', unit)
        self.assertNotIn('int tinux_ufs_idle_window(', unit)
        self.assertNotIn('TINUX_DRAIN', unit)
        self.assertNotIn('TINUX_GUARD', unit)
        self.assertEqual(unit.count('REG_SAMPLE'), 1)
        self.assertEqual(unit.count('CLK_SAMPLE'), 1)
        self.assertEqual(unit.count('LAB_SAMPLE'), 1)

    def test_kunit_clock_pins(self):
        from hashlib import sha256
        from unittest.mock import patch

        import ufs_kunit

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            header = root / ufs_kunit.HEADER
            host = root / ufs_kunit.HOST
            host.parent.mkdir(parents=True)
            header.write_bytes(b'untrusted')
            host.write_bytes(b'untrusted')
            error = 'unrecognized UFS host '
            with self.assertRaisesRegex(ValueError, error + 'header'):
                ufs_kunit.clock_source(root)
            digest = sha256(header.read_bytes()).hexdigest()
            with patch.dict(ufs_kunit.PINS, {ufs_kunit.HEADER: digest}):
                with self.assertRaisesRegex(ValueError, error + 'driver'):
                    ufs_kunit.clock_source(root)

    def test_isolation(self):
        from ram_window import add_entry, program
        from titan2_gpu import installed_menu

        base = installed_menu()
        retention = (TOOLS / 'ufs_retention.sh').read_bytes()
        for mode in ('guard', 'attach', 'off'):
            entries = add_entry(base, mode)
            self.assertEqual(entries.count(b'\nLABEL '), 3)
            self.assertTrue(entries.startswith(
                base.replace(b'TIMEOUT 30\n', b'TIMEOUT 0\n')))
            self.assertIn(b'DEFAULT debian\n', entries)
            self.assertEqual(entries.count(b'rdinit=/tinux-ram-test '), 1)
            script = program(mode, retention)
            subprocess.run(['sh', '-n'], input=script, check=True)
            self.assertIn(b'1c001000.syscon:low-power-manager/lpm\n', script)
            self.assertIn(b'\nmode=' + mode.encode() + b'\n', script)
            steps = (b'/tinux-window lock', b'cryptsetup isLuks',
                     b'\nwait_apu\n', b'TINUX_RAM_BATTERY_OK',
                     b'step=ufs-idle', b'step=apu-window',
                     b'step=window\n', b'TINUX_WINDOW_BEGIN',
                     b'echo "$mode" > "$md/tinux_window"',
                     b'step=ufs-readback', b'step=apu-alarm',
                     b'observe_md before', b'step=alarm', b'step=apu-suspend',
                     b'echo freeze',
                     b'step=wake', b'TINUX_RAM_SUSPEND_RETURN',
                     b'. /tinux-retention', b'observe_md after', b'step=done')
            positions = [script.index(step) for step in steps]
            self.assertEqual(sorted(positions), positions)
            for item in (b'open_target', b'target-open', b'cryptsetup open',
                         b'swapon', b'switch_root', b'/dev/ccci', b'@MODE@',
                         b'@LPM@'):
                self.assertNotIn(item, script)
        with self.assertRaises(ValueError):
            add_entry(base, 'start')
        with self.assertRaises(ValueError):
            add_entry(base.replace(b'DEFAULT debian', b'DEFAULT ram'), 'off')
        with self.assertRaises(ValueError):
            program('off', retention + retention)

    def test_apu_startup(self):
        from ram_window import program

        script = program('guard', (TOOLS / 'ufs_retention.sh').read_bytes())
        self.assertNotIn(b'> "$apu"', script)
        start = script.index(b'apu_ready=')
        stop = script.index(b'disarm() {', start)
        check = script[start:stop].decode()
        prefix = 'r done, w used, r used, RISC-V '
        ready = prefix + 'deep idle, automatic run'
        # Advance time without any real waits, firmware or sysfs.
        run = """
set -eu
apu=fixture
trap 'echo "$step"' 0
cat() {
    test "$1" = fixture
    printf '%s\\n' "$state"
}
sleep() {
    test "$1" = 1
    state="$next"
}
state="$1"
next="$2"
""" + check + '\nwait_apu\nstep=done\n'
        for first, second, outcome, count in (
            (ready, ready, 'done', 1),
            ('none', ready, 'done', 2),
            ('busy', ready, 'done', 2),
            (prefix + 'running, automatic run', ready, 'done', 2),
            (prefix + 'powering off, automatic run', ready, 'done', 2),
            (prefix + 'booting, automatic run', ready, 'done', 2),
            ('none', 'busy', 'apu-timeout', 0),
            ('busy', 'r stopped', 'apu-stage', 0),
            ('none, w used', ready, 'apu-stage', 0),
            (prefix + 'deep idle', ready, 'apu-stage', 0),
            (prefix + 'stopped, automatic run', ready, 'apu-stage', 0),
            ('', ready, 'apu-stage', 0),
            (ready + '\nextra', ready, 'apu-stage', 0),
        ):
            with self.subTest(first=first, second=second):
                result = subprocess.run(
                    ['sh', '-c', run, 'test', first, second],
                    text=True, capture_output=True, timeout=4)
                self.assertEqual(result.returncode == 0, outcome == 'done')
                expected = ['TINUX_RAM_APU_WAIT']
                if count:
                    expected.append(f'TINUX_RAM_APU_READY polls={count}')
                self.assertEqual(result.stdout.splitlines(),
                                 expected + [outcome])

    def test_shutdown_only_in_simulation(self):
        from ram_window import make_tree

        with tempfile.TemporaryDirectory() as directory:
            for mode in ('off', 'start', ''):
                with self.subTest(mode=mode):
                    out = Path(directory) / 'ram.dtb'
                    with self.assertRaisesRegex(ValueError, 'UFS guard'):
                        make_tree(out.with_name('missing.dtb'), out, mode)
                    self.assertFalse(out.exists())

    def test_reject_unpinned(self):
        from titan2_md_lab import PINS, apply

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in PINS:
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text('unreviewed')
            with self.assertRaises(ValueError):
                apply(root)
            for name in PINS:
                self.assertEqual((root / name).read_text(), 'unreviewed')

    def test_ram_run_markers(self):
        from ram_window_qemu import verify_progress

        lines = [b'TINUX_RUN abcd0123 - ' + s for s in (
            b'RAM TEST', b'EXPECT DARK SCREEN FOR ABOUT 20s',
            b'SUSPEND REQUEST NEXT', b'RETURNED - CHECKING STORAGE',
            b'POWER OFF IN 90s', b'POWER OFF IN 60s', b'POWER OFF IN 30s',
            b'POWER OFF IN 5s', b'REQUESTING POWER OFF')]
        lines.insert(2, b'TINUX RAM guard - unplug USB now')
        report = b'\n'.join(lines)
        verify_progress(report, True, True, True)
        early = [lines[0], b'TINUX_RUN abcd0123 - POWER OFF IN 25s']
        verify_progress(b'\n'.join(early + lines[-2:]), False, False, False)
        for invalid in (b'', report + b'\n' + report,
                        report.replace(b'abcd0123', b'1234abcd', 1),
                        report.replace(b'abcd0123', b'unknown'),
                        b'\n'.join(lines[:-1]),
                        b'\n'.join(lines[:4] + lines[-3:])):
            with self.assertRaises(ValueError):
                verify_progress(invalid, True, True, True)
        with self.assertRaises(ValueError):
            verify_progress(report, True, False, True)

    def test_photo_shutdown(self):
        script = (TOOLS / 'ram_window.sh').read_text()
        functions = script[script.index('disarm() {'):
                           script.index('passive() {')]
        # Never run the actual poweroff, sysrq or any sysfs accesses.
        functions = functions[:functions.index('    poweroff -f')]
        functions += '    echo POWEROFF\n}\n'
        functions += script[script.index('battery() {'):
                            script.index('# Read as PID 1')]
        functions = functions.replace('/sys/class/', './fixture/')
        shell = r"""
set -eu
run=abcd0123
mode=attach
step=$1
fault=$2
cut=$3
elapsed=0
alarm=
rtc=fixture
battery_seen=yes
md_fault=
md_before=first
md_after=second
before=md
after=md
sources=RTC
ms=19000
total=622592
deepest=0
clock=0
core=0
lp=unchanged
rc_entry=entry
rc_wake=wake
case "$step" in
    apu-stage) battery_seen=no ;;
    alarm) alarm=12 ;;
    md-status-before) md_fault='emi_en=2' ;;
esac
cat() {
    if [ "$elapsed" -ge "$cut" ]; then
        case "$fault/$1" in
            low/*/capacity) echo 25; return ;;
            invalid/*/capacity) echo 101; return ;;
            bad/*/temp) echo bad; return ;;
            cold/*/temp) echo 150; return ;;
            hot/*/temp) echo 400; return ;;
            cable/*/role) echo device; return ;;
            online/*/online) echo 1; return ;;
            charging/*/status) echo Charging; return ;;
            missing/*/temp) return 1 ;;
        esac
    fi
    case "$1" in
        */wakealarm) echo 13 ;;
        */role) echo none ;;
        */online) echo 0 ;;
        */status) echo Discharging ;;
        */capacity) echo 94 ;;
        */temp) echo 268 ;;
        *) return 1 ;;
    esac
}
sleep() {
    test "$1" = 5
    if [ "$fault" = sleep ]; then return 1; fi
    elapsed=$((elapsed + 5))
    echo "TICK $elapsed"
}
"""

        shell += functions + """trap 'finish "$?"' 0
exit "$4"
"""

        def check(step, fault, cut, duration, code=0):
            with tempfile.TemporaryDirectory() as tmp:
                run = subprocess.run(
                    ['sh', '-c', shell, 'photo', step, fault, str(cut),
                     str(code)], cwd=tmp, text=True, capture_output=True,
                    timeout=5)
            self.assertEqual(run.returncode, code, run.stderr)
            lines = run.stdout.splitlines()
            ticks = [s for s in lines if s.startswith('TICK ')]
            expected = [f'TICK {t}' for t in range(5, duration + 1, 5)]
            self.assertEqual(ticks, expected)
            self.assertEqual(lines[-2:], [
                'TINUX_RUN abcd0123 - REQUESTING POWER OFF', 'POWEROFF'])
            markers = ('TINUX_RAM_OK ', 'TINUX_REJECT ')
            self.assertEqual(sum(s.startswith(markers) for s in lines), 1)
            return lines

        good = check('done', '', 0, 90)
        self.assertEqual(good.count('LP unchanged'), 3)
        self.assertEqual(good.count('MD before first'), 3)
        self.assertEqual(good.count('MD after second'), 3)
        self.assertIn('TINUX_RAM_OK attach', good)
        bad = check('md-status-before', '', 0, 90, 1)
        self.assertEqual(bad.count('MD emi_en=2'), 3)
        self.assertNotIn('LP unchanged', bad)
        self.assertIn('TINUX_REJECT md-status-before', bad)
        self.assertIn('TINUX_REJECT result', check('done', '', 0, 90, 1))
        early = check('apu-stage', '', 0, 25, 1)
        self.assertIn('TINUX_RUN abcd0123 - POWER OFF IN 25s', early)
        busy = check('alarm', '', 0, 25, 1)
        self.assertEqual(busy[:2], ['TINUX_RTC_BUSY', 'TINUX_REJECT rtc-disarm'])
        check('done', 'sleep', 0, 0)
        for fault in ('low', 'invalid', 'bad', 'cold', 'hot', 'cable',
                      'online', 'charging', 'missing'):
            with self.subTest(fault=fault):
                short = check('done', fault, 10, 10)
                self.assertIn(
                    'Ending display - battery or cable changed', short)
        check('done', 'hot', 60, 60)

    def test_sleep_record_filter(self):
        script = (TOOLS / 'ram_window.sh').read_text()
        body = script[script.index('observe_pair() {'):
                      script.index('confirm() {')]
        body = body.replace('/run/entry', '"$md/entry"')
        body = body.replace('/run/wake', '"$md/wake"')
        cmd = 'set -eu\nmd=$1\n' + body + 'observe_pair\n'
        clocks = '111110/111110/111110/000000'
        valid = [
            'unmapped', 'unchanged', 'inconsistent', 'out-of-window',
            'updated ticks=819200 md_us=25000000',
            'invalid before=blank after=ok',
            'invalid before=ok after=unmapped',
            'invalid before=unmapped after=guard',
            'invalid before=sequence after=changing',
        ]
        invalid = [
            'invalid', 'invalid before=ok after=ok',
            'invalid before=unmapped after=unmapped',
            'invalid before=ok after=arbitrary',
            'invalid before=blank after=ok extra',
            'invalid before=changing', 'invalid before=ok after=',
            'updated ticks=819201 md_us=0',
            'updated ticks=1 md_us=25000001',
        ]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for side in ('entry', 'wake'):
                (root / side).write_text(f'tinux_rc {clocks}\n')
            for record in valid + invalid:
                with self.subTest(record=record):
                    (root / 'tinux_lp').write_text(record + '\n')
                    result = subprocess.run(
                        ['sh', '-c', cmd, 'pair', tmp],
                        text=True, capture_output=True, timeout=5)
                    if record in valid:
                        self.assertEqual(result.returncode, 0, result.stderr)
                        self.assertEqual(result.stdout.splitlines(), [
                            f'TINUX_LP {record}',
                            f'TINUX_RC entry {clocks}',
                            f'TINUX_RC wake  {clocks}',
                        ])
                    else:
                        self.assertNotEqual(result.returncode, 0)
                        self.assertEqual(result.stdout, '')

    def test_ram_fixtures(self):
        from ram_window_qemu import CASES, fixture

        for phase in CASES:
            script = fixture(phase)
            self.assertIn(b'test -f /tinux-virtual', script)
            self.assertNotIn(b'echo freeze', script)
            self.assertNotIn(b'open_target', script)
            subprocess.run(['sh', '-n'], input=script, check=True)


class PowerTopologyTest(unittest.TestCase):
    def setUp(self):
        import ufs_pm as pm

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.pm = pm
        hba = self.root / 'devices/platform/ufs'
        entry = self.root / pm.HBA
        entry.parent.mkdir(parents=True)
        entry.symlink_to(hba)
        host = hba / 'host9'
        target = host / 'target9:0:0'
        self.units = {i: target / f'9:0:0:{i}' for i in pm.UNITS}
        for node in (hba, host, target, *self.units.values()):
            (node / 'power').mkdir(parents=True)
            (node / 'power/runtime_status').write_text('suspended\n')
        supplier = self.units[pm.DEVICE]
        for node, name in [(hba, 'ufshcd-mtk'), (supplier, 'ufs_device_wlun'),
                           *((self.units[i], 'sd') for i in pm.DATA)]:
            folder = self.root / name
            folder.mkdir(exist_ok=True)
            (node / 'driver').symlink_to(folder)
        self.links = {}
        bus = self.root / 'bus/scsi'
        (bus / 'devices').mkdir(parents=True)
        devlinks = self.root / 'class/devlink'
        devlinks.mkdir(parents=True)
        for i, node in self.units.items():
            (node / 'subsystem').symlink_to(bus)
            (bus / 'devices' / node.name).symlink_to(node)
            if node == supplier:
                continue
            name = f'scsi:{supplier.name}--scsi:{node.name}'
            link = self.root / 'devices/virtual/devlink' / name
            self.links[i] = link
            link.mkdir(parents=True)
            (devlinks / name).symlink_to(link)
            (link / 'sync_state_only').write_text('0\n')
            status = 'active' if i in pm.DATA else 'available'
            (link / 'status').write_text(status + '\n')
            (node / f'supplier:scsi:{supplier.name}').symlink_to(link)
            (supplier / f'consumer:scsi:{node.name}').symlink_to(link)
            (link / 'consumer').symlink_to(node)
            (link / 'supplier').symlink_to(supplier)
            (link / 'runtime_pm').write_text('1\n')

    def test_counts(self):
        result = self.pm.report(self.root)
        self.assertEqual(result['disk_drivers'], 3)
        self.assertEqual(result['disk_pm_links'], 3)
        self.assertEqual(result['other_pm_links'], 2)
        self.assertEqual(result['consumer_states'], {'suspended': 5})
        self.assertEqual(result['link_evidence'], {'both': 5})
        self.assertNotIn('9:0:0', str(result))
        (self.links[1] / 'runtime_pm').write_text('0\n')
        self.assertEqual(self.pm.report(self.root)['disk_pm_links'], 2)

    def remove_aliases(self):
        for link in self.links.values():
            a = (link / 'supplier').resolve()
            b = (link / 'consumer').resolve()
            (a / f'consumer:scsi:{b.name}').unlink()
            (b / f'supplier:scsi:{a.name}').unlink()
            (link / 'consumer').unlink()
            (link / 'supplier').unlink()

    def test_class_only(self):
        self.remove_aliases()
        result = self.pm.report(self.root)
        self.assertEqual(result['link_evidence'], {'class_only': 5})
        self.assertEqual(result['disk_pm_links'], 3)
        self.assertEqual(result['other_pm_links'], 2)
        self.assertEqual(result['disk_link_states'], {'active': 3})
        self.assertEqual(result['other_link_states'], {'available': 2})
        self.assertEqual(result['consumer_states'], {'suspended': 5})

    def test_missing_and_disabled_are_distinct(self):
        self.remove_aliases()
        link = self.links[0]
        (self.root / 'class/devlink' / link.name).unlink()
        link.rename(self.root / 'removed')
        (self.links[1] / 'runtime_pm').write_text('0\n')
        result = self.pm.report(self.root)
        self.assertEqual(result['disk_pm_links'], 1)
        self.assertEqual(result['link_evidence'],
                         {'class_only': 4, 'missing': 1})

    def test_missing_class_directory(self):
        self.remove_aliases()
        (self.root / 'class/devlink').rename(self.root / 'hidden')
        (self.root / 'devices/virtual/devlink').rename(self.root / 'old')
        with self.assertRaises(ValueError):
            self.pm.report(self.root)

    def test_dangling_alias(self):
        self.remove_aliases()
        alias = self.links[0] / 'consumer'
        alias.symlink_to(self.root / 'missing')
        with self.assertRaises(ValueError):
            self.pm.report(self.root)

    def test_partial_links(self):
        (self.links[0] / 'supplier').unlink()
        with self.assertRaises(ValueError):
            self.pm.report(self.root)

    def test_swapped_class(self):
        self.remove_aliases()
        alias = self.root / 'class/devlink' / self.links[0].name
        alias.unlink()
        alias.symlink_to(self.links[1])
        with self.assertRaises(ValueError):
            self.pm.report(self.root)

    def test_wrong_bus(self):
        self.remove_aliases()
        alias = self.root / 'bus/scsi/devices' / self.units[2].name
        alias.unlink()
        alias.symlink_to(self.units[1])
        with self.assertRaises(ValueError):
            self.pm.report(self.root)

    def test_invalid_link_attributes(self):
        self.remove_aliases()
        for key in ('status', 'runtime_pm', 'sync_state_only'):
            path = self.links[1] / key
            saved = path.read_text()
            path.write_text('unexpected\n')
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.pm.report(self.root)
            path.write_text(saved)

    def test_mismatched_endpoints(self):
        edge = self.links[0] / 'consumer'
        edge.unlink()
        edge.symlink_to(self.units[1])
        with self.assertRaises(ValueError):
            self.pm.report(self.root)

    def test_unknown_node(self):
        (self.units[0].parent / '9:0:0:11').mkdir()
        with self.assertRaises(ValueError):
            self.pm.report(self.root)

    def test_unexpected_status(self):
        (self.units[0] / 'power/runtime_status').write_text('unexpected')
        with self.assertRaises(ValueError):
            self.pm.report(self.root)


class LowPowerReportTest(unittest.TestCase):
    ENTRY = 'seq 7\nrequests md(26m,vcore) conn(emi)\nsw_requests none\n'
    WAKE = (
        'seq 7\nsources EINT_EVENT_B\nrequests md(emi)\nabort_reason 0\n'
        'timer_out 655359\nslept_ms 19999\n26m_off_ticks 327680\n'
        'vcore_off_ticks 0\ndeepest 0\nbl31_path suspend\n'
    )

    def report(self, entry=ENTRY, wake=WAKE, seq=None):
        with tempfile.TemporaryDirectory() as directory:
            paths = [Path(directory) / name for name in ('entry', 'wake')]
            paths[0].write_text(entry)
            paths[1].write_text(wake)
            args = ['sh', TOOLS / 'titan2_lpm.sh', *paths]
            if seq is not None:
                args.append(str(seq))
            return subprocess.run(args, capture_output=True, text=True,
                                  timeout=5)

    def test_pair(self):
        run = self.report(seq=7)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn('entry_requests md(26m,vcore) conn(emi)\n', run.stdout)
        self.assertIn('wake_requests md(emi)\n', run.stdout)
        self.assertIn('26m_off_ticks 327680 (50.00%)', run.stdout)
        self.assertIn('vcore_off_ticks 0 (0.00%)', run.stdout)
        self.assertIn('deepest 0', run.stdout)

    def test_reject_stale_or_incomplete_pair(self):
        self.assertNotEqual(self.report(seq=1).returncode, 0)
        for entry in ('', self.ENTRY.replace('seq 7', 'seq 6'),
                      self.ENTRY + 'requests none\n',
                      self.ENTRY.replace('sw_requests none', 'sw_requests')):
            self.assertNotEqual(self.report(entry=entry).returncode, 0)

    def test_reject_bad_measurements(self):
        for line, invalid in (
            ('timer_out 655359', 'timer_out 0'),
            ('timer_out 655359', 'timer_out 4294967296'),
            ('26m_off_ticks 327680', '26m_off_ticks 655360'),
            ('slept_ms 19999', 'slept_ms 20000'),
            ('deepest 0', 'deepest 2'),
            ('deepest 0', 'deepest 0\ndeepest 1'),
            ('deepest 0', 'deepest 00'),
            ('vcore_off_ticks 0', 'vcore_off_ticks 1+2'),
            ('abort_reason 0', 'abort_reason 1'),
            ('bl31_path suspend', 'bl31_path idle'),
            ('bl31_path suspend', 'bl31_path unknown'),
            ('sources EINT_EVENT_B', ''),
        ):
            with self.subTest(invalid=invalid):
                run = self.report(wake=self.WAKE.replace(line, invalid))
                self.assertNotEqual(run.returncode, 0)


if __name__ == '__main__':
    unittest.main()
