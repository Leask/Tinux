"""Exercise the lab-only CCF snapshot without a kernel or phone."""

from hashlib import sha256
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import titan2_md_clock as diag  # noqa: E402

STUB = r"""
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <string.h>

typedef uint64_t u64;
#define BIT_ULL(i) (1ULL << (i))
#define ARRAY_SIZE(a) (sizeof(a) / sizeof(a[0]))
#define hlist_for_each_entry(child, first, member) \
    for (child = *(first); child; child = child->member)

struct clk_core {
    const char *name;
    unsigned enable_count;
    struct clk_core *children, *child_node;
};
"""

MAIN = r"""
int main(void)
{
    struct clk_core idle = {"dsp_sel", 0, NULL, NULL};
    struct clk_core larb = {"ven1_larb", 2, NULL, &idle};
    struct clk_core venc = {"venc_ck", 1, &larb, NULL};
    struct clk_core sel = {"venc_sel", 2, &venc, NULL};
    struct clk_core mm = {"top_mminfra_sel", 1, NULL, &sel};
    struct clk_core root = {"univpll_d5", 2, &mm, NULL};
    struct tinux_d5 s = {0};
    tinux_d5_scan(&root, &s, 0);
    assert(!s.cut && s.active == 0x3803 && s.direct == 0x2802);

    root.enable_count = 3;
    larb.name = "unlisted";
    s = (struct tinux_d5){0};
    tinux_d5_scan(&root, &s, 0);
    assert(!s.cut && s.direct == (0x803 | OTHER_BIT));
    assert(s.active == (0x1803 | OTHER_BIT));

    root.enable_count = 1;
    s = (struct tinux_d5){0};
    tinux_d5_scan(&root, &s, 0);
    assert(s.cut && !(s.direct & 1));

    struct clk_core wide[97] = {0};
    root.children = wide;
    for (unsigned i = 1; i < ARRAY_SIZE(wide); i++)
        wide[i - 1].child_node = &wide[i];
    s = (struct tinux_d5){0};
    tinux_d5_scan(&root, &s, 0);
    assert(s.cut && s.active == 1 && s.direct == 0);

    root.children = &root;
    s = (struct tinux_d5){0};
    tinux_d5_scan(&root, &s, 0);
    assert(s.cut && s.visited == 9 && s.direct == 0);
    return 0;
}
"""

FIXTURE = (diag.DOC + '\n */\n' + diag.LOCAL + '\n' + diag.BUSY +
           '\t\tclk_enable_unlock(flags);\n\t\tret = -EBUSY;\n\t}\n'
           '\tclk_prepare_unlock();\n' + diag.END)


class ClockTest(unittest.TestCase):
    def test_ccf_counts(self):
        self.assertEqual(len(diag.CLOCKS), len(set(diag.CLOCKS)))
        self.assertEqual(diag.CLOCKS[-1], 'other')
        with tempfile.TemporaryDirectory() as folder:
            exe = Path(folder) / 'clock'
            subprocess.run(
                ['cc', '-std=c11', '-Wall', '-Wextra', '-Werror',
                 f'-DOTHER_BIT=BIT_ULL({len(diag.CLOCKS) - 1})',
                 '-x', 'c', '-', '-o', exe], check=True, text=True,
                input=STUB + diag.TRACE + MAIN)
            subprocess.run([exe], check=True, timeout=4)

    def test_patch_scoping(self):
        source = diag.patch(FIXTURE)
        self.assertIn(diag.BUSY + diag.SCAN + '\t\tclk_enable_unlock', source)
        self.assertIn('clk_prepare_unlock();\n' + diag.REPORT + diag.END,
                      source)
        self.assertNotIn('pr_info', diag.TRACE)
        self.assertIn('ret = -EBUSY;', source)
        for broken in (FIXTURE + FIXTURE, FIXTURE.replace('unlock', 'other'),
                       FIXTURE.replace(diag.BUSY, '')):
            with self.assertRaises(ValueError):
                diag.patch(broken)

    def test_file_pin(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / diag.DRIVER
            source.parent.mkdir(parents=True)
            source.write_text(FIXTURE)
            with self.assertRaises(ValueError):
                diag.apply(root)
            with patch.object(diag, 'PIN', sha256(FIXTURE.encode()).hexdigest()):
                diag.apply(root)
                self.assertEqual(source.read_text(), diag.patch(FIXTURE))
                with self.assertRaises(ValueError):
                    diag.apply(root)
                source.unlink()
                target = root / 'target'
                target.write_text(FIXTURE)
                source.symlink_to(target)
                with self.assertRaises(ValueError):
                    diag.apply(root)
                self.assertEqual(target.read_text(), FIXTURE)
