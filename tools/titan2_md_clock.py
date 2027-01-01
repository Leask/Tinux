"""Instrument one refusal in the pinned, diskless Serlk lab only."""

from hashlib import sha256
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from titan2_md_names import CLOCKS  # noqa: E402

DRIVER = 'drivers/clk/clk.c'
PIN = 'c8a1455635e7b22c19006084f7b9a860814c472338cc3108e27d27c36e336bda'

# Both CCF locks are already held. No provider callbacks, allocation, new
# locks or logging here. Each enabled child contributes one parent enable
# regardless of its own count. Excess references can include framework holds.
TRACE = '''
struct tinux_d5 {
\tu64 active, direct;
\tunsigned int visited;
\tbool cut;
};

static void tinux_d5_scan(struct clk_core *core, struct tinux_d5 *s,
\t\t\t  unsigned int depth)
{
\tstatic const char * const names[] = {
''' + ''.join(f'\t\t"{name}",\n' for name in CLOCKS[:-1]) + '''
\t};
\tstruct clk_core *child;
\tunsigned int i, enabled = 0;
\tu64 bit;

\tfor (i = 0; i < ARRAY_SIZE(names); i++)
\t\tif (!strcmp(core->name, names[i]))
\t\t\tbreak;
\tbit = BIT_ULL(i);
\ts->active |= bit;
\thlist_for_each_entry(child, &core->children, child_node) {
\t\tif (++s->visited > 96) {
\t\t\ts->cut = true;
\t\t\treturn;
\t\t}
\t\tif (!child->enable_count)
\t\t\tcontinue;
\t\tif (depth >= 8) {
\t\t\ts->cut = true;
\t\t\treturn;
\t\t}
\t\tenabled++;
\t\ttinux_d5_scan(child, s, depth + 1);
\t\tif (s->cut)
\t\t\treturn;
\t}
\tif (core->enable_count > enabled)
\t\ts->direct |= bit;
\telse if (core->enable_count < enabled)
\t\ts->cut = true;
}

'''
DOC = '/**\n * clk_sleep_hw_off()'
LOCAL = '\tstruct clk_core *core, *child;\n\tunsigned long flags;'
BUSY = '\tif (child && !ignore_children) {\n'
SCAN = '''\t\tif (!strcmp(core->name, "univpll") &&
\t\t    !strcmp(child->name, "univpll_d5"))
\t\t\ttinux_d5_scan(child, &snapshot, 0);
'''
END = '\treturn ret;\n}\nEXPORT_SYMBOL_GPL(clk_sleep_hw_off);'
REPORT = '''\tif (snapshot.active)
\t\tpr_info("TINUX_D5_V1 %llx %llx %u\\n", snapshot.active,
\t\t\tsnapshot.direct, (unsigned int)snapshot.cut);
'''


def patch(source):
    before, doc, fn = source.partition(DOC)
    if (not doc or DOC in fn or len(CLOCKS) > 64 or
            any(fn.count(key) != 1 for key in (BUSY, END)) or
            '\tclk_prepare_unlock();\n' + END not in fn or
            LOCAL not in fn.partition(BUSY)[0]):
        raise ValueError('unexpected clock helper')
    fn = fn.replace(LOCAL, '\tstruct tinux_d5 snapshot = { 0 };\n' + LOCAL, 1)
    fn = fn.replace(BUSY, BUSY + SCAN).replace(END, REPORT + END)
    return before + TRACE + doc + fn


def apply(root):
    path = root / DRIVER
    if path.resolve() != root.resolve() / DRIVER:
        raise ValueError('unexpected clock source path')
    data = path.read_bytes()
    if sha256(data).hexdigest() != PIN:
        raise ValueError('unexpected clock source revision')
    path.write_text(patch(data.decode('utf-8')), encoding='utf-8')


if __name__ == '__main__':
    if len(sys.argv) != 2:
        raise SystemExit('Pass the private lab kernel source directory.')
    apply(Path(sys.argv[1]))
