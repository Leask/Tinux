// SPDX-License-Identifier: GPL-2.0-only
/* Diskless first start. Linux PM and UFS queues, synthetic firmware and I/O. */
#include <kunit/test.h>
#include <linux/arm-smccc.h>
#include <linux/bitfield.h>
#include <linux/delay.h>
#include <linux/io.h>
#include <linux/sizes.h>
#include <linux/pm_runtime.h>
#include "ufs_join.h"

#if !IS_ENABLED(CONFIG_KUNIT) || IS_ENABLED(CONFIG_ARCH_MEDIATEK) || \
    IS_ENABLED(CONFIG_MTK_CCCI) || IS_ENABLED(CONFIG_SCSI_UFSHCD)
#error "Use only in the diskless test kernel"
#endif

/* TINUX_TYPES */

struct mtk_ccci_header { __le32 data[2], status, reserved; };
struct mtk_ccci_ccif_snap { unsigned int unused; };
struct mtk_ccci {
    struct device *dev;
    struct kunit *test;
    struct ufs_join join;
    enum handoff_case mode;
    unsigned int checkpoints, releases, ports, handshakes, vectors;
    bool changed, clks_on, irqs_on, dpmaif;
    unsigned int resets, checks, ccbs;
    u8 *normal, *exp, *runtime;
    void __iomem *ccism, *ccism_exp, *rt_data, *ccif_ap;
    u32 tinux_ccism_bytes, tinux_ccism_exp_bytes, rt_data_size, ccism_size;
    u32 regs[8];
    int irq_ccif[2];
    struct mtk_ccci_ring ring[MTK_CCCI_RINGQ_NUM];
    struct mtk_ccci_ring ring_exp[MTK_CCCI_RINGQ_NUM];
    enum mtk_ccci_fsm_state state;
    atomic_t ccif_pending;
    wait_queue_head_t hs_wq;
    unsigned int ex_channels, rt_len, gate;
    bool lk_modem_gone, md_domain_held, ccif_clk_req, exception, wdt_fired;
    bool tinux_uncertain_boot, hif_on, hs1_pending, hs2_seen, hs1_valid;
    struct { unsigned long fs_rpc; } stats;
    struct { __le32 head_pattern, tail_pattern; } hs1_query;
    u8 rt_answer[1];
};

static bool ccif_clk_hold;

static void mtk_ccci_sip(struct mtk_ccci *md, int command, int op, int arg,
                         struct arm_smccc_res *res)
{
    *res = (struct arm_smccc_res){};
    if (command == CCCI_SIP_CCIF_CLK_RELEASE) {
        md->releases++;
        KUNIT_EXPECT_EQ(md->test, md->checkpoints, 4);
        KUNIT_EXPECT_EQ(md->test, md->state, MTK_CCCI_FSM_WAIT_HS2);
        res->a0 = md->mode == BOOT_CLOCK_REPLY;
    } else {
        KUNIT_EXPECT_TRUE(md->test, md->join.held && !md->hif_on);
        if (command == CCCI_SIP_MD_POWER_CONFIG &&
            op == CCCI_SIP_PWR_KERNEL_BOOT_UP)
            md->vectors++;
    }
}

static void observe_boot(struct ufs_join *join, enum release_step step)
{
    struct mtk_ccci *md = container_of(join, struct mtk_ccci, join);

    KUNIT_EXPECT_EQ(md->test, ++md->checkpoints, step);
    KUNIT_EXPECT_TRUE(md->test, md->md_domain_held && md->ccif_clk_req);
    KUNIT_EXPECT_FALSE(md->test, md->hif_on);
    KUNIT_EXPECT_EQ(md->test, md->state, MTK_CCCI_FSM_WAIT_HS1);
    if (!tinux_boot_verified(md->dev, true, step == QUEUES_RESUMED))
        md->changed = true;
}

/* Permit I/O only after the new ON proof. Do not open the transport
 * during queue restart. A late fault cannot undo that restart.
 */
static int finish_switch(struct mtk_ccci *md)
{
    if (!tinux_boot_verified(md->dev, true, false) || md->gate)
        return -EIO;
    if (tinux_test_resume(md->test, &md->join) || md->changed ||
        !tinux_boot_verified(md->dev, true, false))
        return -EIO;
    return 0;
}

static void mtk_ccci_hif_resume(struct mtk_ccci *md)
{
    KUNIT_EXPECT_EQ(md->test, md->checkpoints, 4);
    KUNIT_EXPECT_TRUE(md->test, md->hif_on && !md->join.held);
    md->handshakes++;
    md->hs1_pending = true;
}

/* No IRQs or packet transport. Signal HS1 and HS2 synchronously. */
#define mtk_ccci_ccif_read_hs(md, hdr, query) do {                       \
    *(hdr) = (struct mtk_ccci_header){                                  \
        .status = cpu_to_le32(MTK_CCCI_CH_CONTROL_RX),                  \
        .data[1] = cpu_to_le32(MTK_CCCI_CTL_MD_INIT_START_BOOT),        \
        .reserved = cpu_to_le32(MTK_CCCI_CTL_MD_INIT_CHK_ID),           \
    };                                                                    \
    (query)->head_pattern = cpu_to_le32(MTK_CCCI_MD_FEATURE_PATTERN);    \
    (query)->tail_pattern = (query)->head_pattern;                        \
} while (0)
#define mtk_ccci_md_pwr_ack(md) tinux_boot_ack((md)->dev)
#define tinux_md_verified(dev, on) tinux_boot_verified(dev, on, false)
#define mtk_ccci_topckgen_md_clk(md, on) \
    ((md)->gate = (on) ? 0 : TOPCKGEN_MD1_CLK_MASK, 0)
#define regmap_read(map, reg, result) (*(result) = ccci->gate, 0)
#define mtk_ccci_ee_reset(md) ((void)0)
#define mtk_ccci_ee_report(md) ((void)0)
#define mtk_ccci_hif_start(md) ((md)->hif_on = false)
#define mtk_ccci_dpmaif_pre_stop(md) ((void)0)
#define mtk_ccci_dpmaif_stop(md) ((void)0)
#define mtk_ccci_ccif_irq_stop(md) ((void)0)
#define mtk_ccci_hif_stop(md) ((md)->hif_on = false)
#define mtk_ccci_query_boot_status(md) ((void)0)
#define mtk_ccci_supplies_set(md) ((void)0)
#define mtk_ccci_wdt_irq_start(md) 0
#define mtk_ccci_wdt_irq_stop(md) ((void)0)
#define mtk_ccci_rt_enabled() true
#define mtk_ccci_rt_send(md) ((md)->hs2_seen = true, 0)
#define mtk_ccci_port_register(md) ((md)->ports++)
#define mtk_ccci_ccif_snapshot(md, s) (-EIO)
#undef dev_err
#undef dev_warn
#undef dev_info
#define dev_err(...) ((void)0)
#define dev_warn(...) ((void)0)
static void fixture_log(const void *dev, const char *fmt, ...) {}
#define dev_info fixture_log

#define NORMAL_BYTES 738304U
#define EXP_BYTES 123904U
#define WINDOW_FILL 0xa5
#define MTK_CCCI_SMEM_CCISM_MCU 19
#define MTK_CCCI_SMEM_CCISM_MCU_EXP 20
#define MTK_CCCI_SMEM_RUNTIME_DATA 14

/* Memory allocations are synthetic. Only the mapping and SRAM reset
 * endpoints are mocked. Both flows use the pinned ring layout.
 */
static void __iomem *mtk_ccci_smem_map(struct mtk_ccci *md, int id, u32 *len)
{
    switch (id) {
    case MTK_CCCI_SMEM_CCISM_MCU:
        *len = NORMAL_BYTES;
        return (void __iomem *)md->normal;
    case MTK_CCCI_SMEM_CCISM_MCU_EXP:
        *len = md->mode == BOOT_SHORT ? 123519 : EXP_BYTES;
        return (void __iomem *)md->exp;
    case MTK_CCCI_SMEM_RUNTIME_DATA:
        *len = SZ_4K;
        return md->mode == BOOT_MAP ? NULL : (void __iomem *)md->runtime;
    }
    return NULL;
}

static void mtk_ccci_ccif_reset(struct mtk_ccci *md)
{
    md->resets++;
    if (md->mode == BOOT_CONTROL)
        return;
    KUNIT_EXPECT_TRUE(md->test, md->join.held && md->md_domain_held);
    KUNIT_EXPECT_TRUE(md->test, tinux_md_verified(md->dev, true));
    KUNIT_EXPECT_EQ(md->test, md->vectors, 0U);
    KUNIT_EXPECT_EQ(md->test, md->checks, 4U);
}

static int mtk_ccci_ccif_irq_start(struct mtk_ccci *md)
{
    if (md->mode == BOOT_IRQ)
        return -EIO;
    if (md->mode == BOOT_RACE)
        atomic_set(&md->ccif_pending, 1);
    md->irqs_on = true;
    return 0;
}

/* Neither a power ACK nor an empty IRQ latch proves DMA completion.
 * Inject the independent condition only in this diskless test.
 */
static bool tinux_peer_supported(struct mtk_ccci *md)
{
    return md->mode != BOOT_UNSUPPORTED;
}

static bool tinux_peer_drained(struct mtk_ccci *md)
{
    KUNIT_EXPECT_TRUE(md->test, md->join.held && !md->vectors);
    md->checks++;
    return !(md->mode == BOOT_BUSY ||
             (md->mode == BOOT_LATE && md->checks >= 2) ||
             (md->mode == BOOT_AFTER_CCB && md->checks >= 4));
}

static int mtk_ccci_ccb_init(struct mtk_ccci *md)
{
    KUNIT_EXPECT_EQ(md->test, md->checks, 3U);
    md->ccbs++;
    return md->mode == BOOT_CCB ? -EIO : 0;
}

#define mtk_ccci_ccif_pending(md) ((md)->mode == BOOT_PRE_RESET)
#define clk_bulk_prepare_enable(n, clks) 0
#undef iounmap
#define iounmap(p) ((void)0)
#undef writel
#define writel(val, addr) WRITE_ONCE(*(u32 *)(addr), (u32)(val))
#undef readl
#define readl(addr) READ_ONCE(*(u32 *)(addr))
#undef memset_io
#define memset_io(addr, val, len) memset((void *)(addr), val, len)

/* TINUX_QUEUES */

static void check_window(struct kunit *test, u8 *p, size_t bytes, bool cleared)
{
    /* The boundary bytes on both sides must survive the full clear. */
    KUNIT_EXPECT_EQ(test, p[-1], WINDOW_FILL);
    KUNIT_EXPECT_EQ(test, p[bytes], WINDOW_FILL);
    if (cleared) {
        KUNIT_EXPECT_EQ(test, *(u32 *)p, (u32)RB_CTL_MAGIC);
        KUNIT_EXPECT_EQ(test, p[bytes - 1], 0);
    } else {
        KUNIT_EXPECT_PTR_EQ(test, memchr_inv(p, WINDOW_FILL, bytes), NULL);
    }
}

static void check_windows(struct mtk_ccci *md, bool normal, bool exp)
{
    check_window(md->test, md->normal, NORMAL_BYTES, normal);
    check_window(md->test, md->exp, EXP_BYTES, exp);
    check_window(md->test, md->runtime, SZ_4K, false);
    if (normal)
        KUNIT_EXPECT_EQ(md->test, md->ccism_size, 737920U);
}

static u8 *test_window(struct kunit *test, size_t bytes)
{
    u8 *p = kunit_kmalloc(test, bytes + 8, GFP_KERNEL);

    return p ? memset(p, WINDOW_FILL, bytes + 8) + 4 : NULL;
}

/* TINUX_START */

void tinux_test_handoff(struct kunit *test, struct device *dev,
                        enum handoff_case mode)
{
    struct mtk_ccci md = {
        .dev = dev, .test = test, .mode = mode,
        .state = MTK_CCCI_FSM_LK_OWNED,
        .irq_ccif = { 1, 2 }, .dpmaif = mode == BOOT_DATA,
        .join = { .observe = observe_boot, .fail_put = mode == BOOT_PUT },
    };
    bool pass = mode == BOOT_NORMAL;
    bool released = mode >= BOOT_QUEUE;
    bool handshake = pass || mode == BOOT_CLOCK_REPLY;
    int ret;

    md.normal = test_window(test, NORMAL_BYTES);
    md.exp = test_window(test, EXP_BYTES);
    md.runtime = test_window(test, SZ_4K);
    KUNIT_ASSERT_NOT_NULL(test, md.normal);
    KUNIT_ASSERT_NOT_NULL(test, md.exp);
    KUNIT_ASSERT_NOT_NULL(test, md.runtime);
    md.ccif_ap = (void __iomem *)md.regs;
    init_waitqueue_head(&md.hs_wq);
    if (mode < BOOT_EMI) {
        if (mode == BOOT_CONTROL) {
            KUNIT_EXPECT_EQ(test, control_start(&md), 0);
            KUNIT_EXPECT_EQ(test, md.resets, 1U);
            check_windows(&md, true, true);
            return;
        }
        if (mode == BOOT_MAP || mode == BOOT_SHORT) {
            ret = mtk_ccci_ccif_start(&md);
            KUNIT_EXPECT_EQ(test, ret, mode == BOOT_MAP ? -ENOMEM : -ENOSPC);
            mtk_ccci_ccif_stop(&md);
            KUNIT_EXPECT_PTR_EQ(test, md.ccism, NULL);
            KUNIT_EXPECT_PTR_EQ(test, md.ccism_exp, NULL);
            KUNIT_EXPECT_PTR_EQ(test, md.rt_data, NULL);
        } else {
            ret = mtk_ccci_fsm_start(&md);
            KUNIT_EXPECT_EQ(test, ret, mode == BOOT_DATA ? -EPERM : -EOPNOTSUPP);
            KUNIT_EXPECT_FALSE(test, md.clks_on || md.ccif_clk_req);
        }
        KUNIT_EXPECT_EQ(test, md.resets, 0U);
        check_windows(&md, false, false);
        return;
    }
    KUNIT_ASSERT_EQ(test, tinux_test_pause(test, &md.join), 0);
    ret = mtk_ccci_fsm_start(&md);
    KUNIT_EXPECT_EQ(test, ret == 0, pass);
    KUNIT_EXPECT_EQ(test, md.state, pass ? MTK_CCCI_FSM_READY :
                                          MTK_CCCI_FSM_FAILED);
    KUNIT_EXPECT_EQ(test, md.join.held, !released);
    KUNIT_EXPECT_EQ(test, md.checkpoints, released ? 4 : 0);
    KUNIT_EXPECT_EQ(test, md.changed, mode == BOOT_QUEUE);
    KUNIT_EXPECT_EQ(test, md.vectors, (unsigned int)released);
    KUNIT_EXPECT_EQ(test, md.handshakes, (unsigned int)handshake);
    KUNIT_EXPECT_EQ(test, md.releases, (unsigned int)handshake);
    KUNIT_EXPECT_EQ(test, md.ports, 0U);
    KUNIT_EXPECT_EQ(test, md.ccbs, (unsigned int)(mode >= BOOT_CCB));
    KUNIT_EXPECT_EQ(test, md.resets, (unsigned int)(mode >= BOOT_IRQ));
    check_windows(&md, mode >= BOOT_LATE, mode >= BOOT_CCB);
    KUNIT_EXPECT_EQ(test, md.hif_on, pass);
    KUNIT_EXPECT_EQ(test, md.tinux_uncertain_boot, !pass);
    KUNIT_EXPECT_EQ(test, md.ccif_clk_req, !pass);
    KUNIT_EXPECT_EQ(test, md.md_domain_held, mode >= BOOT_PRE_RESET);
    KUNIT_EXPECT_EQ(test, mtk_ccci_fsm_start(&md), -EPERM);
    KUNIT_EXPECT_EQ(test, atomic_read(&dev->power.usage_count),
                    (int)md.md_domain_held);
    /* Only the synthetic device can be discarded without a second switch. */
    if (md.md_domain_held)
        pm_runtime_put_noidle(dev);
    tinux_test_dispose(test, &md.join, !released);
}
