// SPDX-License-Identifier: GPL-2.0-only
/* Synthetic CCCI rings and interrupt delivery in a diskless guest only. */
#include <kunit/test.h>
#include <linux/bitfield.h>
#include <linux/completion.h>
#include <linux/interrupt.h>
#include <linux/io.h>
#include <linux/skbuff.h>
#include <linux/workqueue.h>

#if !IS_ENABLED(CONFIG_KUNIT) || !IS_ENABLED(CONFIG_NET) || \
    !IS_ENABLED(CONFIG_PROVE_LOCKING) || !IS_ENABLED(CONFIG_DEBUG_ATOMIC_SLEEP) || \
    IS_ENABLED(CONFIG_SCSI_UFSHCD) || IS_ENABLED(CONFIG_ARCH_MEDIATEK) || \
    IS_ENABLED(CONFIG_MTK_CCCI)
#error "Only build this fixture in the diskless lockdep kernel"
#endif

/* TINUX_DEFS */

#define Q MTK_CCCI_Q_RPC
struct mtk_ccci {
    struct mtk_ccci *dev;
    struct mtk_ccci_ring ring[MTK_CCCI_RINGQ_NUM];
    struct mtk_ccci_stats stats;
    spinlock_t tx_lock[MTK_CCCI_RINGQ_NUM], ccif_lock;
    u16 tx_seq[MTK_CCCI_CH_NUM];
    void __iomem *ccif_ap;
    atomic_t ccif_pending;
    struct { unsigned int wake_irqs; } sleep;
    int irq_ccif[2], irq_wdt;
    unsigned int masked;
    bool irqs_on, wdt_on;
    struct workqueue_struct *wq;
    struct work_struct rx_work, ex_work;
    struct delayed_work poll_work;
    struct mutex fsm_lock;
    wait_queue_head_t hs_wq;
    enum mtk_ccci_fsm_state state;
    bool tinux_removing;
    bool hif_on, exception, wdt_fired, tinux_uncertain_boot;
    u32 ex_channels, ex_running;

    u32 ctl[6], regs[8], payload[32];
    unsigned int notifications, stays, relaxes, unregisters, resets;
    unsigned int disabled, stopped, doorbell_index;
    bool close_before_lock, locked, late_irq, bad_order;
    struct completion entered, release;
    atomic_t deliveries;
    bool block_rx, timeout;
};

static void before_tx(struct mtk_ccci *md);
static void observe_tx(struct mtk_ccci *md, unsigned int q);
static void stop_ccif(struct mtk_ccci *md);
static void reset_cdev(struct mtk_ccci *md);

/* Replace only the hardware accessors and external subsystem endpoints. */
#undef readl
#undef writel
#undef memcpy_toio
#define readl(p) READ_ONCE(*(u32 *)(p))
#define writel(v, p) WRITE_ONCE(*(u32 *)(p), (u32)(v))
#define memcpy_toio(dst, src, n) memcpy(dst, src, n)
#undef dev_err
#define dev_err(...) do { } while (0)
#define enable_irq_wake(n) (0)
#define disable_irq_wake(n) ((n) == 2 ? -EIO : 0)
#define disable_irq(n) (ccci->masked |= BIT(n))
#define disable_irq_nosync(n) (ccci->disabled++)
#define pm_stay_awake(d) ((d)->stays++)
#define pm_relax(d) ((d)->relaxes++)
#define mtk_ccci_wdt_irq_stop(m) ((m)->stopped++)
#define mtk_ccci_ccif_irq_stop(m) stop_ccif(m)
#define mtk_ccci_cdev_reset(m) reset_cdev(m)
#define mtk_ccci_port_unregister(m) ((m)->unregisters++)

/* TINUX_CODE */

static void stop_ccif(struct mtk_ccci *md)
{
    md->bad_order |= md->stopped != 1 || md->hif_on;
    md->stopped++;
    if (md->late_irq) {
        md->regs[CCIF_RCHNUM / 4] = BIT(Q);
        mtk_ccci_ccif_isr(0, md);
    }
}

static void reset_cdev(struct mtk_ccci *md)
{
    md->bad_order |= md->hif_on || work_busy(&md->rx_work) ||
                     work_busy(&md->poll_work.work);
    md->resets++;
}

static void before_tx(struct mtk_ccci *md)
{
    if (md->close_before_lock)
        tinux_terminal(md);
}

static void observe_tx(struct mtk_ccci *md, unsigned int q)
{
    md->locked = lockdep_is_held(&md->tx_lock[q]) == LOCK_STATE_HELD;
    md->doorbell_index = md->ctl[RB_TX_WRITE / 4];
    md->notifications++;
}

static void receive(struct work_struct *work)
{
    struct mtk_ccci *md = container_of(work, struct mtk_ccci, rx_work);

    atomic_inc(&md->deliveries);
    if (!md->block_rx)
        return;
    complete(&md->entered);
    if (!wait_for_completion_timeout(&md->release, 3 * HZ))
        md->timeout = true;
    /* Model the RX worker trying to run again after the queue closed. */
    mtk_ccci_hif_kick(md);
}

static int setup(struct kunit *test)
{
    struct mtk_ccci *md = kunit_kzalloc(test, sizeof(*md), GFP_KERNEL);
    unsigned int i;

    if (!md)
        return -ENOMEM;
    md->dev = md;
    md->irqs_on = md->wdt_on = true;
    md->irq_ccif[0] = 1;
    md->irq_ccif[1] = 2;
    md->irq_wdt = 3;
    md->ccif_ap = (void __iomem *)md->regs;
    md->ring[Q].ctl = (void __iomem *)md->ctl;
    md->ring[Q].tx_buf = (void __iomem *)md->payload;
    md->ring[Q].tx_len = sizeof(md->payload);
    md->hif_on = true;
    md->state = MTK_CCCI_FSM_WAIT_HS2;
    spin_lock_init(&md->ccif_lock);
    for (i = 0; i < MTK_CCCI_RINGQ_NUM; i++)
        spin_lock_init(&md->tx_lock[i]);
    mutex_init(&md->fsm_lock);
    init_waitqueue_head(&md->hs_wq);
    init_completion(&md->entered);
    init_completion(&md->release);
    INIT_WORK(&md->rx_work, receive);
    INIT_WORK(&md->ex_work, mtk_ccci_fsm_ex_work);
    INIT_DELAYED_WORK(&md->poll_work, mtk_ccci_poll_work);
    md->wq = alloc_ordered_workqueue("transport", 0);
    if (!md->wq)
        return -ENOMEM;
    test->priv = md;
    return 0;
}

static void teardown(struct kunit *test)
{
    struct mtk_ccci *md = test->priv;

    complete_all(&md->release);
    flush_work(&md->ex_work);
    mtk_ccci_hif_cleanup(md);
    KUNIT_EXPECT_FALSE(test, md->bad_order || md->timeout);
    KUNIT_EXPECT_EQ(test, md->stays, md->relaxes);
}

static int send_one(struct mtk_ccci *md, bool control)
{
    struct mtk_ccci_header *h;
    struct sk_buff *skb = alloc_skb(sizeof(*h), GFP_KERNEL);
    int ret;

    if (!skb)
        return -ENOMEM;
    h = skb_put_zero(skb, sizeof(*h));
    h->status = cpu_to_le32(MTK_CCCI_CH_RPC_TX);
    ret = control ? control_send(md, Q, skb) : checked_send(md, Q, skb);
    if (ret)
        kfree_skb(skb);
    return ret;
}

static void stale_control(struct kunit *test)
{
    struct mtk_ccci *md = test->priv;

    md->close_before_lock = true;
    KUNIT_ASSERT_EQ(test, send_one(md, true), 0);
    KUNIT_EXPECT_EQ(test, md->resets, 1U);
    KUNIT_EXPECT_EQ(test, md->notifications, 1U);
    KUNIT_EXPECT_FALSE(test, md->locked);
    KUNIT_EXPECT_EQ(test, md->regs[CCIF_BUSY / 4], BIT(Q));
}

static void stale_checked(struct kunit *test)
{
    struct mtk_ccci *md = test->priv;

    md->close_before_lock = true;
    KUNIT_EXPECT_EQ(test, send_one(md, false), -ENODEV);
    KUNIT_EXPECT_EQ(test, md->resets, 1U);
    KUNIT_EXPECT_EQ(test, md->notifications, 0U);
    KUNIT_EXPECT_EQ(test, md->ctl[RB_TX_WRITE / 4], 0U);
    KUNIT_EXPECT_EQ(test, md->regs[CCIF_BUSY / 4], 0U);
}

static void busy_peer(struct kunit *test)
{
    struct mtk_ccci *md = test->priv;

    KUNIT_ASSERT_EQ(test, send_one(md, false), 0);
    KUNIT_EXPECT_TRUE(test, md->locked);
    KUNIT_EXPECT_EQ(test, md->doorbell_index, 32U);
    KUNIT_EXPECT_EQ(test, md->payload[0], (u32)PKT_HEAD_MAGIC);
    KUNIT_EXPECT_EQ(test, md->payload[7], (u32)PKT_TAIL_MAGIC);
    KUNIT_EXPECT_EQ(test, md->regs[CCIF_TCHNUM / 4], (u32)Q);
    md->regs[CCIF_TCHNUM / 4] = 99;
    KUNIT_EXPECT_EQ(test, send_one(md, false), 0);
    KUNIT_EXPECT_EQ(test, md->regs[CCIF_TCHNUM / 4], 99U);
    KUNIT_EXPECT_EQ(test, md->doorbell_index, 64U);
    KUNIT_EXPECT_EQ(test, md->tx_seq[MTK_CCCI_CH_RPC_TX], 2);
}

static void ring_reject(struct kunit *test)
{
    struct mtk_ccci *md = test->priv;

    md->ctl[RB_TX_READ / 4] = 16;
    KUNIT_EXPECT_EQ(test, send_one(md, false), -EAGAIN);
    md->ctl[RB_TX_WRITE / 4] = 5;
    KUNIT_EXPECT_EQ(test, send_one(md, false), -EIO);
    md->ring[Q].tx_len = 0;
    KUNIT_EXPECT_EQ(test, send_one(md, false), -EINVAL);
    KUNIT_EXPECT_EQ(test, md->notifications, 0U);
    KUNIT_EXPECT_EQ(test, md->tx_seq[MTK_CCCI_CH_RPC_TX], 0);
}

static void late_interrupt(struct kunit *test)
{
    struct mtk_ccci *md = test->priv;

    KUNIT_EXPECT_EQ(test, mtk_ccci_ccif_isr(0, md), IRQ_NONE);
    md->late_irq = true;
    tinux_terminal(md);
    KUNIT_EXPECT_EQ(test, atomic_read(&md->ccif_pending), (int)BIT(Q));
    KUNIT_EXPECT_EQ(test, md->regs[CCIF_ACK / 4], BIT(Q));
    mtk_ccci_hif_kick(md);
    mtk_ccci_hif_resume(md);
    flush_workqueue(md->wq);
    KUNIT_EXPECT_EQ(test, atomic_read(&md->deliveries), 0);
    KUNIT_EXPECT_FALSE(test, delayed_work_pending(&md->poll_work));
}

static void early_fault(struct kunit *test)
{
    struct mtk_ccci *md = test->priv;

    mtk_ccci_fsm_exception(md, BIT(Q));
    KUNIT_EXPECT_FALSE(test, tinux_publish_ready(md));
    tinux_terminal(md);
    KUNIT_EXPECT_EQ(test, md->stays, 0U);
    KUNIT_EXPECT_EQ(test, md->resets, 1U);
    KUNIT_EXPECT_EQ(test, md->state, MTK_CCCI_FSM_FAILED);
}

static void watchdog(struct kunit *test)
{
    struct mtk_ccci *md = test->priv;

    KUNIT_ASSERT_TRUE(test, tinux_publish_ready(md));
    /* The starter still holds this mutex while registering ports. */
    mutex_lock(&md->fsm_lock);
    mtk_ccci_wdt_isr(0, md);
    mtk_ccci_fsm_exception(md, BIT(Q));
    mtk_ccci_hif_resume(md);
    mutex_unlock(&md->fsm_lock);
    flush_work(&md->ex_work);
    KUNIT_EXPECT_EQ(test, md->disabled, 1U);
    KUNIT_EXPECT_EQ(test, md->stays, 1U);
    KUNIT_EXPECT_EQ(test, md->ex_running, 1U);
    KUNIT_EXPECT_EQ(test, md->unregisters, 1U);
    KUNIT_EXPECT_TRUE(test, md->tinux_uncertain_boot);
    KUNIT_EXPECT_EQ(test, md->state, MTK_CCCI_FSM_FAILED);
    KUNIT_EXPECT_EQ(test, atomic_read(&md->deliveries), 0);
    KUNIT_EXPECT_EQ(test, send_one(md, false), -ENODEV);
}

static void retained_wake(struct kunit *test)
{
    struct mtk_ccci *md = test->priv;

    KUNIT_ASSERT_TRUE(test, tinux_publish_ready(md));
    mutex_lock(&md->fsm_lock);
    mtk_ccci_irq_wake(md, true);
    mtk_ccci_fsm_exception(md, BIT(Q));
    mtk_ccci_irq_wake(md, false);
    mutex_unlock(&md->fsm_lock);
    flush_work(&md->ex_work);
    KUNIT_EXPECT_EQ(test, md->sleep.wake_irqs, BIT(1));
    KUNIT_EXPECT_EQ(test, md->masked, GENMASK(3, 1));
    KUNIT_EXPECT_EQ(test, md->stopped, 0U);
    KUNIT_EXPECT_EQ(test, md->resets, 1U);
    KUNIT_EXPECT_TRUE(test, md->tinux_uncertain_boot);
}

static void active_receive(struct kunit *test)
{
    struct mtk_ccci *md = test->priv;

    KUNIT_ASSERT_TRUE(test, tinux_publish_ready(md));
    md->block_rx = true;
    mtk_ccci_hif_resume(md);
    KUNIT_ASSERT_NE(test, wait_for_completion_timeout(&md->entered, HZ), 0UL);
    mtk_ccci_fsm_exception(md, BIT(Q));
    complete(&md->release);
    flush_work(&md->ex_work);
    KUNIT_EXPECT_EQ(test, atomic_read(&md->deliveries), 1);
    KUNIT_EXPECT_EQ(test, md->resets, 1U);
    KUNIT_EXPECT_FALSE(test, delayed_work_pending(&md->poll_work));
}

/* Deliver the same fault between FSM exit and managed IRQ cleanup.
 * Keep all storage alive so a late worker is observable without a UAF.
 */
static void exit_control(struct kunit *test)
{
    struct mtk_ccci *md = test->priv;

    KUNIT_ASSERT_TRUE(test, tinux_publish_ready(md));
    control_exit(md);
    mtk_ccci_fsm_exception(md, BIT(Q));
    flush_work(&md->ex_work);
    KUNIT_EXPECT_EQ(test, md->ex_running, 1U);
    KUNIT_EXPECT_EQ(test, md->stays, 1U);
}

static void exit_before_fault(struct kunit *test)
{
    struct mtk_ccci *md = test->priv;

    KUNIT_ASSERT_TRUE(test, tinux_publish_ready(md));
    mtk_ccci_fsm_exit(md);
    mtk_ccci_fsm_exception(md, BIT(Q));
    flush_work(&md->ex_work);
    KUNIT_EXPECT_TRUE(test, md->tinux_removing);
    KUNIT_EXPECT_EQ(test, md->ex_running, 0U);
    KUNIT_EXPECT_EQ(test, md->stays, 0U);
    KUNIT_EXPECT_EQ(test, send_one(md, false), -ENODEV);
    KUNIT_EXPECT_EQ(test, md->notifications, 0U);
}

static void fault_before_exit(struct kunit *test)
{
    struct mtk_ccci *md = test->priv;

    KUNIT_ASSERT_TRUE(test, tinux_publish_ready(md));
    mutex_lock(&md->fsm_lock);
    mtk_ccci_fsm_exception(md, BIT(Q));
    mutex_unlock(&md->fsm_lock);
    mtk_ccci_fsm_exit(md);
    KUNIT_EXPECT_FALSE(test, work_busy(&md->ex_work));
    KUNIT_EXPECT_EQ(test, md->ex_running, 1U);
    KUNIT_EXPECT_EQ(test, md->stays, 1U);
    KUNIT_EXPECT_EQ(test, md->relaxes, 1U);
    KUNIT_EXPECT_EQ(test, md->unregisters, 1U);
    KUNIT_EXPECT_EQ(test, md->state, MTK_CCCI_FSM_FAILED);
}

static struct kunit_case cases[] = {
    KUNIT_CASE(exit_control),
    KUNIT_CASE(exit_before_fault),
    KUNIT_CASE(fault_before_exit),
    KUNIT_CASE(stale_control),
    KUNIT_CASE(stale_checked),
    KUNIT_CASE(busy_peer),
    KUNIT_CASE(ring_reject),
    KUNIT_CASE(late_interrupt),
    KUNIT_CASE(early_fault),
    KUNIT_CASE(watchdog),
    KUNIT_CASE(active_receive),
    KUNIT_CASE(retained_wake),
    {}
};

static struct kunit_suite suite = {
    .name = "tinux-ccci-transport",
    .init = setup,
    .exit = teardown,
    .test_cases = cases,
};
kunit_test_suite(suite);
