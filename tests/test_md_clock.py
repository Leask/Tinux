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

typedef uint8_t u8;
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
    struct clk_core mmup = {"mmup_sel", 1, NULL, NULL};
    struct clk_core d5 = {"univpll_d5", 1, &sel, NULL};
    struct clk_core d4 = {"univpll_d4", 1, &mmup, &d5};
    struct clk_core root = {"univpll", 2, &d4, NULL};
    struct tinux_univ s = {0};
    const u8 expected[] = {0,4, 0,8, 129,32, 130,64, 4,116, 133,150};

    tinux_univ_scan(&root, &s);
    assert(!s.cut && s.count == 6);
    assert(!memcmp(s.nodes, expected, sizeof(expected)));

    larb.name = "unlisted";
    s = (struct tinux_univ){0};
    tinux_univ_scan(&root, &s);
    assert(!s.cut && s.nodes[5][1] == 0 && s.nodes[5][0] == 133);

    root.enable_count = 1;
    s = (struct tinux_univ){0};
    tinux_univ_scan(&root, &s);
    assert(s.cut && s.count == 2 && s.nodes[0][0] == 0);

    struct clk_core wide[257] = {0};
    root.children = wide;
    for (unsigned i = 1; i < ARRAY_SIZE(wide); i++)
        wide[i - 1].child_node = &wide[i];
    s = (struct tinux_univ){0};
    tinux_univ_scan(&root, &s);
    assert(s.cut && !s.count);

    root.children = &root;
    s = (struct tinux_univ){0};
    tinux_univ_scan(&root, &s);
    assert(s.cut && s.count == 32 && s.nodes[31][0] == 31);
    return 0;
}
"""

FIXTURE = (diag.DOC + '\n */\n' + diag.LOCAL + '\n' + diag.BUSY +
           '\t\tclk_enable_unlock(flags);\n\t\tret = -EBUSY;\n\t}\n'
           '\tclk_prepare_unlock();\n' + diag.END)


class ClockTest(unittest.TestCase):
    def test_wire_indices(self):
        table = '\n'.join(diag.UNIV_NAMES).encode('ascii')
        self.assertEqual(
            sha256(table).hexdigest(),
            '08b26b0e25c21aa0dd79109d41cc218b8537e08a4fc47333e52929f372a78b64')
        self.assertEqual(len(diag.UNIV_NAMES), len(set(diag.UNIV_NAMES)))
        self.assertLessEqual(len(diag.UNIV_NAMES), 256)
        self.assertEqual(diag.UNIV_NAMES[0], 'other')

    def test_ccf_counts(self):
        with tempfile.TemporaryDirectory() as folder:
            exe = Path(folder) / 'clock'
            subprocess.run(
                ['cc', '-std=c11', '-Wall', '-Wextra', '-Werror',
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
