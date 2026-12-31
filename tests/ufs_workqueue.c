// SPDX-License-Identifier: GPL-2.0-only
/* Diskless KUnit. Never register a host, platform device or disk. */
#include <kunit/test.h>
#include <linux/arm-smccc.h>
#include <linux/completion.h>
#include <linux/delay.h>
#include <linux/platform_device.h>
#include <linux/workqueue.h>
#include <ufs/ufshcd.h>

#include "ccci_owner.h"
#include "ufs_join.h"

#if !IS_ENABLED(CONFIG_KUNIT) || IS_ENABLED(CONFIG_SCSI_UFSHCD) || \
    IS_ENABLED(CONFIG_ARCH_MEDIATEK) || IS_ENABLED(CONFIG_MTK_CCCI)
#error "Diskless KUnit fixture only"
#endif

/* The idle guard reads these simulated board-specific fields. */
struct ufs_mtk_host {
    bool tinux_h8_ack, ref_clk_enabled;
};

static bool ufs_mtk_is_rtff_mtcmos(struct ufs_hba *hba)
{
    return true;
}

/* TINUX_GUARD */

struct trial {
    struct kunit *test;
    struct ufs_hba hba;
    struct ufs_mtk_host variant;
    struct device *child, *leaf;
    struct scsi_device *sdev;
    struct owner owner;
    struct ufs_join *join;
    u64 ticket;
    unsigned int holds, drops, reads, grants;
    u32 doorbell, clock_sample, clock_write;
    unsigned int clock_reads, clock_writes;
    struct request_queue *q[2];
    struct work_struct work;
    struct completion ready, proceed, held, release;
    int calls, resumes, status;
    bool scan, timed_out, cancel, lost, transient;
};

static blk_status_t no_io(struct blk_mq_hw_ctx *ctx,
                          const struct blk_mq_queue_data *data)
{
    WARN_ON_ONCE(1);
    return BLK_STS_IOERR;
}

static const struct blk_mq_ops ops = { .queue_rq = no_io };

static int resume_child(struct device *dev)
{
    struct trial *t = dev_get_drvdata(dev);

    t->resumes++;
    return 0;
}

static int suspend_child(struct device *dev)
{
    struct trial *t = dev_get_drvdata(dev);

    return t->join && t->join->fail_put ? -EIO : 0;
}

static const struct dev_pm_ops child_pm = {
    .runtime_resume = resume_child,
    .runtime_suspend = suspend_child,
};

static const struct device_type child_type = { .pm = &child_pm };

static void free_device(void *data)
{
    struct device *dev = data;

    pm_runtime_disable(dev);
    platform_device_put(to_platform_device(dev));
}

static struct device *new_device(struct trial *t, struct device *parent)
{
    struct platform_device *pdev;
    struct device *dev;

    pdev = platform_device_alloc("tinux-test", PLATFORM_DEVID_NONE);
    if (!pdev)
        return NULL;
    dev = &pdev->dev;
    if (dev_set_name(dev, "test-ufs")) {
        platform_device_put(pdev);
        return NULL;
    }
    dev->parent = parent;
    dev_set_drvdata(dev, t);
    if (parent)
        dev->type = &child_type;
    else
        pm_runtime_no_callbacks(dev);
    pm_runtime_enable(dev);
    if (kunit_add_action_or_reset(t->test, free_device, dev))
        return NULL;
    return dev;
}

static void free_budget(void *data)
{
    sbitmap_free(data);
}

static void free_queue(void *data)
{
    blk_mq_destroy_queue(data);
    blk_put_queue(data);
}

static void free_tags(void *data)
{
    blk_mq_free_tag_set(data);
}

static int init_trial(struct kunit *test)
{
    struct trial *t = kunit_kzalloc(test, sizeof(*t), GFP_KERNEL);
    struct Scsi_Host *host;
    int i, ret;

    if (!t)
        return -ENOMEM;
    t->test = test;
    test->priv = t;
    t->hba.dev = new_device(t, NULL);
    if (!t->hba.dev)
        return -ENOMEM;
    t->child = new_device(t, t->hba.dev);
    if (!t->child)
        return -ENOMEM;
    t->leaf = new_device(t, t->child);
    if (!t->leaf)
        return -ENOMEM;
    host = kunit_kzalloc(test, sizeof(*host), GFP_KERNEL);
    if (!host)
        return -ENOMEM;
    t->hba.host = host;
    t->sdev = kunit_kzalloc(test, sizeof(*t->sdev), GFP_KERNEL);
    if (!t->sdev)
        return -ENOMEM;
    ret = sbitmap_init_node(&t->sdev->budget_map, 16, -1, GFP_KERNEL,
                            NUMA_NO_NODE, false, false);
    if (ret)
        return ret;
    ret = kunit_add_action_or_reset(test, free_budget, &t->sdev->budget_map);
    if (ret)
        return ret;
    host->host_lock = &host->default_lock;
    spin_lock_init(host->host_lock);
    INIT_LIST_HEAD(&host->__devices);
    list_add(&t->sdev->siblings, &host->__devices);
    mutex_init(&host->scan_mutex);
    init_rwsem(&t->hba.clk_scaling_lock);
    ufshcd_set_variant(&t->hba, &t->variant);
    t->variant.tinux_h8_ack = true;
    t->hba.ufshcd_state = UFSHCD_STATE_OPERATIONAL;
    ufshcd_set_ufs_dev_sleep(&t->hba);
    ufshcd_set_link_hibern8(&t->hba);
    init_completion(&t->ready);
    init_completion(&t->proceed);
    init_completion(&t->held);
    init_completion(&t->release);

    ret = blk_mq_alloc_sq_tag_set(&host->tag_set, &ops, 16, 0);
    if (ret)
        return ret;
    ret = kunit_add_action_or_reset(test, free_tags, &host->tag_set);
    if (ret)
        return ret;
    for (i = 0; i < ARRAY_SIZE(t->q); i++) {
        t->q[i] = blk_mq_alloc_queue(&host->tag_set, NULL, NULL);
        if (IS_ERR(t->q[i]))
            return PTR_ERR(t->q[i]);
        ret = kunit_add_action_or_reset(test, free_queue, t->q[i]);
        if (ret)
            return ret;
    }
    return 0;
}

static void check_depth(struct trial *t, int first, int second)
{
    int i;

    for (i = 0; i < ARRAY_SIZE(t->q); i++) {
        int depth = i ? second : first;

        KUNIT_EXPECT_EQ(t->test, t->q[i]->quiesce_depth, depth);
        KUNIT_EXPECT_EQ(t->test, !!blk_queue_quiesced(t->q[i]), !!depth);
    }
}

static int inside(void *data)
{
    struct trial *t = data;

    t->calls++;
    lockdep_assert_held(&t->hba.host->scan_mutex);
    lockdep_assert_held_write(&t->hba.clk_scaling_lock);
    KUNIT_EXPECT_FALSE(t->test, pm_runtime_enabled(t->hba.dev));
    KUNIT_EXPECT_TRUE(t->test, tinux_idle(&t->hba));
    check_depth(t, 2, 1);
    return 0;
}

/* Preserve an unrelated quiesce held by the caller on only one queue. */
static int run_guard(struct trial *t, int (*action)(void *))
{
    int ret;

    blk_mq_quiesce_queue(t->q[0]);
    device_lock(t->hba.dev);
    ret = tinux_guard(&t->hba, action, t);
    device_unlock(t->hba.dev);
    check_depth(t, 1, 0);
    blk_mq_unquiesce_queue(t->q[0]);
    return ret;
}

static void check_exit(struct trial *t, int calls)
{
    struct kunit *test = t->test;

    KUNIT_EXPECT_EQ(test, t->calls, calls);
    KUNIT_EXPECT_FALSE(test, mutex_is_locked(&t->hba.host->scan_mutex));
    KUNIT_EXPECT_FALSE(test, rwsem_is_locked(&t->hba.clk_scaling_lock));
    KUNIT_EXPECT_TRUE(test, pm_runtime_suspended(t->hba.dev));
    KUNIT_EXPECT_TRUE(test, pm_runtime_suspended(t->child));
    KUNIT_EXPECT_TRUE(test, pm_runtime_suspended(t->leaf));
    KUNIT_EXPECT_EQ(test, atomic_read(&t->leaf->power.usage_count), 0);
    KUNIT_EXPECT_EQ(test, atomic_read(&t->child->power.child_count), 0);
    KUNIT_EXPECT_EQ(test, atomic_read(&t->hba.dev->power.usage_count), 0);
    KUNIT_EXPECT_EQ(test, atomic_read(&t->hba.dev->power.child_count), 0);
    KUNIT_EXPECT_EQ(test, atomic_read(&t->child->power.usage_count), 0);
    check_depth(t, 0, 0);
}

static int late_user(void *data)
{
    struct trial *t = data;

    inside(t);
    pm_runtime_get_noresume(t->hba.dev);
    return 0;
}

static void pm_checks(struct kunit *test)
{
    struct trial *t = test->priv;
    struct device *dev = t->hba.dev;

    pm_runtime_disable(dev);
    KUNIT_EXPECT_EQ(test, run_guard(t, inside), -EBUSY);
    KUNIT_EXPECT_FALSE(test, pm_runtime_enabled(dev));
    pm_runtime_enable(dev);
    KUNIT_ASSERT_EQ(test, pm_runtime_resume_and_get(dev), 0);
    KUNIT_EXPECT_EQ(test, run_guard(t, inside), -EBUSY);
    KUNIT_EXPECT_GE(test, pm_runtime_put_sync_suspend(dev), 0);
    pm_runtime_get_noresume(dev);
    KUNIT_EXPECT_EQ(test, run_guard(t, inside), -EBUSY);
    pm_runtime_put_noidle(dev);
    t->variant.tinux_h8_ack = false;
    KUNIT_EXPECT_EQ(test, run_guard(t, inside), -EBUSY);
    t->variant.tinux_h8_ack = true;
    check_exit(t, 0);
    KUNIT_EXPECT_EQ(test, run_guard(t, late_user), -EIO);
    if (t->calls)
        pm_runtime_put_noidle(dev);
    check_exit(t, 1);
    KUNIT_EXPECT_EQ(test, run_guard(t, inside), 0);
    check_exit(t, 2);
}

static void contend(struct work_struct *work)
{
    struct trial *t = container_of(work, struct trial, work);

    if (t->scan)
        mutex_lock(&t->hba.host->scan_mutex);
    else
        down_read(&t->hba.clk_scaling_lock);
    complete(&t->ready);
    t->timed_out = !wait_for_completion_timeout(&t->proceed, 2 * HZ);
    if (t->scan)
        mutex_unlock(&t->hba.host->scan_mutex);
    else
        up_read(&t->hba.clk_scaling_lock);
}

static void contention(struct kunit *test)
{
    struct trial *t = test->priv;
    int i;

    INIT_WORK(&t->work, contend);
    for (i = 0; i < 2; i++) {
        t->scan = i == 0;
        schedule_work(&t->work);
        KUNIT_EXPECT_TRUE(test, wait_for_completion_timeout(&t->ready, HZ));
        KUNIT_EXPECT_EQ(test, run_guard(t, inside), -EBUSY);
        complete(&t->proceed);
        flush_work(&t->work);
        KUNIT_EXPECT_FALSE(test, t->timed_out);
        check_exit(t, 0);
    }
}

/* An independent cancellation owner cannot join under the storage locks. */
static int wait_cancel(void *data)
{
    struct trial *t = data;

    inside(t);
    complete(&t->ready);
    if (!wait_for_completion_timeout(&t->proceed, 2 * HZ))
        return -ETIMEDOUT;
    return -ECANCELED;
}

static void run_worker(struct work_struct *work)
{
    struct trial *t = container_of(work, struct trial, work);

    t->status = run_guard(t, wait_cancel);
}

static void cancel_in_window(struct kunit *test)
{
    struct trial *t = test->priv;

    INIT_WORK(&t->work, run_worker);
    schedule_work(&t->work);
    KUNIT_EXPECT_TRUE(test, wait_for_completion_timeout(&t->ready, HZ));
    complete(&t->proceed);
    cancel_work_sync(&t->work);
    KUNIT_EXPECT_EQ(test, t->status, -ECANCELED);
    check_exit(t, 1);
    KUNIT_EXPECT_EQ(test, run_guard(t, inside), 0);
    check_exit(t, 2);
}

static int try_child(void *data)
{
    struct trial *t = data;
    int ret;

    inside(t);
    ret = pm_runtime_resume_and_get(t->child);
    if (!ret) {
        KUNIT_EXPECT_TRUE(t->test, pm_runtime_status_suspended(t->hba.dev));
        KUNIT_EXPECT_FALSE(t->test, tinux_idle(&t->hba));
        KUNIT_EXPECT_GE(t->test, pm_runtime_put_sync_suspend(t->child), 0);
    }
    return ret;
}

/* Negative control: a complete child resume/suspend can escape both checks. */
static void parent_only(struct kunit *test)
{
    struct trial *t = test->priv;

    KUNIT_EXPECT_EQ(test, run_guard(t, try_child), 0);
    KUNIT_EXPECT_EQ(test, t->resumes, 1);
    check_exit(t, 1);
}

static void child_first(struct kunit *test)
{
    struct trial *t = test->priv;

    pm_runtime_disable(t->child);
    KUNIT_EXPECT_EQ(test, run_guard(t, try_child), -EACCES);
    pm_runtime_enable(t->child);
    KUNIT_EXPECT_EQ(test, t->resumes, 0);
    check_exit(t, 1);
}

static int try_leaf(void *data)
{
    struct trial *t = data;
    int ret;

    inside(t);
    ret = pm_runtime_resume_and_get(t->leaf);
    if (!ret) {
        /* The intermediate device is disabled. The host still looks idle. */
        KUNIT_EXPECT_TRUE(t->test, tinux_idle(&t->hba));
        KUNIT_EXPECT_GE(t->test, pm_runtime_put_sync_suspend(t->leaf), 0);
    }
    return ret;
}

static void grandchild(struct kunit *test)
{
    struct trial *t = test->priv;

    pm_runtime_disable(t->child);
    KUNIT_EXPECT_EQ(test, run_guard(t, try_leaf), 0);
    pm_runtime_enable(t->child);
    KUNIT_EXPECT_EQ(test, t->resumes, 1);
    check_exit(t, 1);
}

/*
 * A separate active-host experiment. Use the pinned UFS core's actual
 * lock, dispatch, budget and drain logic. Replace clock gating and the
 * task doorbell only. No memory-mapped I/O and no controller callbacks.
 */
static struct trial *from_host(struct ufs_hba *hba)
{
    return container_of(hba, struct trial, hba);
}

static u32 read_doorbell(struct ufs_hba *hba, u32 reg)
{
    struct trial *t = from_host(hba);
    struct device *unit = hba->ufs_device_wlun ?
                          &hba->ufs_device_wlun->sdev_gendev : t->child;

    KUNIT_EXPECT_EQ(t->test, reg, REG_UTP_TASK_REQ_DOOR_BELL);
    KUNIT_EXPECT_TRUE(t->test, pm_runtime_active(unit));
    KUNIT_EXPECT_TRUE(t->test, pm_runtime_enabled(hba->dev));
    KUNIT_EXPECT_TRUE(t->test, pm_runtime_active(hba->dev));
    lockdep_assert_held(&hba->host->scan_mutex);
    lockdep_assert_held_write(&hba->clk_scaling_lock);
    check_depth(t, 1, 1);
    t->reads++;
    if (t->transient && t->reads == 1)
        return 1;
    return t->doorbell;
}

int ufshcd_pause_command_processing(struct ufs_hba *hba, u64 timeout_us);
void ufshcd_resume_command_processing(struct ufs_hba *hba);

#undef ufshcd_readl
#define ufshcd_readl(hba, reg) read_doorbell(hba, reg)
#define ufshcd_hold(hba) (from_host(hba)->holds++)
#define ufshcd_release(hba) (from_host(hba)->drops++)
/*
 * Exercise the pinned resume helper, including its irreversible queue
 * restart. The observer cannot change the order or skip any operation.
 */
static void release_step(struct ufs_hba *hba, enum release_step step)
{
    struct trial *t = from_host(hba);
    struct ufs_join *join = t->join;
    struct kunit *test = t->test;
    unsigned int depth = step < QUEUES_RESUMED;

    if (!join)
        return;
    KUNIT_EXPECT_PTR_EQ(test, current, join->owner);
    KUNIT_EXPECT_EQ(test, step, join->step + 1);
    KUNIT_EXPECT_FALSE(test, rwsem_is_locked(&hba->clk_scaling_lock));
    KUNIT_EXPECT_EQ(test, mutex_is_locked(&hba->host->scan_mutex),
                    step < SCAN_UNLOCKED);
    KUNIT_EXPECT_EQ(test, atomic_read(&t->child->power.usage_count),
                    step < PM_DROPPED);
    check_depth(t, depth, depth);
    join->step = step;
    join->observe(join, step);
}

/* TINUX_DRAIN */

/* One task owns scan, dispatch, scaling and the extra mock clock hold.
 * The PM device is a synthetic child, not a physical UFS device WLUN.
 */
int tinux_test_pause(struct kunit *test, struct ufs_join *join)
{
    struct trial *t;
    int ret;

    if (!join || !join->observe || join->owner || test->priv)
        return -EINVAL;
    ret = init_trial(test);
    if (ret)
        return ret;
    t = test->priv;
    ret = pm_runtime_resume_and_get(t->child);
    if (ret < 0)
        return ret;
    ufshcd_set_ufs_dev_active(&t->hba);
    ufshcd_set_link_active(&t->hba);
    ret = ufshcd_pause_command_processing(&t->hba, 20000);
    if (ret) {
        pm_runtime_put_sync_suspend(t->child);
        return ret;
    }

    ufshcd_hold(&t->hba);
    KUNIT_EXPECT_EQ(test, t->holds, t->drops + 1);
    join->owner = current;
    join->held = true;
    t->join = join;
    return 0;
}

int tinux_test_resume(struct kunit *test, struct ufs_join *join)
{
    struct trial *t = test->priv;
    int ret;

    if (!t || !join || t->join != join || current != join->owner)
        return -EPERM;
    if (!join->held || join->step)
        return -EALREADY;
    lockdep_assert_held(&t->hba.host->scan_mutex);
    lockdep_assert_held_write(&t->hba.clk_scaling_lock);
    check_depth(t, 1, 1);
    join->held = false;
    ufshcd_resume_command_processing(&t->hba);
    ufshcd_release(&t->hba);
    ret = pm_runtime_put_sync_suspend(t->child);
    release_step(&t->hba, PM_DROPPED);
    return ret < 0 ? ret : 0;
}

void tinux_test_dispose(struct kunit *test, struct ufs_join *join, bool held)
{
    struct trial *t = test->priv;

    KUNIT_EXPECT_EQ(test, join->held, held);
    KUNIT_EXPECT_EQ(test, join->step, held ? 0 : PM_DROPPED);
    KUNIT_EXPECT_EQ(test, t->holds, 2);
    KUNIT_EXPECT_EQ(test, t->drops, held ? 1 : 2);
    check_depth(t, held, held);

    /* Fixture cleanup only. No disk exists and no peer can send I/O. */
    t->join = NULL;
    if (join->held) {
        ufshcd_resume_command_processing(&t->hba);
        ufshcd_release(&t->hba);
        KUNIT_EXPECT_GE(test, pm_runtime_put_sync_suspend(t->child), 0);
    } else if (join->fail_put) {
        KUNIT_EXPECT_EQ(test, atomic_read(&t->child->power.usage_count), 0);
        KUNIT_EXPECT_NE(test, t->child->power.runtime_error, 0);
        /* No second put. Reset the failed synthetic device at teardown. */
        pm_runtime_disable(t->child);
        KUNIT_EXPECT_EQ(test, pm_runtime_set_suspended(t->child), 0);
        pm_runtime_enable(t->child);
    }
    pm_runtime_barrier(t->hba.dev);
    KUNIT_EXPECT_GE(test, pm_runtime_suspend(t->hba.dev), 0);
    KUNIT_EXPECT_EQ(test, t->holds, t->drops);
    check_exit(t, 0);
}
#undef ufshcd_readl

/* TINUX_REGS */

/* The sample is independent of writes, including a lost request. */
static u32 read_clock(struct ufs_hba *hba, u32 reg)
{
    struct trial *t = from_host(hba);

    KUNIT_EXPECT_EQ(t->test, reg, REG_UFS_REFCLK_CTRL);
    t->clock_reads++;
    return t->clock_sample;
}

static void write_clock(struct ufs_hba *hba, u32 value, u32 reg)
{
    struct trial *t = from_host(hba);

    KUNIT_EXPECT_EQ(t->test, reg, REG_UFS_REFCLK_CTRL);
    t->clock_writes++;
    t->clock_write = value;
}

#undef ufshcd_writel
#define ufshcd_writel(hba, val, reg) write_clock(hba, val, reg)
#define ufshcd_readl(hba, reg) read_clock(hba, reg)
#define ufs_mtk_ref_clk_notify(on, stage, res) ((void)sizeof(res))
#define ufshcd_delay_us(wait, slack) ((void)0)
/* TINUX_CLOCK */
#define ufs_mtk_setup_ref_clk lab_setup_ref_clk
/* TINUX_LAB_CLOCK */
#undef ufs_mtk_setup_ref_clk
#undef ufshcd_delay_us
#undef ufs_mtk_ref_clk_notify
#undef ufshcd_writel
#include "ufs_wlun.h"
#undef ufshcd_release
#undef ufshcd_hold
#undef ufshcd_readl

/*
 * Model one admission. A single task must own both pause and resume.
 * The test thread either cancels before the grant or simulates a release
 * after the grant. A timeout is a fixture failure, never a real release.
 */
static void active_worker(struct work_struct *work)
{
    struct trial *t = container_of(work, struct trial, work);
    struct kunit *test = t->test;
    enum result result;

    t->status = pm_runtime_resume_and_get(t->child);
    if (t->status) {
        finish(&t->owner, t->ticket, PM_FAIL);
        complete(&t->ready);
        return;
    }
    t->status = ufshcd_pause_command_processing(&t->hba, 20000);
    if (t->status) {
        result = finish(&t->owner, t->ticket, DRAIN_FAIL);
        KUNIT_EXPECT_EQ(test, result, REJECT);
        complete(&t->ready);
        goto put;
    }

    complete(&t->ready);
    t->timed_out = !wait_for_completion_timeout(&t->proceed, 2 * HZ);
    if (t->timed_out || READ_ONCE(t->cancel))
        close_epoch(&t->owner, t->owner.epoch, false);
    result = finish(&t->owner, t->ticket, t->lost ? SEND_UNKNOWN : OK);
    if (result == COMPLETE || t->owner.stage == UNCERTAIN) {
        /* Independent test thread confirms release or simulated peer off. */
        t->grants += result == COMPLETE;
        complete(&t->held);
        if (!wait_for_completion_timeout(&t->release, 2 * HZ)) {
            t->timed_out = true;
        } else if (t->lost) {
            KUNIT_EXPECT_EQ(test, result, IGNORE);
            KUNIT_EXPECT_EQ(test, t->owner.stage, UNCERTAIN);
            KUNIT_EXPECT_EQ(test, admit(&t->owner, t->owner.epoch, HOLD), 0);
            close_epoch(&t->owner, t->owner.epoch, true);
            t->status = -ENOMSG;
        } else {
            u64 ticket = admit(&t->owner, t->owner.epoch, RELEASE);

            KUNIT_EXPECT_EQ(test, finish(&t->owner, ticket, OK), COMPLETE);
        }
    } else {
        KUNIT_EXPECT_EQ(test, result, IGNORE);
        t->status = -ECANCELED;
    }
    ufshcd_resume_command_processing(&t->hba);
put:
    check_depth(t, 0, 0);
    KUNIT_EXPECT_GE(test, pm_runtime_put_sync_suspend(t->child), 0);
}

static void active_trial(struct kunit *test, int expected)
{
    struct trial *t = test->priv;

    t->owner.closed = t->owner.off = true;
    KUNIT_ASSERT_TRUE(test, open_epoch(&t->owner));
    t->ticket = admit(&t->owner, t->owner.epoch, HOLD);
    KUNIT_ASSERT_NE(test, t->ticket, 0);
    INIT_WORK(&t->work, active_worker);
    schedule_work(&t->work);
    KUNIT_EXPECT_TRUE(test, wait_for_completion_timeout(&t->ready, HZ));
    WRITE_ONCE(t->cancel, expected == -ECANCELED);
    complete(&t->proceed);
    if (expected == 0 || expected == -ENOMSG) {
        KUNIT_EXPECT_TRUE(test, wait_for_completion_timeout(&t->held, HZ));
        KUNIT_EXPECT_TRUE(test, mutex_is_locked(&t->hba.host->scan_mutex));
        KUNIT_EXPECT_TRUE(test, rwsem_is_locked(&t->hba.clk_scaling_lock));
        KUNIT_EXPECT_EQ(test, atomic_read(&t->child->power.usage_count), 1);
        KUNIT_EXPECT_TRUE(test, blk_queue_quiesced(t->q[0]));
        KUNIT_EXPECT_TRUE(test, blk_queue_quiesced(t->q[1]));
    }
    complete(&t->release);
    flush_work(&t->work);

    /* Drain any async parent idle request before checking balances. */
    pm_runtime_barrier(t->hba.dev);
    KUNIT_EXPECT_GE(test, pm_runtime_suspend(t->hba.dev), 0);
    KUNIT_EXPECT_FALSE(test, t->timed_out);
    KUNIT_EXPECT_EQ(test, t->status, expected);
    KUNIT_EXPECT_EQ(test, t->grants, expected ? 0 : 1);
    KUNIT_EXPECT_EQ(test, t->holds, 1);
    KUNIT_EXPECT_EQ(test, t->drops, 1);
    KUNIT_EXPECT_GE(test, t->reads, expected == -EBUSY || t->transient ? 2 : 1);
    KUNIT_EXPECT_EQ(test, t->owner.stage, IDLE);
    KUNIT_EXPECT_EQ(test, t->owner.gets, 1);
    KUNIT_EXPECT_EQ(test, t->owner.puts, 1);
    KUNIT_EXPECT_EQ(test, t->owner.freezes, t->owner.thaws);
    check_exit(t, 0);
}

static void active_pair(struct kunit *test)
{
    active_trial(test, 0);
}

static void uncertain_reply(struct kunit *test)
{
    struct trial *t = test->priv;

    t->lost = true;
    active_trial(test, -ENOMSG);
}

static void transient_task(struct kunit *test)
{
    struct trial *t = test->priv;

    t->transient = true;
    active_trial(test, 0);
}

static void active_cancel(struct kunit *test)
{
    active_trial(test, -ECANCELED);
}

static void budget_timeout(struct kunit *test)
{
    struct trial *t = test->priv;

    sbitmap_set_bit(&t->sdev->budget_map, 0);
    active_trial(test, -EBUSY);
    sbitmap_clear_bit(&t->sdev->budget_map, 0);
}

static void task_timeout(struct kunit *test)
{
    struct trial *t = test->priv;

    t->doorbell = 1;
    active_trial(test, -EBUSY);
}

static struct kunit_case cases[] = {
    KUNIT_CASE(pm_checks),
    KUNIT_CASE(contention),
    KUNIT_CASE(cancel_in_window),
    KUNIT_CASE(parent_only),
    KUNIT_CASE(child_first),
    KUNIT_CASE(grandchild),
    KUNIT_CASE(active_pair),
    KUNIT_CASE(active_cancel),
    KUNIT_CASE(uncertain_reply),
    KUNIT_CASE(transient_task),
    KUNIT_CASE(budget_timeout),
    KUNIT_CASE(task_timeout),
    KUNIT_CASE(wlun_ready),
    KUNIT_CASE(wlun_asleep),
    KUNIT_CASE(wlun_disabled),
    KUNIT_CASE(wlun_unbound),
    KUNIT_CASE(wlun_cancelled),
    KUNIT_CASE(wlun_removed),
    KUNIT_CASE(wlun_scan_busy),
    KUNIT_CASE(wlun_device_busy),
    KUNIT_CASE(wlun_scale_busy),
    KUNIT_CASE(wlun_drain_timeout),
    KUNIT_CASE(wlun_no_clock),
    KUNIT_CASE(wlun_ack_only),
    KUNIT_CASE(wlun_clock_clear),
    KUNIT_CASE(wlun_invalid_read),
    KUNIT_CASE(wlun_cache_off),
    KUNIT_CASE(clock_cached),
    KUNIT_CASE(clock_write_lost),
    KUNIT_CASE(clock_off_ok),
    KUNIT_CASE(clock_off_stale),
    KUNIT_CASE(clock_off_invalid),
    KUNIT_CASE(clock_off_timeout),
    KUNIT_CASE(clock_off_active_link),
    KUNIT_CASE(clock_off_cached),
    {}
};

static struct kunit_suite suite = {
    .name = "tinux-ufs-guard",
    .init = init_trial,
    .test_cases = cases,
};

kunit_test_suite(suite);
