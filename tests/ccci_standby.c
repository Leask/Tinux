/* Offline CCCI standby replay. Never loads a driver or opens a device. */
#ifdef NDEBUG
#error Standby replay requires assertions
#endif
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef uint32_t u32;
#define BIT(n) (1U << (n))
#define GENMASK(h, l) ((BIT((h) + 1) - 1) & ~(BIT(l) - 1))
#define FIELD_GET(mask, word) ((mask) & (word)) /* channel starts at bit 0 */
#define ARRAY_SIZE(a) (sizeof(a) / sizeof((a)[0]))
#define READ_ONCE(v) (v)
#define WRITE_ONCE(v, x) ((v) = (x))
#define le32_to_cpu(v) (v)
static void dev_info(const void *dev, const char *fmt, ...) {}
#define dev_warn(...) ((void)0)
#define dev_err(...) ((void)0)

/* PINNED_TYPES */

enum failure {
    CLEAN, CLOCK_GET, CLOCK_PUT, HOLD, FIRST_ROM, SECOND_ROM, BOOT_REPLY,
    HS1_LOST, HEADER, PATTERN, NO_RUNTIME, HS2_LOST, FS_BUSY, HS2_FAULT,
    LOCKED, NO_WAKE, OUT_OF_BAND, POLL_ONLY, NO_WDT, MISSING_LINE,
    WAKE_A, WAKE_B, WAKE_WDT, WAKE_NONE, ARM_RACE, WATCHDOG, DUPLICATE,
    LOST_DOMAIN, LOST_REF, NO_PATH, NO_ACTIVE_WAKE, LATE_NO_WAKE,
    DISARM, ROLLBACK, PASSIVE, STOPPED,
    BOUND, BUSY_LIMIT, RELEASE_EXCEPTION, RELEASE_WDT, RELEASE_ACK,
    OFF_BUSY, FLIGHT_ON, ON_BUSY, ON_NO_ACK, ON_UNKNOWN,
    LK_IRQ, GAP_IRQ, OFF_CHECK, GATED_CHECK, ON_CHECK, VECTOR_CHECK,
    FINAL_CHECK, VECTOR_IRQ, ARM_CLOSE, NOIRQ_CLOSE, NOIRQ_WDT, NOIRQ_PATH,
    BAD_PHANDLE, AUTO_BOUND, DEFER, ADD_FAILED, NO_CLEANUP, LAST
};

struct arm_smccc_res { unsigned long a0, a1, a2, a3; };
struct mtk_ccci_header { u32 data[2], status, reserved; };
struct mtk_ccci_ccif_snap { int unused; };
struct device {
    bool wake, path, out_of_band, pm_domain, runtime_pm, pinned;
};
struct of_phandle_args { bool np; };
struct mtk_ccci {
    struct device *dev;
    enum mtk_ccci_fsm_state state;
    int irq_ccif[2], irq_wdt, rt_len, ex_channels;
    bool fsm_lock, ccif_clk_req, lk_modem_gone, md_domain_held, md_domain;
    bool hif_on, irqs_on, wdt_on, hs1_valid, hs1_pending, hs2_seen, exception;
    bool tinux_uncertain_boot, tinux_active_wakeup, wdt_fired;
    int tx_seq[1], rx_seq[1], ccif_pending, rxq_blocked;
    struct { unsigned long fs_rpc; } stats;
    struct { u32 head_pattern, tail_pattern; } hs1_query;
    struct { unsigned int suspends, wake_irqs, md_lp_before; } sleep;
    unsigned char rt_answer[1];
};

static enum failure fault;
static struct device device;
static struct mtk_ccci md;
static unsigned int gets_pm, puts_pm, arms, disarms, armed, cycles, releases;
static unsigned long jiffies;
#if STRICT
static unsigned int checks;
#endif
static char trace[96];
static bool ccif_clk_hold;

static int event(char c)
{
    size_t n = strlen(trace);
    assert(n < sizeof(trace) - 1);
    trace[n] = c;
    return 0;
}

/* Trace order on success. Uppercase events cover the boot clock (C/L),
 * CCIF and HIF setup (I/H/A), boot ROM (B), PM references (G/P), flight
 * mode (F/f), MD clocks (t/T), CCB and data setup (J/D), supplies (S),
 * boot vector and watchdog (U/W), handshake (1/2) and ports (R).
 * Lowercase a..l denote the individual sleep and resume calls below.
 * All low-level operations are mocks.
 */
/* Simulated clock: one tick per ms, no sleeps on the test host. */
#define msecs_to_jiffies(x) (x)
#define jiffies_to_msecs(x) ((unsigned int)(x))
#define time_after(a, b) ((long)((b) - (a)) < 0)
#define time_after_eq(a, b) ((long)((a) - (b)) >= 0)
#define msleep(n) (jiffies += (n))
#define mdelay(n) do { assert((n) == 4); jiffies += (n); } while (0)
#define wait_event_timeout(q, cond, t) (advance(t), (long)!!(cond))

#ifdef TINUX_PAIRED
static void exchange(const char *event, const char *reply)
{
    char input[32];

    puts(event);
    fflush(stdout);
    assert(fgets(input, sizeof(input), stdin) && !strcmp(input, reply));
}
#endif

static void advance(unsigned long ms)
{
    assert(md.ccif_clk_req && md.md_domain_held && md.fsm_lock);
    if (md.state == MTK_CCCI_FSM_WAIT_HS1) {
        assert(ms == MTK_CCCI_HS1_TIMEOUT_MS);
        assert(md.hif_on);
        if (STRICT && fault == VECTOR_IRQ)
            assert(md.hs1_pending);
        md.hs1_pending = fault != HS1_LOST;
        jiffies += md.hs1_pending ? 1 : ms;
        return;
    }
    assert(md.state == MTK_CCCI_FSM_WAIT_HS2);
#ifdef TINUX_PAIRED
    if (fault != HS2_LOST && fault != HS2_FAULT)
        exchange("wait-hs2", "helpers-ok\n");
#endif
    jiffies += ms;
    if ((fault == FS_BUSY && jiffies < 62000) ||
        (fault == BUSY_LIMIT && jiffies < 100000))
        md.stats.fs_rpc++;
    else if (fault == HS2_FAULT)
        md.exception = true;
    else if (fault != HS2_LOST)
        md.hs2_seen = true;
}

static void mtk_ccci_sip(struct mtk_ccci *m, int cmd, int op, int arg,
                         struct arm_smccc_res *res)
{
    assert(m == &md && md.fsm_lock && !arg);
    *res = (struct arm_smccc_res){0};
    switch (cmd) {
    case CCCI_SIP_CCIF_CLK_REQUEST:
        assert(!md.ccif_clk_req);
        event('C');
        res->a0 = fault == CLOCK_GET;
        break;
    case CCCI_SIP_CCIF_CLK_RELEASE:
        assert(md.ccif_clk_req && ++releases == 1);
        assert(md.state != MTK_CCCI_FSM_READY || !STRICT);
        if (fault == RELEASE_EXCEPTION)
            md.exception = true;
        if (fault == RELEASE_WDT)
            md.wdt_fired = true;
        event('L');
        res->a0 = fault == CLOCK_PUT;
        break;
    case CCCI_SIP_MD_FLIGHT_MODE_SET:
        res->a0 = !op && fault == FLIGHT_ON;
        event(op ? 'F' : 'f');
        break;
    case CCCI_SIP_MD_POWER_CONFIG:
        if (op == CCCI_SIP_PWR_CHECK_DONE) {
            res->a0 = fault == (md.lk_modem_gone ? SECOND_ROM : FIRST_ROM);
        } else if (op == CCCI_SIP_PWR_CHECK_FLAG) {
            event('B');
            if (fault == (md.lk_modem_gone ? GAP_IRQ : LK_IRQ))
                md.ccif_pending = 1;
        } else {
            assert(op == CCCI_SIP_PWR_KERNEL_BOOT_UP);
            res->a0 = fault == BOOT_REPLY;
            event('U');
            if (fault == VECTOR_IRQ)
                md.ccif_pending = 1;
        }
        break;
    default:
        abort();
    }
}

/* The firmware reference and power state are independent. Attachment
 * installs a PM consumer only. No runtime reference may be taken here.
 */
#define EPROBE_DEFER 517
#define GENPD_FLAG_ACTIVE_WAKEUP BIT(3)
static struct { unsigned int flags; } provider;
#define pd_to_genpd(domain) (&provider)
#define of_parse_phandle_with_args(node, key, cells, index, args) \
    parse_domain(key, cells, index, args)
#define of_node_put(node) do { assert(node); (node) = false; } while (0)
#define dev_err_probe(dev, ret, ...) (ret)
#define __module_get(module) do { device.pinned = true; } while (0)
#define pm_runtime_enable(dev) ((dev)->runtime_pm = true)
#define pm_runtime_disable(dev) ((dev)->runtime_pm = false)
#define pm_genpd_remove_device(dev) do { \
    assert(!(dev)->runtime_pm && (dev)->pm_domain); \
    (dev)->pm_domain = false; \
} while (0)

static int parse_domain(const char *name, const char *cells, int index,
                        struct of_phandle_args *args)
{
    assert(!strcmp(name, "mediatek,modem-power-domain") && !index);
    assert(!strcmp(cells, "#power-domain-cells"));
    if (fault == PASSIVE)
        return -ENOENT;
    if (fault == BAD_PHANDLE)
        return -EINVAL;
    args->np = true;
    return 0;
}

static int of_genpd_add_device(struct of_phandle_args *args, struct device *d)
{
    assert(args->np && !d->pm_domain && !d->runtime_pm);
    if (fault == DEFER)
        return -ENOENT;
    if (fault == ADD_FAILED)
        return -EIO;
    provider.flags = fault == NO_ACTIVE_WAKE ? 0 : GENPD_FLAG_ACTIVE_WAKEUP;
    d->pm_domain = true;
    return 0;
}

static int devm_add_action_or_reset(struct device *d, void (*reset)(void *),
                                    void *data)
{
    assert(d == data && d->runtime_pm && d->pm_domain);
    if (fault != NO_CLEANUP)
        return 0;
    reset(data);
    return -ENOMEM;
}

static int pm_runtime_resume_and_get(struct device *dev)
{
    assert(dev == &device && gets_pm == puts_pm && md.ccif_clk_req);
    assert(dev->runtime_pm && dev->pm_domain && dev->pinned);
    assert(!STRICT || !md.hif_on);
    gets_pm++;
    return event('G');
}

static int pm_runtime_put_sync(struct device *dev)
{
    assert(dev == &device && gets_pm == puts_pm + 1 && md.md_domain_held);
    assert(!STRICT || !md.hif_on);
    puts_pm++;
    return event('P');
}

#if STRICT
/* The kernel fixture replays register reads. The FSM fixture injects
 * that provider's result at each boundary, including after release.
 */
static bool tinux_md_verified(struct device *dev, bool on)
{
    assert(dev == &device && md.fsm_lock);
    assert(checks < 5 && on == (checks >= 2));
    assert(gets_pm == 1U + on && puts_pm == 1 && md.md_domain_held == on);
    assert(md.hif_on == (checks == 4));
    assert(releases == (checks == 4));
    return fault != OFF_CHECK + checks++;
}
#endif

static int mtk_ccci_md_pwr_ack(struct mtk_ccci *m)
{
    assert(m == &md);
    if (gets_pm == 2 && puts_pm == 1) {
        if (fault == ON_UNKNOWN)
            return -ENODEV;
        if (fault == ON_NO_ACK || (releases && fault == RELEASE_ACK))
            return 0;
    }
    return !gets_pm || gets_pm > puts_pm;
}

#define pm_runtime_active(d) (gets_pm > puts_pm && fault != ON_BUSY)
#define pm_runtime_suspended(d) (gets_pm == puts_pm && fault != OFF_BUSY)
#define regmap_read(map, reg, out) (*(out) = TOPCKGEN_MD1_CLK_MASK, 0)
#define mtk_ccci_supplies_set(m) event('S')
#define mtk_ccci_topckgen_md_clk(m, on) event((on) ? 'T' : 't')
#define mtk_ccci_wdt_irq_stop(m) ((m)->wdt_on = false)
#define mtk_ccci_wdt_irq_start(m) ((m)->wdt_on = fault != NO_WDT, \
                                  (m)->wdt_on ? event('W') : -EIO)
#define mtk_ccci_port_unregister(m) event('r')
#define mtk_ccci_wait_md_sleep(m) event('s')
#define mtk_ccci_ee_reset(m) ((void)0)
#define mtk_ccci_ee_report(m) event('E')
#define mtk_ccci_ccif_start(m) event('I')
#define atomic_set(p, value) do { *(p) = (value); event('H'); } while (0)
#define atomic_read(p) (*(p))
#define queue_delayed_work(q, work, delay) ((void)0)
#define mtk_ccci_ccif_irq_start(m) ((m)->irqs_on = fault != POLL_ONLY, \
                                   (m)->irqs_on ? event('A') : -EIO)
#define mtk_ccci_ccb_init(m) event('J')
#define mtk_ccci_dpmaif_start(m) event('D')
#define mtk_ccci_dpmaif_pre_stop(m) ((void)0)
#define mtk_ccci_dpmaif_stop(m) ((void)0)
#define mtk_ccci_ccif_irq_stop(m) ((m)->irqs_on = false)
#define mtk_ccci_hif_stop(m) ((m)->hif_on = false)
#define mtk_ccci_ccif_stop(m) event('X')
#define mtk_ccci_query_boot_status(m) ((void)0)
#define mtk_ccci_rt_enabled() (fault != NO_RUNTIME)
#define mtk_ccci_rt_send(m) ((m)->hs1_valid ? event('2') : -EINVAL)
static int mtk_ccci_port_register(struct mtk_ccci *m)
{
    assert(m == &md && md.state == MTK_CCCI_FSM_READY && md.fsm_lock);
    if (STRICT) {
        assert(!md.ccif_clk_req && releases == 1);
        assert(!md.exception && !md.wdt_fired && !md.tinux_uncertain_boot);
    }
    return event('R');
}
#define kzalloc(n, flags) NULL
#define kfree(ptr) ((void)0)
#define mtk_ccci_ccif_snapshot(m, s) (-EIO)
#define mtk_ccci_ccif_read_hs(m, hdr, query) do { \
    event('1'); \
    *(hdr) = (struct mtk_ccci_header){ \
        .status = MTK_CCCI_CH_CONTROL_RX, \
        .data[1] = MTK_CCCI_CTL_MD_INIT_START_BOOT, \
        .reserved = fault == HEADER ? 0 : MTK_CCCI_CTL_MD_INIT_CHK_ID, \
    }; \
    (query)->head_pattern = MTK_CCCI_MD_FEATURE_PATTERN; \
    (query)->tail_pattern = fault == PATTERN ? 0 : MTK_CCCI_MD_FEATURE_PATTERN; \
} while (0)

static int enable_irq_wake(int irq)
{
    assert(irq >= 1 && irq <= 3 && md.fsm_lock);
    if (armed & BIT(irq - 1)) {
        assert(!STRICT && fault == DUPLICATE);
        return -EINVAL;
    }
    arms++;
    if (STRICT && fault == ARM_CLOSE && irq == 3) {
        md.hif_on = false;
        md.exception = true;
    }
    if (fault == ARM_RACE && irq == 3)
        md.exception = true;
    if (fault == WATCHDOG && irq == 3)
        md.wdt_fired = true;
    if ((int)fault == WAKE_A + irq - 1 || fault == WAKE_NONE ||
        (fault == ROLLBACK && irq == 3))
        return -EIO;
    armed |= BIT(irq - 1);
    return 0;
}

static int disable_irq_wake(int irq)
{
    assert(md.fsm_lock && (armed & BIT(irq - 1)));
    disarms++;
    if (irq == 2 && (fault == DISARM || fault == ROLLBACK))
        return -EIO;
    armed &= ~BIT(irq - 1);
    return 0;
}

static bool mutex_trylock(bool *lock)
{
    if (*lock)
        return false;
    *lock = true;
    return true;
}

#define mutex_unlock(lock) do { assert(*(lock)); *(lock) = false; } while (0)
#define device_may_wakeup(d) ((d)->wake)
#define device_awake_path(d) ((d)->path)
#define device_out_band_wakeup(d) ((d)->out_of_band)
#define dev_get_drvdata(d) (&md)
#define mtk_ccci_fsm_state_name(s) "mock"
#define mtk_ccci_dpmaif_suspend_late(m) event('a')
#define mtk_ccci_md_lp_read(m, out) event('b')
#define mtk_ccci_ccif_suspend_noirq(m) event('c')
#define mtk_ccci_hif_suspend(m) event('d')
#define mtk_ccci_dpmaif_suspend_noirq(m) event('e')
#define mtk_ccci_md_lp_report(m) event('g')
#define mtk_ccci_ccif_resume_noirq(m) event('h')
#define mtk_ccci_dpmaif_resume_noirq(m) event('i')
static void mtk_ccci_hif_resume(struct mtk_ccci *m)
{
    if (m->state == MTK_CCCI_FSM_WAIT_HS1) {
        assert(STRICT && m->hif_on && m->md_domain_held);
        assert(m->ccif_pending == (fault == VECTOR_IRQ));
        if (m->ccif_pending) {
            m->ccif_pending = 0;
            m->hs1_pending = true;
        }
        return;
    }
    event('j');
}
#define mtk_ccci_dpmaif_resume_early(m) event('k')
#define mtk_ccci_dpmaif_resume(m) event('l')

/* PINNED_CODE */

static int sleep_once(void)
{
    int ret = mtk_ccci_prepare(&device);
    if (ret)
        return ret;
    assert(md.fsm_lock && !mutex_trylock(&md.fsm_lock));
    assert(!mtk_ccci_suspend(&device));
    device.path = device.wake && fault != NO_PATH;
    if (fault == LATE_NO_WAKE)
        device.wake = false;
    ret = mtk_ccci_suspend_late(&device);
    if (!ret) {
        if (STRICT && fault == NOIRQ_CLOSE) {
            md.hif_on = false;
            md.exception = true;
        }
        if (fault == NOIRQ_WDT)
            md.wdt_fired = true;
        if (fault == NOIRQ_PATH)
            device.path = false;
        ret = mtk_ccci_suspend_noirq(&device);
        if (!ret) {
            if (STRICT && md.hif_on)
                assert(armed == 7 && !md.ccif_clk_req && md.md_domain_held);
            cycles++;
            assert(!mtk_ccci_resume_noirq(&device));
        }
        assert(!mtk_ccci_resume_early(&device));
    }
    assert(!mtk_ccci_resume(&device));
    mtk_ccci_complete(&device);
    assert(!md.fsm_lock);
    return ret;
}

static void replay(enum failure inject)
{
    device = (struct device){
        .wake = inject != NO_WAKE, .out_of_band = inject == OUT_OF_BAND,
    };
    md = (struct mtk_ccci){
        .dev = &device,
        .irq_ccif = {1, inject == MISSING_LINE ? 0 : 2}, .irq_wdt = 3,
        .state = MTK_CCCI_FSM_LK_OWNED,
    };
    fault = inject;
#if STRICT
    checks = 0;
#endif
    ccif_clk_hold = fault == HOLD;
    gets_pm = puts_pm = arms = disarms = cycles = releases = jiffies = armed = 0;
    memset(trace, 0, sizeof(trace));
    device.pm_domain = fault == AUTO_BOUND;
    int attach = mtk_ccci_md_domain_attach(&md);
    assert(!gets_pm && !puts_pm && !trace[0] && !md.md_domain_held);
    if (fault >= BAD_PHANDLE) {
        int err = fault == DEFER ? -EPROBE_DEFER : fault == ADD_FAILED ?
            -EIO : fault == NO_CLEANUP ? -ENOMEM : -EINVAL;
        assert(attach == err && !md.md_domain && !device.pinned);
        assert(!device.runtime_pm && device.pm_domain == (fault == AUTO_BOUND));
        return;
    }
    assert(!attach && md.md_domain == (fault != PASSIVE));
    assert(device.pinned == md.md_domain && device.pm_domain == md.md_domain);
    assert(device.runtime_pm == md.md_domain);
    if (fault == PASSIVE || fault == BOUND || fault == STOPPED) {
        if (fault == STOPPED)
            md.state = MTK_CCCI_FSM_STOPPED;
        assert(!sleep_once() && cycles == 1 && !md.sleep.suspends);
        assert(!strcmp(trace, "adehijkl") && !arms && !gets_pm && !puts_pm);
        return;
    }

    /* Userspace start is synchronous. Model the FSM mutex on that path. */
    assert(mutex_trylock(&md.fsm_lock));
    int ret = mtk_ccci_fsm_start(&md);
    mutex_unlock(&md.fsm_lock);
    if (STRICT && fault == CLOCK_GET) {
        assert(ret == -EIO && md.state == MTK_CCCI_FSM_FAILED);
        assert(!gets_pm && !puts_pm && !md.md_domain_held && !md.hif_on);
        assert(!md.ccif_clk_req && releases == 1 && !strcmp(trace, "CXL"));
        assert(sleep_once() == -EBUSY && !arms && !md.fsm_lock);
        return;
    }
    if (STRICT && (fault == SECOND_ROM || fault == BOOT_REPLY ||
        fault == HOLD || fault == CLOCK_PUT || fault == HS1_LOST ||
        fault == HEADER || fault == PATTERN || fault == NO_RUNTIME ||
        fault == HS2_LOST || fault == HS2_FAULT ||
        (fault >= BUSY_LIMIT && fault <= FINAL_CHECK))) {
        bool released = fault == FINAL_CHECK ||
            (fault >= RELEASE_EXCEPTION && fault <= RELEASE_ACK);
        unsigned int puts = fault != LK_IRQ;
        bool took_ref = puts && fault != OFF_BUSY && fault != FLIGHT_ON &&
            fault != OFF_CHECK && fault != GATED_CHECK;
        int error = fault == HEADER ? -EPROTO : fault == PATTERN ? -EINVAL :
            fault == NO_RUNTIME ? -EOPNOTSUPP : fault == SECOND_ROM ||
            fault == HS1_LOST || fault == HS2_LOST || fault == BUSY_LIMIT ?
            -ETIMEDOUT : -EIO;
        assert(ret == error && md.state == MTK_CCCI_FSM_FAILED);
        assert(md.tinux_uncertain_boot && !md.hif_on && !md.irqs_on);
        assert(!md.wdt_on && !strchr(trace, 'R') && !strchr(trace, 'X'));
        assert(md.md_domain_held == took_ref && puts_pm == puts);
        assert(gets_pm == puts + took_ref && md.ccif_clk_req == !released);
        assert(releases == (released || fault == CLOCK_PUT));
        if (fault == OFF_CHECK || fault == GATED_CHECK)
            assert(!strchr(trace, 'J') && !strchr(trace, 'S'));
        if (fault == OFF_BUSY || fault == LK_IRQ)
            assert(!strchr(trace, 'J') && !strchr(trace, 'F'));
        if (fault == SECOND_ROM || (fault >= OFF_BUSY && fault <= VECTOR_CHECK))
            assert(!strchr(trace, 'U'));
        if (fault == BOOT_REPLY)
            assert(!strchr(trace, '1'));
        if (fault == BUSY_LIMIT)
            assert(jiffies >= 90000 && jiffies < 90200 && md.stats.fs_rpc);
        size_t end = strlen(trace);
        assert(mutex_trylock(&md.fsm_lock));
        assert(mtk_ccci_fsm_start(&md) == -EPERM);
        assert(mtk_ccci_fsm_stop(&md) == -EPERM);
        mutex_unlock(&md.fsm_lock);
        assert(sleep_once() == -EBUSY && !arms && !md.fsm_lock);
        assert(strlen(trace) == end && puts_pm == puts);
        return;
    }
    if (fault == FIRST_ROM || fault == HS1_LOST || fault == HEADER ||
        fault == PATTERN || fault == NO_RUNTIME || fault == HS2_LOST ||
        fault == HS2_FAULT) {
        int error = fault == HEADER ? -EPROTO : fault == PATTERN ? -EINVAL :
            fault == NO_RUNTIME ? -EOPNOTSUPP : fault == HS2_FAULT ? -EIO :
            -ETIMEDOUT;
        assert(ret == error && !md.hif_on && !md.md_domain_held);
        assert(md.state == (fault == NO_RUNTIME ?
               MTK_CCCI_FSM_STOPPED : MTK_CCCI_FSM_FAILED));
        assert(!md.ccif_clk_req && releases == 1 && gets_pm == puts_pm);
        assert(gets_pm == (fault == FIRST_ROM ? 0 : 2));
        assert(!strchr(trace, 'R') && strstr(trace, "XL"));
        if (fault == HS2_LOST)
            assert(jiffies > MTK_CCCI_HS2_TIMEOUT_MS);
        return;
    }
    assert(!ret && md.state == MTK_CCCI_FSM_READY && md.lk_modem_gone);
    assert(md.md_domain_held && gets_pm == 2 && puts_pm == 1 && md.hif_on);
    assert(md.ccif_clk_req == ccif_clk_hold && releases == !ccif_clk_hold);
    if (STRICT) {
        assert(mtk_ccci_fsm_stop(&md) == -EPERM);
        assert(md.state == MTK_CCCI_FSM_READY && md.hif_on && puts_pm == 1);
    }
    if (fault == SECOND_ROM)
        assert(!STRICT && jiffies >= MTK_CCCI_BROM_TIMEOUT_MS);
    if (fault == FS_BUSY)
        assert(md.stats.fs_rpc && jiffies > 60000);
    if (fault == CLEAN)
        assert(!strcmp(trace, STRICT ? "CIHABGPFtJDSTfGBUW12LR" :
                                      "CIHABGPFtJDSTfGBUW12RL"));
    if (fault == BUSY_LIMIT)
        assert(!STRICT && jiffies >= 100000);

    if (fault == LOST_DOMAIN)
        md.md_domain = false;
    if (fault == LOST_REF)
        md.md_domain_held = false;
    if (fault == DUPLICATE)
        md.irq_ccif[1] = md.irq_ccif[0];
    size_t before = strlen(trace);
    md.fsm_lock = fault == LOCKED;
    ret = sleep_once();
    if (STRICT && fault >= ARM_CLOSE && fault <= NOIRQ_PATH) {
        assert(ret == -EBUSY && !cycles && !md.sleep.suspends);
        assert(arms == 3 && disarms == 3 && !armed && !md.sleep.wake_irqs);
        assert(gets_pm == 2 && puts_pm == 1 && !md.fsm_lock);
        assert(!strcmp(trace + before, fault == ARM_CLOSE ? "l" : "akl"));
        return;
    }
    bool blocked = fault == LOCKED || fault == NO_WAKE ||
        (STRICT && ((fault >= OUT_OF_BAND && fault <= LATE_NO_WAKE) ||
         fault == ROLLBACK));
    assert(ret == (blocked ? -EBUSY : 0));
    assert(cycles == !blocked && md.sleep.suspends == cycles);
    assert(md.fsm_lock == (fault == LOCKED));
    assert(gets_pm == 2 && puts_pm == 1);
    assert(md.md_domain_held == (fault != LOST_REF));
    assert(md.state == MTK_CCCI_FSM_READY && releases == !ccif_clk_hold);
    if (blocked) {
        assert(!strchr(trace + before, 'a'));
        if (fault < WAKE_A || (fault >= DUPLICATE && fault <= LATE_NO_WAKE))
            assert(!arms);
    } else {
        assert(!strcmp(trace + before, "abcdeghijkl"));
    }
    if (fault >= WAKE_A && fault <= WAKE_WDT)
        assert(arms == 3 && disarms == 2);
    if (fault == WAKE_NONE)
        assert(arms == 3 && !disarms);
    if (fault == ARM_RACE || fault == WATCHDOG)
        assert(arms == 3 && disarms == 3);
    if (fault == DISARM || fault == ROLLBACK) {
        assert(armed == BIT(1));
        assert(md.sleep.wake_irqs == (STRICT ? armed : 0));
        if (STRICT) {
            assert(sleep_once() == -EBUSY);
            assert(arms == 3 && !md.fsm_lock);
        }
    } else {
        assert(!armed && !md.sleep.wake_irqs);
    }
    if (fault == CLEAN) {
#if STRICT
        assert(checks == 5);
#endif
        assert(!sleep_once() && cycles == 2 && md.sleep.suspends == 2);
        assert(arms == 6 && disarms == 6 && !armed && releases == 1);
        assert(gets_pm == 2 && puts_pm == 1 && md.md_domain_held);
    }
}

#ifdef TINUX_PAIRED
int standby_suite(void)
#else
int main(void)
#endif
{
    for (int i = 0; i < LAST; i++)
        replay((enum failure)i);
    printf("%s matched %d synthetic CCCI standby cases.\n",
           STRICT ? "Candidate" : "Upstream", LAST);
    return 0;
}
