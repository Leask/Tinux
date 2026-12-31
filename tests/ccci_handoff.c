// SPDX-License-Identifier: GPL-2.0-only
/* Diskless first start. Linux PM and UFS queues, synthetic firmware and I/O. */
#include <kunit/test.h>
#include <linux/arm-smccc.h>
#include <linux/bitfield.h>
#include <linux/delay.h>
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
    bool changed;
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
#define mtk_ccci_ccif_start(md) 0
#define mtk_ccci_hif_start(md) ((md)->hif_on = false)
#define mtk_ccci_ccif_irq_start(md) 0
#define mtk_ccci_ccb_init(md) 0
#define mtk_ccci_dpmaif_start(md) 0
#define mtk_ccci_dpmaif_pre_stop(md) ((void)0)
#define mtk_ccci_dpmaif_stop(md) ((void)0)
#define mtk_ccci_ccif_irq_stop(md) ((void)0)
#define mtk_ccci_hif_stop(md) ((md)->hif_on = false)
#define mtk_ccci_ccif_stop(md) KUNIT_FAIL((md)->test, "unexpected reset")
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

/* TINUX_START */

void tinux_test_handoff(struct kunit *test, struct device *dev,
                        enum handoff_case mode)
{
    struct mtk_ccci md = {
        .dev = dev, .test = test, .mode = mode,
        .state = MTK_CCCI_FSM_LK_OWNED,
        .join = { .observe = observe_boot, .fail_put = mode == BOOT_PUT },
    };
    bool pass = mode == BOOT_NORMAL;
    bool released = mode >= BOOT_QUEUE;
    bool handshake = pass || mode == BOOT_CLOCK_REPLY;
    int ret;

    init_waitqueue_head(&md.hs_wq);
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
    KUNIT_EXPECT_EQ(test, md.ports, (unsigned int)pass);
    KUNIT_EXPECT_EQ(test, md.hif_on, pass);
    KUNIT_EXPECT_EQ(test, md.tinux_uncertain_boot, !pass);
    KUNIT_EXPECT_EQ(test, md.ccif_clk_req, !pass);
    KUNIT_EXPECT_EQ(test, md.md_domain_held, released);
    KUNIT_EXPECT_EQ(test, mtk_ccci_fsm_start(&md), -EPERM);
    KUNIT_EXPECT_EQ(test, atomic_read(&dev->power.usage_count),
                    (int)md.md_domain_held);
    /* Only the synthetic device can be discarded without a second switch. */
    if (md.md_domain_held)
        pm_runtime_put_noidle(dev);
    tinux_test_dispose(test, &md.join, !released);
}
