"""Instrument one refusal in the pinned, diskless Serlk lab only."""

from hashlib import sha256
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from titan2_md_names import UNIV_NAMES  # noqa: E402

DRIVER = 'drivers/clk/clk.c'
PIN = 'c8a1455635e7b22c19006084f7b9a860814c472338cc3108e27d27c36e336bda'

# Both CCF locks are already held. No provider callbacks, allocation, new
# locks or logging here. Each enabled child contributes one parent enable
# regardless of its own count. Excess references can include framework holds.
LABELS = sorted((name, i) for i, name in enumerate(UNIV_NAMES) if i)
TRACE = '''
struct tinux_univ {
\tu8 nodes[32][2];
\tunsigned int count;
\tbool cut;
};

static u8 tinux_clock_id(const char *name)
{
\tstatic const struct {
\t\tconst char *name;
\t\tu8 id;
\t} labels[] = {
''' + ''.join(f'\t\t{{ "{name}", {i} }},\n'
              for name, i in LABELS) + '''
\t};
\tunsigned int lo = 0, hi = ARRAY_SIZE(labels);

\twhile (lo < hi) {
\t\tunsigned int mid = lo + (hi - lo) / 2;
\t\tint cmp = strcmp(name, labels[mid].name);

\t\tif (!cmp)
\t\t\treturn labels[mid].id;
\t\tif (cmp < 0)
\t\t\thi = mid;
\t\telse
\t\t\tlo = mid + 1;
\t}
\treturn 0;
}

/* Breadth first so a large branch cannot hide its sibling dividers. */
static void tinux_univ_scan(struct clk_core *root, struct tinux_univ *s)
{
\tstruct clk_core *queue[1 + ARRAY_SIZE(s->nodes)];
\tunsigned int i, visited = 0;

\tqueue[0] = root;
\tfor (i = 0; i <= s->count; i++) {
\t\tstruct clk_core *child;
\t\tunsigned int enabled = 0;

\t\thlist_for_each_entry(child, &queue[i]->children, child_node) {
\t\t\tif (++visited > 256)
\t\t\t\tgoto partial;
\t\t\tif (!child->enable_count)
\t\t\t\tcontinue;
\t\t\tif (s->count == ARRAY_SIZE(s->nodes))
\t\t\t\tgoto partial;
\t\t\ts->nodes[s->count][0] = i;
\t\t\ts->nodes[s->count][1] = tinux_clock_id(child->name);
\t\t\tqueue[++s->count] = child;
\t\t\tenabled++;
\t\t}
\t\tif (queue[i]->enable_count < enabled)
\t\t\tgoto partial;
\t\tif (i && queue[i]->enable_count > enabled)
\t\t\ts->nodes[i - 1][0] |= 0x80;
\t}
\treturn;
partial:
\ts->cut = true;
}

'''
DOC = '/**\n * clk_sleep_hw_off()'
LOCAL = '\tstruct clk_core *core, *child;\n\tunsigned long flags;'
BUSY = '\tif (child && !ignore_children) {\n'
SCAN = '''\t\tif (!strcmp(core->name, "univpll"))
\t\t\ttinux_univ_scan(core, &snapshot);
'''
END = '\treturn ret;\n}\nEXPORT_SYMBOL_GPL(clk_sleep_hw_off);'
REPORT = '''\tif (snapshot.count)
\t\tpr_info("TINUX_UNIV_V1 %*phN %u\\n", (int)snapshot.count * 2,
\t\t\tsnapshot.nodes, (unsigned int)snapshot.cut);
'''


def patch(source):
    before, doc, fn = source.partition(DOC)
    if (not doc or DOC in fn or len(UNIV_NAMES) > 256 or
            any(fn.count(key) != 1 for key in (BUSY, END)) or
            '\tclk_prepare_unlock();\n' + END not in fn or
            LOCAL not in fn.partition(BUSY)[0]):
        raise ValueError('unexpected clock helper')
    fn = fn.replace(LOCAL, '\tstruct tinux_univ snapshot = { 0 };\n' + LOCAL, 1)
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
