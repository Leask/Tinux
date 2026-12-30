/* Private first-handoff fixture. IRQ release and HIF stop are pinned code. */
#define __maybe_unused
#define power_ctrl (fault == POWER_CONTROL)
#define device_may_wakeup(dev) (fault != WAKE_DISABLED)
#define device_out_band_wakeup(dev) (fault == OOB_WAKE)
#define ARRAY_SIZE(a) (sizeof(a) / sizeof((a)[0]))
#define readl(ptr) (*(u32 *)(ptr))

static struct device modem_device;
static unsigned int cases;
static void dispatch(struct mtk_ccci *m);
static int tinux_trial(struct mtk_ccci *m);
static int mtk_ccci_fsm_start(struct mtk_ccci *m);
static void replay(enum fault inject, int expected, const char *trace);
int mtk_ccci_ccif_irq_start(struct mtk_ccci *m);
void mtk_ccci_ccif_irq_stop(struct mtk_ccci *m);
void mtk_ccci_hif_stop(struct mtk_ccci *m);

static void mtk_ccci_hif_start(struct mtk_ccci *m)
{
    assert(m->tinux_observe && m->ccism && m->ccism_exp && m->rt_data);
    m->poll_work = m->rx_work = 1;
    m->hif_on = true;
    dispatch(m);
    record('H');
}

#define request_irq(irq, handler, flags, name, m) take_irq(irq, m)

static int take_irq(int irq, struct mtk_ccci *m)
{
    assert(m->hif_on && !m->irqs_on);
    if (irq == 1)
        record('I');
    if (fault == IRQ || (fault == IRQ_SECOND && irq == 2))
        return -EIO;
    return 0;
}

static void free_irq(int irq, struct mtk_ccci *m)
{
    assert(m->hif_on && m->irq_ccif[irq - 1] == irq);
    m->irq_ccif[irq - 1] = 0;
    if (fault == NEW_IRQ)
        m->ccif_pending = 1;
    record('i');
}

static void cancel_delayed_work_sync(int *work)
{
    assert(!md.hif_on && !md.irqs_on && md.rx_work);
    assert(work == &md.poll_work && *work);
    *work = 0;
    record('p');
}

static void cancel_work_sync(int *work)
{
    assert(!md.hif_on && !md.irqs_on && !md.poll_work);
    assert(work == &md.rx_work && *work);
    *work = 0;
    if (fault == RX_WORK)
        write_index(&md.ring[1]);
    if (fault == EXP_RX)
        write_index(&md.ring_exp[0]);
    if (fault == EXCEPTION)
        md.exception = true;
    record('r');
}

static void mtk_ccci_cdev_reset(struct mtk_ccci *m)
{
    assert(!m->rx_work && !m->poll_work && m->ccism);
    record('d');
}

static u32 mtk_ccci_ccif_pending(struct mtk_ccci *m)
{
    assert(!m->hif_on && !m->irqs_on && m->ccif_clk_req);
    return fault == CHANNEL;
}

int tinux_ufs_idle_window(int (*action)(void *), void *data)
{
    assert(data == &md && md.fsm_lock && md.tinux_observe);
    int ret = tinux_guard(&hba, action, data);
    if (fault == MD_RESUMED)
        md.dev->suspended = 0;
    return ret;
}

static int recover_once(enum fault inject)
{
    modem_device = (struct device){ .suspended = inject != BAD_PM };
    md.dev = &modem_device;
    md.md_domain = inject != INVALID_OWNER;
    md.topckgen = 1;
    md.irq_ccif[0] = 1;
    md.irq_ccif[1] = inject == MISSING_IRQ ? 0 : 2;
    md.fsm_lock = inject == OWNER_BUSY;
    md.tinux_observe = inject == UNFINISHED;
    int ret = tinux_trial(&md);
    if (inject == OWNER_BUSY) {
        assert(md.fsm_lock);
        md.fsm_lock = 0;
        cases++;
        return ret;
    }
    assert(!md.fsm_lock);
    assert(tinux_trial(&md) == -EPERM);
    if (md.tinux_observe)
        assert(mtk_ccci_fsm_start(&md) == -EPERM);
    cases++;
    return ret;
}

static void recovery_cases(void)
{
    /* i releases one IRQ, p/r drain poll and RX, d purges cdev queues. */
#define DRAIN "KCcNERHIBFQiiprd"
#define GET_PM DRAIN "KG"
#define PUT_PM GET_PM "WP"
#define FINISH PUT_PM "KATVKL"
    replay(NONE, 0, FINISH);
    replay(NO_ACK, -EIO, "K");
    replay(CLOCK_REQUEST, -EIO, "KC");
    replay(BULK, -EIO, "KCcL");
    replay(NO_RING, -ENOMEM, "KCcL");
    replay(SHORT_RING, -ENOSPC, "KCcL");
    replay(NO_EXP, -ENOMEM, "KCcNL");
    replay(SHORT_EXP, -ENOSPC, "KCcNL");
    replay(NO_RUNTIME, -ENOMEM, "KCcNEL");
    replay(IRQ, -EIO, "KCcNERHIprdL");
    replay(BROM_LATE, 0, FINISH);
    assert(polls == 3);
    replay(BROM_TIMEOUT, -ETIMEDOUT, DRAIN "L");
    assert(polls == 100);
    replay(LATE_LOSS, -EIO, DRAIN "KL");
    replay(GET, -EIO, GET_PM "L");
    replay(PUT, -EIO, PUT_PM "L");
    replay(STILL_ON, -EIO, PUT_PM "KL");
    replay(UNKNOWN_ACK, -EIO, PUT_PM "KL");
    replay(FLIGHT, -EIO, PUT_PM "KAL");
    replay(GATE, -EIO, PUT_PM "KATL");
    replay(GATE_READ, -EIO, PUT_PM "KATVL");
    replay(PARTIAL, -EIO, PUT_PM "KATVL");
    replay(RETURNED, -EIO, FINISH);
    replay(RESUMING, -EBUSY, "");
    replay(BUSY, -EBUSY, "");
    replay(BAD_H8, -EBUSY, "");
    replay(INTERRUPTED, -EIO, FINISH);
    replay(LATE_IO, -EIO, FINISH);
    replay(RELEASE, -EIO, FINISH);
    replay(BAD_PM, -EPERM, "");
    replay(PM_PENDING, -EIO, PUT_PM "L");
    replay(PM_HELD, -EIO, PUT_PM "L");
    replay(PM_POSITIVE, 0, FINISH);
    replay(RX_WORK, -EBUSY, DRAIN "L");
    replay(EXP_RX, -EBUSY, DRAIN "L");
    replay(NEW_IRQ, -EBUSY, DRAIN "L");
    replay(CHANNEL, -EBUSY, DRAIN "L");
    replay(EXCEPTION, -EBUSY, DRAIN "L");
    replay(RX_LATE, -EIO, FINISH);
    replay(LATE_RELEASE, -EIO, FINISH);
    replay(INVALID_OWNER, -EPERM, "");
    replay(IRQ_SECOND, -EIO, "KCcNERHIiprdL");
    replay(MISSING_IRQ, -EPERM, "");
    replay(OWNER_BUSY, -EBUSY, "");
    replay(LATE_PM, -EIO, FINISH);
    replay(UNFINISHED, -EPERM, "");
    replay(MD_RESUMED, -EIO, FINISH);
    replay(WAKE_DISABLED, -EPERM, "");
    replay(OOB_WAKE, -EPERM, "");
    replay(POWER_CONTROL, -EPERM, "");
    printf("Recovery passed %u offline shutdown traces.\n", cases);
}
