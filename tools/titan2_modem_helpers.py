"""Emit a notify-capable main.c for a verified Serlk tools checkout."""

from hashlib import sha256
from pathlib import Path
import sys

# fd474ffcb63b75a736083e1a8ab9d86c9fefa7b2. Pin the whole archive
# before building. Keep generated GPL sources outside this checkout.
PINS = {
    'ccci-fsd': ('101d8578ac2913db189fc51921841498'
                 '2155c963372f16fd853b2a8cfe32f140'),
    'ccci-rpcd': ('b397ce0207a40efa73628f93ef3827d7'
                  '91f792801e5b9a4c4b9a3ae0a4930f5d'),
}

# Single public libsystemd ABI, also available on minimal Debian builders.
NOTIFY = """
extern int sd_notify(int unset_environment, const char *state);
"""

# Require both Z: and V: and check the same record as t2-modem-nvcheck.
# Use the daemon's own confined lookup and inspect the effective overlay.
CHECK_FS = """
static int tinux_record(struct fsd *fsd, struct fsd_path *p,
                        enum fsd_layer layer)
{
    struct stat st;
    int fd, ok;

    if (sb_stat(fsd, p, layer, &st) || !S_ISREG(st.st_mode))
        return 0;
    fd = sb_open_file(fsd, p, layer, 0, 0, 0);
    if (fd < 0)
        return 0;
    ok = !fstat(fd, &st) && S_ISREG(st.st_mode) &&
         st.st_size == 192 + 2 * 1120;
    close(fd);
    return ok;
}

static int tinux_drives(struct fsd *fsd)
{
    struct fsd_path p = { .rel = "NVRAM/NVD_DATA/D2A0_007" };
    struct fsd_lookup lk;
    int common = 0;

    for (struct fsd_drive *d = fsd->drives; d->letter; d++) {
        if (d->ro_fd < 0 || d->rw_fd < 0)
            continue;
        if (d->letter == 'Z')
            p.drv = d;
        if (d->letter == 'V')
            common = 1;
    }
    return p.drv && common && tinux_record(fsd, &p, LAYER_RO) &&
           !sb_lookup(fsd, &p, &lk) && lk.layer != LAYER_NONE &&
           (lk.layer == LAYER_RO || tinux_record(fsd, &p, lk.layer));
}
"""


def insert(text: str, anchor: str, extra: str) -> str:
    if text.count(anchor) != 1:
        raise ValueError('unexpected helper source layout')
    return text.replace(anchor, extra + anchor)


def generate(folder: Path) -> str:
    """A successful replay must never send a live readiness notification."""
    name = folder.name
    path = folder / 'src/main.c'
    if name not in PINS or path.is_symlink() or not path.is_file():
        raise ValueError('invalid helper source')
    data = path.read_bytes()
    if sha256(data).hexdigest() != PINS[name]:
        raise ValueError('unrecognized helper source')
    text = data.decode('utf-8')
    if name == 'ccci-fsd':
        text = insert(text, 'static int serve(', NOTIFY + CHECK_FS + '\n')
        return insert(text, '\tfsd_journal(fsd, "START ', """
    if (stop || !tinux_drives(fsd) || sd_notify(1, "READY=1") <= 0) {
        fsd_log(fsd, 0, "Tinux FS readiness failed");
        close(fd);
        return 1;
    }
""")

    text = insert(text, 'static int serve(', NOTIFY + '\n')
    text = insert(text, '\tfd = open_port(r, dev);', """
    if (!d->image || d->raw || d->window_size != 65536) {
        rpcd_log(r, 0, "Tinux requires a container and a 64 KiB window");
        return 1;
    }
""")
    text = insert(text, '\trpcd_log(r, 0, "serving ', """
    if (stop || !d->prepared || !d->window ||
        sd_notify(1, "READY=1") <= 0) {
        rpcd_log(r, 0, "Tinux RPC readiness failed");
        goto release_port;
    }
""")
    return insert(text, '\tif (d->window)\n\t\tmunmap(', 'release_port:\n')


if __name__ == '__main__':
    if len(sys.argv) != 2:
        sys.exit('expected a verified ccci-fsd or ccci-rpcd directory')
    sys.stdout.write(generate(Path(sys.argv[1])))
