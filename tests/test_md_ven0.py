"""Cold MM_INFRA leaf handoff in the diskless lab. No devices or register writes."""

from hashlib import sha256
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import titan2_md_pid1 as pid  # noqa: E402
import titan2_md_ven0 as ven  # noqa: E402

STUB = r"""
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>

struct kernel_param { int unused; };
#define DEFINE_SPINLOCK(name) int name
#define spin_lock_irqsave(l, f) do { assert(!*(l)); *(l) = 1; (f) = 1; } while (0)
#define spin_unlock_irqrestore(l, f) do { assert(*(l) && (f)); *(l) = 0; } while (0)
#define sysfs_emit(buf, fmt, s) ((void)kp, sprintf(buf, fmt, s))
#include <string.h>

typedef uint32_t u32;
#define MT6878_POWER_DOMAIN_VEN0 9
#define MT6878_POWER_DOMAIN_VDE0 19
#define MT6878_POWER_DOMAIN_MM_PROC_DORMANT 20
#define PWR_ON_BIT (1U << 2)
#define PWR_ON_2ND_BIT (1U << 3)
#define MT6878_PWR_ACK (1U << 30)
#define MT6878_PWR_ACK_2ND (1U << 31)
#define MTK_SCPD_KEEP_DEFAULT_OFF 1
#define MTK_SCPD_CAPS(pd, flag) ((pd)->caps & (flag))

struct scpsys_domain_data { unsigned ctl_offs; };
static const struct scpsys_domain_data scpsys_domain_data_mt6878[] = {
    [MT6878_POWER_DOMAIN_VEN0] = {0xe40},
    [MT6878_POWER_DOMAIN_VDE0] = {0xe38},
    [MT6878_POWER_DOMAIN_MM_PROC_DORMANT] = {0xe7c},
};
struct controller { int base; };
struct scpsys_domain {
    const struct scpsys_domain_data *data;
    struct controller *scpsys;
    bool keep_default_off;
    unsigned caps;
};
static bool titan;
static int error;
static unsigned reads, expected;
static u32 sample;
static bool of_machine_is_compatible(const char *name)
{
    return titan && strcmp(name, "unihertz,titan2") == 0;
}
static int regmap_read(int base, unsigned reg, u32 *value)
{
    assert(base == 12 && reg == expected);
    reads++;
    if (error)
        return error;
    *value = sample;
    return 0;
}
"""
MONITOR = ven.MONITOR.partition('static const struct kernel_param_ops')[0]
MAIN = r"""
    return pd->keep_default_off;
}

int main(void)
{
    struct controller ctl = {12};
    struct scpsys_domain pd = { .scpsys = &ctl };
    assert(!at_probe(&pd));
    pd.data = &scpsys_domain_data_mt6878[9];
    assert(!at_probe(&pd));
    titan = true;
    pd.data = &scpsys_domain_data_mt6878[0];
    assert(!at_probe(&pd));
    pd.caps = MTK_SCPD_KEEP_DEFAULT_OFF;
    assert(at_probe(&pd) && !reads);
    pd.caps = 0;
    for (unsigned id = 0; id <= 20; ++id) {
        pd.data = &scpsys_domain_data_mt6878[id];
        if (id != 9 && id != 19 && id != 20) {
            unsigned before = reads;
            assert(!at_probe(&pd) && reads == before);
            continue;
        }
        expected = id == 9 ? 0xe40 : (id == 19 ? 0xe38 : 0xe7c);
        error = -5;
        assert(!at_probe(&pd));
        error = 0;
        for (unsigned mask = 0; mask < 16; ++mask) {
            sample = 0x12U | ((mask & 3U) << 2) | ((mask >> 2) << 30);
            assert(at_probe(&pd) == (mask == 0));
        }
    }
    assert(reads == 3 * 17);
    char report[20];
    assert(tinux_mm_get(report, NULL) == 17);
    assert(!strcmp(report, "x0123456789abcd!\n"));
    tinux_mm_len = 0;
    memset(tinux_mm_log, 0, sizeof(tinux_mm_log));
    sample = 0xc000000cU;
    assert(!at_probe(&pd));
    tinux_mm_note(&pd, 'U');
    tinux_mm_note(&pd, 'D');
    sample = 0;
    assert(at_probe(&pd));
    assert(tinux_mm_get(report, NULL) == 5);
    assert(!strcmp(report, "fUD0\n"));
    assert(reads == 3 * 17 + 2);
    return 0;
}
"""
FIXTURE = (ven.FIELD + ven.POWER + ven.UP + ven.OFF + ven.FUNCTION + '\n' + ven.FIRST +
           '\nif (' + ven.CAP + ')\ninit();\nif (' + ven.CAP + ' && off)')


class VenTest(unittest.TestCase):
    def test_all_switch_and_ack_combinations(self):
        with TemporaryDirectory() as folder:
            exe = Path(folder) / 'ven'
            code = (STUB + MONITOR + ven.COLD +
                    'static bool at_probe(struct scpsys_domain *pd)\n{\n'
                    + ven.INIT + MAIN)
            subprocess.run(
                ['cc', '-std=c11', '-Wall', '-Wextra', '-Werror',
                 '-x', 'c', '-', '-o', exe], check=True, text=True, input=code)
            subprocess.run([exe], check=True, timeout=4)

    def test_one_probe_decision_for_init_and_unwind(self):
        source = ven.patch(FIXTURE)
        self.assertEqual(source.count(ven.CAP), 1)
        self.assertEqual(source.count(ven.INIT), 1)
        self.assertEqual(source.count(ven.MONITOR), 1)
        self.assertIn(ven.UP + ven.ON, source)
        self.assertIn(ven.OFF + ven.DOWN, source)
        self.assertNotIn('regmap_', ven.MONITOR)
        self.assertNotIn('.set =', ven.MONITOR)
        self.assertIn('NULL, 0400', ven.MONITOR)
        self.assertEqual(source.count('if (pd->keep_default_off'), 3)
        for bad in (source, FIXTURE + ven.FIELD, FIXTURE + ven.CAP,
                    FIXTURE.replace(ven.FIRST, '')):
            with self.assertRaises(ValueError):
                ven.patch(bad)

    def test_require_both_pins(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            path = root / ven.DRIVER
            path.parent.mkdir(parents=True)
            path.write_text(FIXTURE)
            table = root / ven.TABLE
            table.write_text('fixture')
            digest = sha256(path.read_bytes()).hexdigest()
            header = sha256(table.read_bytes()).hexdigest()
            for src, hdr in (('', header), (digest, ''), (digest, header)):
                with patch.multiple(ven, PIN=src, TABLE_PIN=hdr):
                    if src and hdr:
                        ven.apply(root)
                        self.assertEqual(path.read_text(), ven.patch(FIXTURE))
                    else:
                        with self.assertRaises(ValueError):
                            ven.apply(root)
                        self.assertEqual(path.read_text(), FIXTURE)

    def test_only_unused_multimedia_leaves(self):
        self.assertEqual(pid.link.LEAVES, ('ven0', 'vde0', 'mm-proc-dormant'))
        self.assertCountEqual(pid.IDLE_CLIENTS, (
            'clock-controller@17000000', 'smi@17010000',
            'jpeg-encoder@17030000', 'smi@1602e000',
            'clock-controller@1602f000'))

    def test_usb_gate(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            dt = root / 'dt'
            for node in pid.IDLE_CLIENTS:
                path = dt / 'soc@0' / node / 'status'
                path.parent.mkdir(parents=True)
                path.write_bytes(b'disabled\0')
            domains = [root / 'kernel/debug/pm_genpd' / name
                       for name in pid.link.LEAVES]
            files = {'current_state': b'off-0\n', 'devices': b'',
                     'sub_domains': b''}
            for domain in domains:
                domain.mkdir(parents=True)
                for key, value in files.items():
                    (domain / key).write_bytes(value)
            with patch.object(pid, 'SYS', root), patch.object(pid, 'step'):
                pid.multimedia_idle(dt)
                for i, domain in enumerate(domains):
                    for key, flag in zip(files, '148', strict=True):
                        path = domain / key
                        path.write_bytes(b'on\n')
                        for expected in (flag, '3'):
                            with self.assertRaises(pid.link.LeafRefusal) as ctx:
                                pid.multimedia_idle(dt)
                            code = ['0'] * 3
                            code[i] = expected
                            self.assertEqual(ctx.exception.flags,
                                             ''.join(code).encode())
                            path.unlink(missing_ok=True)
                        path.write_bytes(files[key])
                for d, state in zip(domains, (b'on', b'off-1', b'\xff'),
                                    strict=True):
                    (d / 'current_state').write_bytes(state)
                with self.assertRaisesRegex(pid.link.LeafRefusal, '123'):
                    pid.multimedia_idle(dt)
                for d in domains:
                    (d / 'current_state').write_bytes(files['current_state'])
                for node in pid.IDLE_CLIENTS:
                    path = dt / 'soc@0' / node / 'status'
                    path.unlink()
                    with self.assertRaises(FileNotFoundError):
                        pid.multimedia_idle(dt)
                    path.write_bytes(b'okay\0')
                    with self.assertRaises(ValueError):
                        pid.multimedia_idle(dt)
                    path.write_bytes(b'disabled\0')
                pid.multimedia_idle(dt)
