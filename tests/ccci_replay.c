/* Offline fixture for ccci_replay.py. No kernel headers or device files. */
#include <assert.h>
#include <errno.h>
#include <setjmp.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef uint32_t u32;
#define BIT(n) (1U << (n))
#define SZ_1K 1024U
#define __iomem
#define dev_info(...) ((void)0)
#define dev_err(...) ((void)0)
#define dev_warn(...) ((void)0)
#define READ_ONCE(x) (x)
#define WRITE_ONCE(x, y) ((x) = (y))
#define writel(v, p) (*(u32 *)(p) = (v))
#define iounmap(p) ((void)0)
#define msleep(t) assert((t) == 20)
#define mdelay(t) assert((t) == 4)

#if GUARDED
#include "ufs_fixture.h"
/* TINUX_HOST_BODY */
#endif

/* PINNED_TYPES */

struct arm_smccc_res { int a0; };
struct mtk_ccci {
#if RECOVER
    bool tinux_observe, tinux_clock_unknown, md_domain, hif_on, irqs_on;
    int fsm_lock, topckgen, irq_ccif[2], ccif_pending, poll_work, rx_work;
    struct device *dev;
#endif
    bool clks_on, ccif_clk_req, lk_modem_gone, md_domain_held;
    bool hs1_valid, exception;
    int state, ex_channels, rt_len;
    u32 ccism_size, rt_data_size;
    unsigned char rt_answer[1];
    void *ccism, *ccism_exp, *rt_data;
    struct mtk_ccci_ring ring[16], ring_exp[16];
};

enum fault {
    NONE, CLOCK_REQUEST, BULK, NO_RING, SHORT_RING, NO_EXP, SHORT_EXP,
    NO_RUNTIME, IRQ, BROM_LATE, BROM_TIMEOUT, GET, PUT, STILL_ON,
    UNKNOWN_ACK, FLIGHT, GATE, GATE_READ, PARTIAL, RETURNED,
    NO_ACK, LATE_LOSS, RESUMING, BUSY, BAD_H8, INTERRUPTED, LATE_IO,
    RELEASE, BAD_PM, PM_PENDING, PM_HELD, PM_POSITIVE, RX_WORK, RX_LATE,
    EXP_RX, NEW_IRQ, CHANNEL, EXCEPTION, LATE_RELEASE, INVALID_OWNER,
    IRQ_SECOND, MISSING_IRQ, OWNER_BUSY, LATE_PM, UNFINISHED, MD_RESUMED,
    WAKE_DISABLED, OOB_WAKE, POWER_CONTROL
};

static struct mtk_ccci md;
static enum fault fault;
static u32 normal[738304 / 4], exception[123904 / 4], runtime[4096 / 4];
static u32 minimum, exp_min;
#if !RECOVER
static jmp_buf boundary;
#endif
static unsigned polls, resets, flags, references, samples;
/*
 * Trace legend in first-start order
 * K power ACK, C firmware clock request, c bulk clocks, N/E ring clear,
 * R reset, H host, I IRQ, B boot ROM poll, F flags, Q boot status,
 * G PM get, W watchdog stop, P PM put, A flight mode, T gate write,
 * V gate readback, L release firmware clock request.
 */
static char events[64];

static int record(char name)
{
    size_t n = strlen(events);
    assert(n < sizeof(events) - 1);
    events[n] = name;
    return 0;
}

static void *region(enum mtk_ccci_smem_id id, u32 *size)
{
    switch (id) {
    case MTK_CCCI_SMEM_CCISM_MCU:
        *size = fault == SHORT_RING ? minimum - 4 : sizeof(normal);
        return fault == NO_RING ? NULL : normal;
    case MTK_CCCI_SMEM_CCISM_MCU_EXP:
        *size = fault == SHORT_EXP ? exp_min - 4 : sizeof(exception);
        return fault == NO_EXP ? NULL : exception;
    case MTK_CCCI_SMEM_RUNTIME_DATA:
        *size = sizeof(runtime);
        return fault == NO_RUNTIME ? NULL : runtime;
    default:
        abort();
    }
}

static void clear_ring(void *area, int byte, u32 size)
{
    assert(!byte && md.clks_on);
    if (area == normal) {
        assert(size == sizeof(normal));
        record('N');
    } else {
        assert(area == exception && size == sizeof(exception));
        record('E');
    }
    memset(area, byte, size);
}

static void mtk_ccci_sip(struct mtk_ccci *m, int cmd, int op, int arg,
                         struct arm_smccc_res *res)
{
    assert(m == &md && !arg);
    res->a0 = 0;
    switch (cmd) {
    case CCCI_SIP_CCIF_CLK_REQUEST:
        record('C');
        res->a0 = fault == CLOCK_REQUEST;
        break;
    case CCCI_SIP_CCIF_CLK_RELEASE:
#if RECOVER
        assert(md.ccif_clk_req && !md.ccism && !md.ccism_exp && !md.rt_data);
        assert(!md.hif_on && !md.irqs_on && !md.poll_work && !md.rx_work);
        assert(disk.disabled && scsi.tag_set && hba.clk_scaling_lock);
        res->a0 = fault == RELEASE || fault == LATE_RELEASE;
        if (fault == LATE_IO || fault == LATE_RELEASE)
            hba.outstanding_reqs++;
#endif
        record('L');
        break;
    case CCCI_SIP_MD_POWER_CONFIG:
        if (op == CCCI_SIP_PWR_CHECK_DONE) {
            if (!polls++)
                record('B');
            res->a0 = fault == BROM_TIMEOUT || (fault == BROM_LATE && polls < 3);
        } else {
            assert(op == CCCI_SIP_PWR_CHECK_FLAG);
            flags++;
            record('F');
        }
        break;
    case CCCI_SIP_MD_FLIGHT_MODE_SET:
        assert(op == 1);
        record('A');
        res->a0 = fault == FLIGHT;
        break;
    default:
        abort();
    }
}

static int get_domain(void)
{
#if GUARDED
    assert(disk.disabled && disk.suspended && scsi.tag_set);
    assert(scsi.scan_mutex && hba.clk_scaling_lock);
#endif
    record('G');
    assert(!references);
    if (fault == GET)
        return -EIO;
#if RECOVER
    assert(!md.hif_on && !md.irqs_on && !md.poll_work && !md.rx_work);
    md.dev->suspended = 0;
    md.dev->power.usage_count++;
#endif
    references++;
    return 0;
}

#if RECOVER
static void write_index(struct mtk_ccci_ring *ring);
#endif

static int put_domain(void)
{
    record('P');
    assert(references == 1);
    references--;
#if RECOVER
    md.dev->suspended = fault != PM_PENDING && fault != PUT;
    md.dev->power.usage_count = fault == PM_HELD;
    if (fault == RX_LATE)
        write_index(&md.ring[0]);
    if (fault == LATE_PM)
        disk.power.usage_count = 1;
    if (fault == PM_POSITIVE)
        return 1;
#endif
#if GUARDED
    if (fault == INTERRUPTED)
        hba.outstanding_tasks++;
#endif
    return fault == PUT ? -EIO : 0;
}

static int ack(void)
{
    record('K');
    samples++;
#if GUARDED
    if (samples == 1)
        return fault == NO_ACK ? -ENODEV : 1;
    if (samples == 2)
        return fault != LATE_LOSS;
    if (samples == 4 && fault == RETURNED)
        return 1;
#endif
    return fault == UNKNOWN_ACK ? -ENODEV : fault == STILL_ON;
}

#if GUARDED
static int read_gates(unsigned int *out)
{
    record('V');
    *out = fault == PARTIAL ? BIT(8) : TOPCKGEN_MD1_CLK_MASK;
    return fault == GATE_READ ? -EIO : 0;
}
#define regmap_read(map, reg, out) read_gates(out)
#endif

#define mtk_ccci_smem_map(m, id, size) region(id, size)
#define memset_io clear_ring
#define clk_bulk_prepare_enable(n, clks) (record('c'), fault == BULK ? -EIO : 0)
#define mtk_ccci_ccif_reset(m) (resets++, record('R'))
#if RECOVER
#include "ccci_faults.h"
#else
#define mtk_ccci_hif_start(m) record('H')
#define mtk_ccci_ccif_irq_start(m) (record('I'), fault == IRQ ? -EIO : 0)
#define mtk_ccci_hif_stop(m) ((void)0)
#define mtk_ccci_ccif_irq_stop(m) ((void)0)
#endif
#define mtk_ccci_wdt_irq_stop(m) record('W')
#define pm_runtime_resume_and_get(dev) get_domain()
#define pm_runtime_put_sync(dev) put_domain()
#define mtk_ccci_md_pwr_ack(m) ack()
#define mtk_ccci_topckgen_md_clk(m, on) mock_gate(on)
#define mtk_ccci_query_boot_status(m) record('Q')
#define mtk_ccci_ee_reset(m) ((void)0)
#define mtk_ccci_dpmaif_stop(m) ((void)0)
#define mtk_ccci_dpmaif_pre_stop(m) ((void)0)
#define mtk_ccci_ee_report(m) abort()

/* Stop the real FSM here, before any CCB setup or restart. */
#if RECOVER
#define mtk_ccci_ccb_init(m) (abort(), 0)
#else
#define mtk_ccci_ccb_init(m) (longjmp(boundary, 1), 0)
#endif
#define mtk_ccci_dpmaif_start(m) (abort(), 0)
#define mtk_ccci_power_on(m) (abort(), 0)
#define mtk_ccci_wait_hs1(m) (abort(), 0)
#define mtk_ccci_rt_enabled() false
#define mtk_ccci_boot_to_ready(m) (abort(), 0)
#define ccif_clk_hold false

static int mock_gate(bool on)
{
    assert(!on);
    record('T');
    return fault == GATE ? -EIO : 0;
}

void mtk_ccci_ccif_stop(struct mtk_ccci *m);

/* PINNED_CODE */

#if RECOVER
static void write_index(struct mtk_ccci_ring *ring)
{
    writel(1, ring->ctl + RB_RX_WRITE);
}
#endif

#if !RECOVER
/* The handoff stops inside the action. Always unwind the UFS window. */
static int handoff(void *data)
{
    if (setjmp(boundary) == 0)
        return mtk_ccci_fsm_start(data);
    assert(md.lk_modem_gone && md.ccif_clk_req);
    assert(md.ccism_size == minimum && md.rt_data_size == sizeof(runtime));
#if GUARDED
    if (fault == LATE_IO)
        hba.outstanding_reqs++;
#endif
    return 0;
}
#endif

static void replay(enum fault inject, int expected, const char *trace)
{
    fault = inject;
    md = (struct mtk_ccci){ .state = MTK_CCCI_FSM_LK_OWNED };
    memset(events, 0, sizeof(events));
    memset(normal, 0xff, sizeof(normal));
    memset(exception, 0xff, sizeof(exception));
    memset(runtime, 0xff, sizeof(runtime));
    polls = resets = flags = references = samples = 0;

#if GUARDED
    disk = (struct device){ .suspended = 1 };
    scsi = (struct Scsi_Host){0};
    hba = (struct ufs_hba){
        .dev = &disk, .host = &scsi, .ufshcd_state = UFSHCD_STATE_OPERATIONAL,
        .outstanding_reqs = inject == BUSY,
    };
    variant = (struct ufs_mtk_host){ .tinux_h8_ack = inject != BAD_H8 };
    h8 = 1;
    resume_pending = inject == RESUMING;
#if RECOVER
    int ret = recover_once(inject);
#else
    int ret = tinux_guard(&hba, handoff, &md);
#endif
    assert(!disk.disabled && !scsi.scan_mutex && !scsi.tag_set);
    assert(!hba.clk_scaling_lock);
#else
    int ret = handoff(&md);
#endif
    if (ret != expected)
        fprintf(stderr, "case %d status %d, expected %d\n", inject, ret, expected);
    assert(ret == expected);
#if RECOVER
    assert(!md.ccism && !md.ccism_exp && !md.rt_data);
    assert(!md.hif_on && !md.irqs_on && !md.poll_work && !md.rx_work);
    assert(md.ccif_clk_req == (inject == RELEASE || inject == LATE_RELEASE));
    assert(md.tinux_clock_unknown == (inject == CLOCK_REQUEST ||
                                     md.ccif_clk_req));
    assert(md.state == (!ret ? MTK_CCCI_FSM_STOPPED :
           strchr(trace, 'C') ? MTK_CCCI_FSM_FAILED : MTK_CCCI_FSM_LK_OWNED));
    assert(md.lk_modem_gone == (strstr(trace, "KATVK") && inject != RETURNED));
    assert(resets <= 1 && !md.fsm_lock);
#else
    if (ret && md.lk_modem_gone) {
        /* Late storage failure cannot undo an earlier transition. */
        assert(inject == INTERRUPTED || inject == LATE_IO);
        assert(md.ccif_clk_req && md.state == MTK_CCCI_FSM_STARTING);
    } else if (ret) {
        assert(!md.ccif_clk_req && !md.ccism && !md.ccism_exp && !md.rt_data);
        assert(md.state == (inject == NO_ACK || !events[0] ?
                            MTK_CCCI_FSM_LK_OWNED : MTK_CCCI_FSM_FAILED));
    }
#endif
    if (strcmp(events, trace))
        fprintf(stderr, "case %d got %s, expected %s\n", inject, events, trace);
    assert(!references && !md.md_domain_held && !strcmp(events, trace));
    assert(md.clks_on == (strchr(trace, 'c') && inject != BULK));
    assert(!memchr(runtime, 0, sizeof(runtime)));
    assert(normal[sizeof(normal) / 4 - 1] == (strchr(trace, 'N') ? 0 : UINT32_MAX));
    assert(exception[sizeof(exception) / 4 - 1] == (strchr(trace, 'E') ? 0 : UINT32_MAX));
    assert(flags == !!polls);
}

int main(int argc, char **argv)
{
    assert(argc == 4);
    minimum = (u32)strtoul(argv[1], NULL, 10);
    exp_min = (u32)strtoul(argv[2], NULL, 10);
    assert(strtoul(argv[3], NULL, 10) == sizeof(runtime));

#if RECOVER
    recovery_cases();
#else
#if GUARDED
#define START "K"
#define TAKEOVER "K"
#define CHECK "VK"
#else
#define START ""
#define TAKEOVER ""
#define CHECK ""
#endif
#define FIRST START "CcNERHIBFQ" TAKEOVER
#define PUT_DONE FIRST "GWP"
    static const char success[] = PUT_DONE "KAT" CHECK;
    replay(NONE, 0, success);
    assert(polls == 1 && resets == 1);
    replay(BULK, -EIO, START "CcQL");
    replay(NO_RING, -ENOMEM, START "CcQL");
    replay(SHORT_RING, -ENOSPC, START "CcRQL");
    replay(NO_EXP, -ENOMEM, START "CcNRQL");
    replay(SHORT_EXP, -ENOSPC, START "CcNRQL");
    replay(NO_RUNTIME, -ENOMEM, START "CcNERQL");
    replay(IRQ, 0, success);
    replay(BROM_LATE, 0, success);
    assert(polls == 3);
    replay(BROM_TIMEOUT, -ETIMEDOUT, START "CcNERHIBFQQRL");
    assert(polls == 100 && resets == 2);
    replay(GET, -EIO, FIRST "GQRL");
#if GUARDED
    replay(PUT, -EIO, PUT_DONE "QRL");
    replay(STILL_ON, -EIO, PUT_DONE "KQRL");
    replay(CLOCK_REQUEST, -EIO, START "CQL");
    replay(UNKNOWN_ACK, -EIO, PUT_DONE "KQRL");
    replay(FLIGHT, -EIO, PUT_DONE "KAQRL");
    replay(GATE, -EIO, PUT_DONE "KATQRL");
    replay(GATE_READ, -EIO, PUT_DONE "KATVQRL");
    replay(PARTIAL, -EIO, PUT_DONE "KATVQRL");
    replay(RETURNED, -EIO, PUT_DONE "KATVKQRL");
    replay(NO_ACK, -EIO, "K");
    replay(LATE_LOSS, -EIO, FIRST "QRL");
    replay(RESUMING, -EBUSY, "");
    replay(BUSY, -EBUSY, "");
    replay(BAD_H8, -EBUSY, "");
    replay(INTERRUPTED, -EIO, success);
    replay(LATE_IO, -EIO, success);
    puts("Candidate passed 27 offline first-start and UFS traces.");
#else
    replay(PUT, -EIO, PUT_DONE "ATQRL");
    replay(STILL_ON, -EIO, PUT_DONE "KATQRL");
    /* Characterize upstream fall-through. Never qualify these as safe. */
    replay(CLOCK_REQUEST, 0, success);
    replay(UNKNOWN_ACK, 0, success);
    replay(FLIGHT, 0, success);
    replay(GATE, 0, success);
    puts("Upstream matched 17 offline first-start traces.");
#endif
#endif
    return 0;
}
