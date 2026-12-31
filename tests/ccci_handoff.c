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
struct mtk_ccci_smem_region {
    __le64 ap_phys;
    __le32 md_offset, size;
};

struct mtk_ccci {
    struct device *dev;
    struct kunit *test;
    struct ufs_join join;
    enum handoff_case mode;
    unsigned int checkpoints, releases, ports, handshakes, vectors;
    bool changed, clks_on, irqs_on, dpmaif;
    unsigned int resets, checks, ctrl_maps, ctrl_unmaps;
    bool ccb_ctrl_init, exclusive, violation, sealed;
    unsigned int attempts, accepted, outstanding;
    u8 *normal, *exp, *runtime, *ctrl;
    void __iomem *tinux_ccb;
    struct mtk_ccci_smem_region ctrl_region, data_region;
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
#define MTK_CCCI_SMEM_CCB_DHL 1
#define MTK_CCCI_SMEM_CCB_MD_MONITOR 2
#define MTK_CCCI_SMEM_CCB_META 3
#define MTK_CCCI_SMEM_CCB_CTRL 4
#define MTK_CCCI_SMEM_RAW_DHL 5
#define MTK_CCCI_SMEM_RAW_MDM 6
#define CCB_HEADERS 1280U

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

static bool tinux_peer_guard(struct mtk_ccci *md, enum tinux_peer_step step)
{
    KUNIT_EXPECT_TRUE(md->test, md->join.held && !md->vectors);
    md->checks++;
    if (step == TINUX_CLAIM) {
        KUNIT_EXPECT_EQ(md->test, md->checks, 1U);
        if (md->mode == BOOT_BUSY)
            return false;
        /* Closing admission cannot recall an accepted DMA transaction. */
        if (md->outstanding)
            return false;
        /* Negative control gives the old instantaneous answer. */
        md->exclusive = md->mode != BOOT_SAMPLE_ONLY;
        return true;
    }
    if (md->mode == BOOT_SAMPLE_ONLY)
        return true;
    if (!md->exclusive || md->violation)
        return false;
    if (step == TINUX_SEAL) {
        KUNIT_EXPECT_EQ(md->test, md->checks, 4U);
        if (md->mode == BOOT_AFTER_CCB)
            return false;
        md->sealed = true;
        return true;
    }
    if (md->mode == BOOT_CCB && md->checks == 3)
        md->ccb_ctrl_init = true; /* stale state just before the write */
    return md->mode != BOOT_LATE;
}

/* A synthetic bus master, not a Linux thread. Complete a store before
 * the next poll. In the revoked case even the bytes look unchanged.
 */
#define PEER_MARK 0xddbbccaaU
static void peer_attempt(struct mtk_ccci *md, void __iomem *word)
{
    u32 *p = (u32 *)word;
    u32 old;

    if (md->mode != BOOT_EXCLUSIVE && md->mode != BOOT_SAMPLE_ONLY &&
        md->mode != BOOT_REVOKED)
        return;
    md->attempts++;
    KUNIT_EXPECT_EQ(md->test, md->checks, md->attempts);
    KUNIT_EXPECT_TRUE(md->test, md->join.held && !md->vectors && !md->sealed);
    if (md->mode == BOOT_REVOKED && md->attempts == 3)
        md->exclusive = false;
    if (md->exclusive)
        return;
    old = READ_ONCE(*p);
    WRITE_ONCE(*p, PEER_MARK);
    KUNIT_EXPECT_EQ(md->test, READ_ONCE(*p), PEER_MARK);
    md->accepted++;
    if (md->mode == BOOT_REVOKED) {
        WRITE_ONCE(*p, old);
        md->exclusive = true;
        md->violation = true;
    }
}

static const struct mtk_ccci_smem_region *
mtk_ccci_lk_smem(struct mtk_ccci *md, int id)
{
    switch (id) {
    case MTK_CCCI_SMEM_CCB_CTRL:
        return md->mode == BOOT_CCB_MISSING ? NULL : &md->ctrl_region;
    case MTK_CCCI_SMEM_CCB_DHL:
        return md->mode == BOOT_DHL_MISSING ? NULL : &md->data_region;
    case MTK_CCCI_SMEM_RAW_MDM:
        return md->mode == BOOT_DHL_SPLIT ? &md->data_region : NULL;
    default:
        return NULL;
    }
}

static void __iomem *map_ctrl(struct mtk_ccci *md, u64 base, u32 len)
{
    KUNIT_EXPECT_EQ(md->test, base, 0x1000ULL);
    KUNIT_EXPECT_EQ(md->test, len, CCB_HEADERS);
    KUNIT_EXPECT_FALSE(md->test, md->lk_modem_gone);
    if (md->mode == BOOT_CCB_MAP)
        return NULL;
    md->ctrl_maps++;
    return (void __iomem *)md->ctrl;
}

static void unmap_window(struct mtk_ccci *md, void __iomem *p)
{
    if (p == (void __iomem *)md->ctrl)
        md->ctrl_unmaps++;
}

static bool ccb_init_every_start;
#undef ioremap_wc
#define ioremap_wc(addr, len) map_ctrl(ccci, addr, len)
#define mtk_ccci_ccif_pending(md) ((md)->mode == BOOT_PRE_RESET)
#define clk_bulk_prepare_enable(n, clks) 0
#undef iounmap
#define iounmap(p) unmap_window(ccci, p)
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

static void check_ctrl(struct mtk_ccci *md, bool written)
{
    struct kunit *test = md->test;
    unsigned int i;

    KUNIT_EXPECT_EQ(test, md->ctrl[-1], WINDOW_FILL);
    KUNIT_EXPECT_EQ(test, md->ctrl[SZ_4K], WINDOW_FILL);
    if (!written) {
        KUNIT_EXPECT_PTR_EQ(test, memchr_inv(md->ctrl, WINDOW_FILL, SZ_4K), NULL);
        return;
    }
    KUNIT_EXPECT_EQ(test, mtk_ccci_ccb_data_size(), 0x17c000U);
    KUNIT_EXPECT_TRUE(test, md->ccb_ctrl_init);
    KUNIT_EXPECT_PTR_EQ(test, md->tinux_ccb, NULL);
    KUNIT_EXPECT_EQ(test, md->ctrl_maps, 1U);
    KUNIT_EXPECT_EQ(test, md->ctrl_unmaps, 1U);
    for (i = 0; i < ARRAY_SIZE(mtk_ccci_ccb_configs); i++) {
        const struct mtk_ccci_ccb_config *cfg = &mtk_ccci_ccb_configs[i];
        u32 pair[16] = {
            [5] = cfg->dl_page_size, [6] = cfg->dl_buf_size, [7] = 0xeeff0011,
            [13] = cfg->ul_page_size, [14] = cfg->ul_buf_size, [15] = 0xeeff0011,
        };

        if (md->mode == BOOT_SAMPLE_ONLY && !i)
            pair[0] = PEER_MARK;
        KUNIT_EXPECT_MEMEQ(test, md->ctrl + i * sizeof(pair), pair, sizeof(pair));
    }
    KUNIT_EXPECT_PTR_EQ(test, memchr_inv(md->ctrl + CCB_HEADERS, WINDOW_FILL,
                                         SZ_4K - CCB_HEADERS), NULL);
}

static void check_windows(struct mtk_ccci *md, bool normal, bool exp)
{
    check_window(md->test, md->normal, NORMAL_BYTES, normal);
    check_window(md->test, md->exp, EXP_BYTES, exp);
    check_window(md->test, md->runtime, SZ_4K, false);
    check_ctrl(md, md->mode >= BOOT_AFTER_CCB);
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
        .data_region = {
            .ap_phys = cpu_to_le64(mode == BOOT_DHL_ALIGN ? SZ_4M + 4 : SZ_4M),
            .md_offset = cpu_to_le32(SZ_4M),
            .size = cpu_to_le32(mode == BOOT_DHL_SHORT ? SZ_2M : 22 * SZ_1M),
        },
        .outstanding = mode == BOOT_INFLIGHT,
        .ccb_ctrl_init = mode == BOOT_CCB_STALE,
        .ctrl_region = {
            .ap_phys = cpu_to_le64(0x1000),
            .md_offset = cpu_to_le32(mode == BOOT_CCB_ALIGN ? 1 : 0),
            .size = cpu_to_le32(mode == BOOT_CCB_SHORT ? CCB_HEADERS - 4 : SZ_4K),
        },
        .irq_ccif = { 1, 2 }, .dpmaif = mode == BOOT_DATA,
        .join = { .observe = observe_boot, .fail_put = mode == BOOT_PUT },
    };
    bool pass = mode == BOOT_NORMAL || mode == BOOT_EXCLUSIVE ||
                mode == BOOT_SAMPLE_ONLY;
    bool released = mode >= BOOT_QUEUE;
    bool handshake = pass || mode == BOOT_CLOCK_REPLY;
    int ret;

    md.normal = test_window(test, NORMAL_BYTES);
    md.exp = test_window(test, EXP_BYTES);
    md.runtime = test_window(test, SZ_4K);
    md.ctrl = test_window(test, SZ_4K);
    KUNIT_ASSERT_NOT_NULL(test, md.ctrl);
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
        if (mode >= BOOT_SHORT) {
            static const int errors[] = {
                [BOOT_SHORT] = -ENOSPC, [BOOT_MAP] = -ENOMEM,
                [BOOT_CCB_MISSING] = -ENODEV, [BOOT_CCB_SHORT] = -ENOSPC,
                [BOOT_CCB_ALIGN] = -EINVAL, [BOOT_CCB_MAP] = -ENOMEM,
                [BOOT_CCB_STALE] = -EBUSY, [BOOT_CCB_CLEANUP] = 0,
                [BOOT_DHL_MISSING] = -ENODEV, [BOOT_DHL_SHORT] = -ENOSPC,
                [BOOT_DHL_ALIGN] = -EINVAL, [BOOT_DHL_SPLIT] = -EINVAL,
            };

            ret = mtk_ccci_ccif_start(&md);
            KUNIT_EXPECT_EQ(test, ret, errors[mode]);
            mtk_ccci_ccif_stop(&md);
            mtk_ccci_ccif_stop(&md);
            KUNIT_EXPECT_EQ(test, md.ctrl_maps, (unsigned int)(mode == BOOT_CCB_CLEANUP));
            KUNIT_EXPECT_EQ(test, md.ctrl_unmaps, md.ctrl_maps);
            KUNIT_EXPECT_PTR_EQ(test, md.tinux_ccb, NULL);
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
    KUNIT_EXPECT_EQ(test, md.ctrl_maps, 1U);
    KUNIT_EXPECT_EQ(test, md.ctrl_unmaps, (unsigned int)(mode >= BOOT_AFTER_CCB));
    KUNIT_EXPECT_EQ(test, md.resets, (unsigned int)(mode >= BOOT_IRQ));
    check_windows(&md, mode >= BOOT_LATE, mode >= BOOT_CCB);
    if (mode == BOOT_INFLIGHT) {
        KUNIT_EXPECT_EQ(test, md.checks, 1U);
        KUNIT_EXPECT_FALSE(test, md.exclusive || md.sealed);
    }
    if (mode == BOOT_EXCLUSIVE || mode == BOOT_SAMPLE_ONLY ||
        mode == BOOT_REVOKED) {
        bool polling = mode == BOOT_SAMPLE_ONLY;
        unsigned int stores = polling ? 3U : (unsigned int)(mode == BOOT_REVOKED);
        u32 expected = polling ? PEER_MARK : 0;

        KUNIT_EXPECT_EQ(test, md.checks, 4U);
        KUNIT_EXPECT_EQ(test, md.attempts, 3U);
        KUNIT_EXPECT_EQ(test, md.accepted, stores);
        KUNIT_EXPECT_EQ(test, md.sealed, mode == BOOT_EXCLUSIVE);
        KUNIT_EXPECT_EQ(test, md.violation, mode == BOOT_REVOKED);
        KUNIT_EXPECT_EQ(test, *(u32 *)(md.normal + 8 + RB_RX_WRITE), expected);
        KUNIT_EXPECT_EQ(test, *(u32 *)(md.exp + 8 + RB_RX_WRITE), expected);
    }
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
