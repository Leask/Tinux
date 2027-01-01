"""Generate offline transport tests from the pinned Serlk CCCI sources."""

import argparse
from hashlib import sha256
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from ccci_standby import FSM, replace, sources  # noqa: E402
import ccci_queues  # noqa: E402

HIF = 'mtk_ccci_hif.c'
CONTROL = 'mtk_ccci_ctl.c'
CTL_HASH = '7b61ee094e9f7e700b83088e7ecdc7358934c3bec95e016e3d5a230f97ddc028'

function = ccci_queues.function


def transport(hif: str) -> str:
    """Serialize publication and notification against EX_CLEARQ and stop."""
    send = function(hif, 'int mtk_ccci_send_skb')
    take = '\tspin_lock_irqsave(&ccci->tx_lock[qno], flags);'
    drop = '\tspin_unlock_irqrestore(&ccci->tx_lock[qno], flags);'
    # The exception worker takes all queue locks before swapping rings.
    # Never take a queue lock while holding ccif_lock.
    start = send.index('\tif (!READ_ONCE(ccci->hif_on))')
    check = send[start:send.index('\tch = FIELD_GET', start)]
    body = replace(send, check, '')
    body = replace(body, take, take + """
    if (!READ_ONCE(ccci->hif_on)) {
        ret = -ENODEV;
        goto unlock;
    }
    ring = &ccci->ring[qno];
    if (!ring->tx_len) {
        ret = -EINVAL;
        goto unlock;
    }""")
    notify = '\tmtk_ccci_ccif_notify(ccci, MTK_CCIF_CH_RINGQ(qno));'
    busy = body[body.index('\t/* busy:'):body.index(notify)]
    body = replace(body, busy + notify + '\n', '')
    tail = '\t\tccci->stats.tx[qno]++;\n\t}\n' + drop
    body = replace(body, tail, (
        '\t\tccci->stats.tx[qno]++;\n'
        '\t\t/* A busy peer still owns the published frame. */\n'
        '\t' + notify + '\n\t}\nunlock:\n' + drop))
    hif = replace(hif, send, body)

    # IRQ, cdev read completion and resume all use the same short gate.
    # A pending IRQ is still latched while the boot vector is in flight.
    kick = function(hif, 'void mtk_ccci_hif_kick')
    hif = replace(hif, kick, """static void tinux_enqueue(struct mtk_ccci *ccci, bool poll)
{
    unsigned long flags;

    spin_lock_irqsave(&ccci->ccif_lock, flags);
    if (READ_ONCE(ccci->hif_on)) {
        queue_work(ccci->wq, &ccci->rx_work);
        if (poll)
            queue_delayed_work(ccci->wq, &ccci->poll_work,
                               msecs_to_jiffies(MTK_CCCI_POLL_BOOT_MS));
    }
    spin_unlock_irqrestore(&ccci->ccif_lock, flags);
}

void mtk_ccci_hif_kick(struct mtk_ccci *ccci)
{
    tinux_enqueue(ccci, false);
}
""")
    resume = function(hif, 'void mtk_ccci_hif_resume')
    hif = replace(hif, resume, """void mtk_ccci_hif_resume(struct mtk_ccci *ccci)
{
    tinux_enqueue(ccci, true);
}
""")
    stop = function(hif, 'void mtk_ccci_hif_stop')
    cleanup = function(hif, 'static void mtk_ccci_hif_cleanup')
    fence = """static void tinux_drain(struct mtk_ccci *ccci)
{
    unsigned long flags;
    unsigned int q;

    spin_lock_irqsave(&ccci->ccif_lock, flags);
    WRITE_ONCE(ccci->hif_on, false);
    spin_unlock_irqrestore(&ccci->ccif_lock, flags);
    for (q = 0; q < MTK_CCCI_RINGQ_NUM; q++) {
        spin_lock_irqsave(&ccci->tx_lock[q], flags);
        spin_unlock_irqrestore(&ccci->tx_lock[q], flags);
    }
    /* Poll produces RX work. Both may enqueue themselves. */
    cancel_delayed_work_sync(&ccci->poll_work);
    cancel_work_sync(&ccci->rx_work);
}

"""
    block = stop[stop.index('\tWRITE_ONCE'):stop.index('\tmtk_ccci_cdev_reset')]
    for text in (stop, cleanup):
        updated = replace(text, block, '\ttinux_drain(ccci);\n')
        hif = replace(hif, text, updated)
    hif = replace(hif, '/**\n * mtk_ccci_hif_stop()', fence +
                  '/**\n * mtk_ccci_hif_stop()')
    # Queue diagnostics must not peek through a swapped ring pointer.
    show = function(hif, 'static int mtk_ccci_queues_show')
    return replace(hif, show, """static int mtk_ccci_queues_show(struct seq_file *s, void *unused)
{
    struct mtk_ccci *ccci = s->private;

    seq_printf(s, "hif %s\\n", READ_ONCE(ccci->hif_on) ? "on" : "off");
    /* Fixed cdev counters only. Never dereference a shared ring here. */
    mtk_ccci_cdev_debugfs(ccci, s);
    return 0;
}
""")


def terminal_faults(fsm: str) -> str:
    """An exception must either prevent READY or queue exactly one drain."""
    include = '#include <linux/iopoll.h>'
    fsm = replace(fsm, include, '#include <linux/interrupt.h>\n' + include)
    # Keep every descriptor pinned if resume failed to disarm a wake
    # reference. Mask and synchronize in process context, never in ISR.
    stop = ('\tmtk_ccci_wdt_irq_stop(ccci);\n'
            '\tmtk_ccci_ccif_irq_stop(ccci);\n'
            '\tmtk_ccci_hif_stop(ccci);')
    fsm = replace(fsm, stop, """    if (ccci->sleep.wake_irqs) {
        unsigned int i;

        if (ccci->wdt_on)
            disable_irq(ccci->irq_wdt);
        if (ccci->irqs_on)
            for (i = 0; i < ARRAY_SIZE(ccci->irq_ccif); i++)
                if (ccci->irq_ccif[i] > 0)
                    disable_irq(ccci->irq_ccif[i]);
    } else {
        mtk_ccci_wdt_irq_stop(ccci);
        mtk_ccci_ccif_irq_stop(ccci);
    }
    mtk_ccci_hif_stop(ccci);""")
    start = fsm.index('/*\n * An exception of a READY modem:')
    end = fsm.index('/* TF-A SiP service', start)
    fsm = replace(fsm, fsm[start:end], '')
    fsm = replace(fsm, 'power off on exception: %s', 'terminal on exception: %s')
    fsm = replace(fsm, 'READ_ONCE(exception_off) ? "yes" : "no"', '"yes"')
    ready = '\t\tWRITE_ONCE(ccci->state, MTK_CCCI_FSM_READY);'
    fsm = replace(fsm, ready, '\t\tif (!tinux_publish_ready(ccci))\n'
                  '\t\t\tgoto fail;')
    terminal = 'static void tinux_terminal(struct mtk_ccci *ccci)'
    fsm = replace(fsm, terminal, """static bool tinux_publish_ready(struct mtk_ccci *ccci)
{
    unsigned long flags;
    bool ok;

    spin_lock_irqsave(&ccci->ccif_lock, flags);
    ok = READ_ONCE(ccci->hif_on) && !READ_ONCE(ccci->exception) &&
         !READ_ONCE(ccci->wdt_fired);
    if (ok)
        WRITE_ONCE(ccci->state, MTK_CCCI_FSM_READY);
    spin_unlock_irqrestore(&ccci->ccif_lock, flags);
    return ok;
}

""" + terminal)
    # The reporter writes exception before acquiring ccif_lock. If it
    # wins the lock, publication observes that write. Otherwise it sees
    # READY and schedules containment. Do not join ex_work from itself.
    # Close both startup and exception admission before joining the worker.
    # Neither the lock nor the join makes peer DMA safe to tear down.
    admission = 'if (!first || ccci->tinux_uncertain_boot)'
    fsm = replace(fsm, admission, 'if (ccci->tinux_removing || !first || '
                  'ccci->tinux_uncertain_boot)')
    exit_fn = function(fsm, 'void mtk_ccci_fsm_exit')
    fsm = replace(fsm, exit_fn, """void mtk_ccci_fsm_exit(struct mtk_ccci *ccci)
{
    unsigned long flags;

    mutex_lock(&ccci->fsm_lock);
    spin_lock_irqsave(&ccci->ccif_lock, flags);
    ccci->tinux_removing = true;
    WRITE_ONCE(ccci->hif_on, false);
    spin_unlock_irqrestore(&ccci->ccif_lock, flags);
    mutex_unlock(&ccci->fsm_lock);

    /* A fault accepted before closure owns one wake reference. */
    flush_work(&ccci->ex_work);
}
""")
    start = fsm.index('/**\n * mtk_ccci_fsm_ready_exception()')
    end = fsm.index('static int mtk_ccci_fsm_show(', start)
    return replace(fsm, fsm[start:end], """void mtk_ccci_fsm_ready_exception(struct mtk_ccci *ccci)
{
    unsigned long flags;

    spin_lock_irqsave(&ccci->ccif_lock, flags);
    if (READ_ONCE(ccci->state) == MTK_CCCI_FSM_READY &&
        READ_ONCE(ccci->hif_on)) {
        WRITE_ONCE(ccci->hif_on, false);
        pm_stay_awake(ccci->dev);
        queue_work(system_long_wq, &ccci->ex_work);
    }
    spin_unlock_irqrestore(&ccci->ccif_lock, flags);
}

static void mtk_ccci_fsm_ex_work(struct work_struct *work)
{
    struct mtk_ccci *ccci = container_of(work, struct mtk_ccci, ex_work);

    mutex_lock(&ccci->fsm_lock);
    if (ccci->state == MTK_CCCI_FSM_READY && READ_ONCE(ccci->exception)) {
        ccci->ex_running++;
        tinux_terminal(ccci);
        mtk_ccci_port_unregister(ccci);
    }
    mutex_unlock(&ccci->fsm_lock);
    pm_relax(ccci->dev);
}

""")


def kernel_sources(root: Path) -> dict[str, str]:
    """For a disposable object build only. Keep the lab off the board."""
    files = sources(root, True)
    ccci_queues.adapt(files)
    path = (root / FSM).with_name(CONTROL)
    if path.is_symlink() or not path.is_file():
        raise ValueError('expected a regular exception reporter')
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != CTL_HASH:
        raise ValueError('unknown exception reporter')
    files[CONTROL] = raw.decode()
    field = 'bool tinux_uncertain_boot, tinux_active_wakeup;'
    files['mtk_ccci.h'] = replace(files['mtk_ccci.h'], field,
                                  'bool tinux_removing;\n\t' + field)
    files[HIF] = transport(files[HIF])
    files['mtk_ccci_fsm.c'] = terminal_faults(files['mtk_ccci_fsm.c'])
    ccif = 'mtk_ccci_ccif.c'
    files[ccif] = replace(files[ccif], 'ccci->wdt_fired = true;',
                          'WRITE_ONCE(ccci->wdt_fired, true);')
    return files


def source(root: Path) -> str:
    files = kernel_sources(root)
    header = files['mtk_ccci.h']
    fsm = files['mtk_ccci_fsm.c']
    hif = files[HIF]
    ring = files['mtk_ccci_ring.c']
    ccif = files['mtk_ccci_ccif.c']

    defs = [header[header.index('struct mtk_ccci_header {'):
                   header.index('#define MTK_CCCI_Q_FS')]]
    for tag in ('struct mtk_ccci_ring', 'enum mtk_ccci_fsm_state',
                'struct mtk_ccci_stats'):
        start = header.index(tag + ' {')
        defs.append(header[start:header.index('};', start) + 2])
    for code, names in (
        (header, 'MTK_CCCI_MTU MTK_CCCI_RINGQ_NUM MTK_CCIF_CH_NUM '
                 'MTK_CCIF_CH_RINGQ(n)'),
        (hif, 'MTK_CCCI_POLL_BOOT_MS MTK_CCCI_POLL_READY_MS'),
        (ring, 'PKT_HEAD_MAGIC PKT_TAIL_MAGIC PKT_OVERHEAD RB_TX_READ '
               'RB_TX_WRITE'),
        (ccif, 'CCIF_BUSY CCIF_ACK CCIF_RCHNUM CCIF_TCHNUM'),
    ):
        for name in names.split():
            line, = [s for s in code.splitlines()
                     if s.startswith('#define ') and s.split()[1] == name]
            defs.insert(0, line)
    original = sources(root, False)
    exit_fn = function(original['mtk_ccci_fsm.c'], 'void mtk_ccci_fsm_exit')
    body = [
        replace(exit_fn, 'mtk_ccci_fsm_exit(', 'control_exit('),
        function(fsm, 'void mtk_ccci_fsm_exit'),
        function(ring, 'static void mtk_ccci_ring_copy_to'),
        function(ring, 'int mtk_ccci_ring_write'),
        function(ccif, 'int mtk_ccci_ccif_notify'),
        function(hif, 'static void mtk_ccci_poll_work'),
        function(hif, 'static void tinux_enqueue'),
        function(hif, 'void mtk_ccci_hif_kick'),
        function(hif, 'void mtk_ccci_hif_resume'),
        function(hif, 'static void tinux_drain'),
        function(hif, 'void mtk_ccci_hif_stop'),
        function(hif, 'static void mtk_ccci_hif_cleanup'),
        function(ccif, 'static irqreturn_t mtk_ccci_ccif_isr'),
        function(ccif, 'void mtk_ccci_irq_wake'),
        function(fsm, 'static bool tinux_publish_ready'),
        function(fsm, 'static void tinux_terminal'),
        function(fsm, 'void mtk_ccci_fsm_ready_exception'),
        function(fsm, 'static void mtk_ccci_fsm_ex_work'),
        function(files[CONTROL], 'void mtk_ccci_fsm_exception'),
        function(ccif, 'static irqreturn_t mtk_ccci_wdt_isr'),
    ]
    # Interfaces without their driver header are local to this fixture.
    body = [f if f.startswith('static ') else 'static ' + f for f in body]
    # Inject the identical preemption before lock acquisition in both
    # senders. Sample lockdep ownership at the actual doorbell call.
    for code, name in ((original[HIF], 'control_send'),
                       (hif, 'checked_send')):
        send = function(code, 'int mtk_ccci_send_skb')
        take = '\tspin_lock_irqsave(&ccci->tx_lock[qno], flags);'
        notify = '\tmtk_ccci_ccif_notify(ccci, MTK_CCIF_CH_RINGQ(qno));'
        send = replace(send, take, '\tbefore_tx(ccci);\n' + take)
        send = replace(send, notify, '\tobserve_tx(ccci, qno);\n' + notify)
        body.append(replace(send, 'int mtk_ccci_send_skb(',
                            'static int ' + name + '('))
    fixture = (HERE / 'ccci_transport.c').read_text()
    fixture = replace(fixture, '/* TINUX_DEFS */', '\n'.join(defs))
    return replace(fixture, '/* TINUX_CODE */', '\n'.join(body))


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('kernel', type=Path)
    sys.stdout.write(source(cli.parse_args().kernel))
