// SPDX-License-Identifier: GPL-2.0-only
/* Private KUnit fixture, included after the pinned UFS drain code. */
#ifndef TINUX_KUNIT_WLUN_H
#define TINUX_KUNIT_WLUN_H

enum wl_fault {
    WL_NONE, WL_ASLEEP, WL_PM_DISABLED, WL_UNBIND, WL_CANCEL, WL_REMOVE,
    WL_SCAN_BUSY, WL_DEVICE_BUSY, WL_SCALE_BUSY, WL_DRAIN, WL_NO_CLOCK,
    WL_ACK_ONLY, WL_CLOCK_CLEAR, WL_INVALID_READ, WL_CACHE_OFF
};

struct wl_job {
    struct trial *t;
    struct work_struct work;
    struct completion pinned, proceed;
    int result;
};

static const struct scsi_host_template wl_template = { .name = "test-ufs" };
static struct device_driver wl_driver = { .name = "ufs_device_wlun" };

/* A cached flag or equal bits alone do not establish an ON state. */
static bool clock_confirmed(struct ufs_hba *hba)
{
    struct ufs_mtk_host *host = ufshcd_get_variant(hba);
    u32 mask = REFCLK_REQUEST | REFCLK_ACK;
    u32 sample;

    if (!host->ref_clk_enabled)
        return false;
    sample = ufshcd_readl(hba, REG_UFS_REFCLK_CTRL);
    return sample != U32_MAX && (sample & mask) == mask;
}

/* These negative controls invoke the unmodified setup function. */
static void clock_cached(struct kunit *test)
{
    struct trial *t = test->priv;

    t->variant.ref_clk_enabled = true;
    t->clock_sample = REFCLK_REQUEST;
    KUNIT_ASSERT_EQ(test, ufs_mtk_setup_ref_clk(&t->hba, true), 0);
    KUNIT_EXPECT_EQ(test, t->clock_writes, 0);
    KUNIT_EXPECT_EQ(test, t->clock_reads, 0);
    KUNIT_EXPECT_FALSE(test, clock_confirmed(&t->hba));
    KUNIT_EXPECT_EQ(test, t->clock_reads, 1);
}

static void clock_write_lost(struct kunit *test)
{
    struct trial *t = test->priv;

    t->clock_sample = 0;
    KUNIT_ASSERT_EQ(test, ufs_mtk_setup_ref_clk(&t->hba, true), 0);
    KUNIT_EXPECT_EQ(test, t->clock_writes, 1);
    KUNIT_EXPECT_EQ(test, t->clock_write, REFCLK_REQUEST);
    KUNIT_EXPECT_EQ(test, t->clock_reads, 1);
    KUNIT_EXPECT_TRUE(test, t->variant.ref_clk_enabled);
    KUNIT_EXPECT_FALSE(test, clock_confirmed(&t->hba));
    KUNIT_EXPECT_EQ(test, t->clock_reads, 2);
}

/*
 * Exercise the exact RAM-only patch with an initially stale success
 * marker. All decisions use the setup sample, never a second MMIO read.
 */
static void check_off(struct kunit *test, u32 sample, bool accepted)
{
    struct trial *t = test->priv;
    unsigned int reads;
    int ret;

    t->variant.ref_clk_enabled = true;
    t->clock_sample = sample;
    ret = lab_setup_ref_clk(&t->hba, false);
    KUNIT_EXPECT_EQ(test, ret, sample == REFCLK_ACK ? -ETIMEDOUT : 0);
    KUNIT_EXPECT_FALSE(test, t->variant.ref_clk_enabled);
    KUNIT_EXPECT_EQ(test, t->clock_writes, 1);
    KUNIT_EXPECT_EQ(test, t->clock_write, REFCLK_RELEASE);
    reads = t->clock_reads;
    KUNIT_EXPECT_GT(test, reads, 0);
    if (!ret)
        KUNIT_EXPECT_EQ(test, reads, 1);
    KUNIT_EXPECT_EQ(test, t->variant.tinux_h8_ack, accepted);
    KUNIT_EXPECT_EQ(test, tinux_idle(&t->hba), accepted);
    KUNIT_EXPECT_EQ(test, t->clock_reads, reads);
}

static void clock_off_ok(struct kunit *test)
{
    check_off(test, 0, true);
}

static void clock_off_stale(struct kunit *test)
{
    check_off(test, REFCLK_REQUEST | REFCLK_ACK, false);
}

static void clock_off_invalid(struct kunit *test)
{
    check_off(test, U32_MAX, false);
}

static void clock_off_timeout(struct kunit *test)
{
    check_off(test, REFCLK_ACK, false);
}

static void clock_off_active_link(struct kunit *test)
{
    struct trial *t = test->priv;

    ufshcd_set_link_active(&t->hba);
    check_off(test, 0, false);
}

static void clock_off_cached(struct kunit *test)
{
    struct trial *t = test->priv;

    KUNIT_ASSERT_EQ(test, lab_setup_ref_clk(&t->hba, false), 0);
    KUNIT_EXPECT_FALSE(test, t->variant.tinux_h8_ack);
    KUNIT_EXPECT_FALSE(test, tinux_idle(&t->hba));
    KUNIT_EXPECT_EQ(test, t->clock_reads, 0);
    KUNIT_EXPECT_EQ(test, t->clock_writes, 0);
}

/* The caller already owns the HBA. A reference keeps the object alive,
 * but cannot keep its driver bound or its queue registered.
 */
static struct scsi_device *pin_wlun(struct ufs_hba *hba)
{
    struct scsi_device *sdev;
    unsigned long flags;

    spin_lock_irqsave(hba->host->host_lock, flags);
    sdev = hba->ufs_device_wlun;
    if (!sdev || !scsi_device_online(sdev) || scsi_device_get(sdev))
        sdev = NULL;
    spin_unlock_irqrestore(hba->host->host_lock, flags);
    return sdev;
}

static bool still_bound(struct ufs_hba *hba, struct scsi_device *sdev)
{
    unsigned long flags;
    bool same;

    lockdep_assert_held(&hba->host->scan_mutex);
    device_lock_assert(&sdev->sdev_gendev);
    spin_lock_irqsave(hba->host->host_lock, flags);
    same = hba->ufs_device_wlun == sdev && sdev->host == hba->host &&
           sdev->sdev_state == SDEV_RUNNING;
    spin_unlock_irqrestore(hba->host->host_lock, flags);
    return same && sdev->sdev_gendev.driver == &wl_driver;
}

/*
 * Test-only admission for an already active host. Never wake a device
 * under the scan lock. The quiesce barrier and clock hold can still wait.
 * No worker ever transfers a held lock to another task.
 */
static int try_wlun(struct wl_job *job, struct scsi_device *sdev)
{
    struct trial *t = job->t;
    struct ufs_hba *hba = &t->hba;
    struct device *dev = &sdev->sdev_gendev;
    struct Scsi_Host *host = hba->host;
    int ret = -EBUSY;

    if (!mutex_trylock(&host->scan_mutex))
        return ret;
    if (!device_trylock(dev))
        goto scan;
    if (!still_bound(hba, sdev)) {
        ret = -ENODEV;
        goto device;
    }
    if (pm_runtime_get_if_active(hba->dev) != 1)
        goto device;
    if (pm_runtime_get_if_active(dev) != 1)
        goto parent;

    blk_mq_quiesce_tagset(&host->tag_set);
    if (!down_write_trylock(&hba->clk_scaling_lock))
        goto queues;
    if (hba->shutting_down || hba->pm_op_in_progress ||
        hba->is_sys_suspended || !ufshcd_is_ufs_dev_active(hba) ||
        !ufshcd_is_link_active(hba) ||
        ufshcd_wait_for_pending_cmds(hba, 20000))
        goto scaling;

    /* The drain has already dropped its own hold. The second hold and
     * clock acknowledgement below are synthetic. Never answer a real RPC.
     */
    KUNIT_EXPECT_EQ(t->test, t->holds, t->drops);
    ufshcd_hold(hba);
    ret = -EAGAIN;
    if (still_bound(hba, sdev) && clock_confirmed(hba)) {
        KUNIT_EXPECT_EQ(t->test, t->holds, t->drops + 1);
        KUNIT_EXPECT_EQ(t->test, atomic_read(&dev->power.usage_count), 2);
        KUNIT_EXPECT_EQ(t->test, atomic_read(&hba->dev->power.usage_count), 1);
        t->grants++;
        ret = 0;
    }
    ufshcd_release(hba);
scaling:
    up_write(&hba->clk_scaling_lock);
queues:
    blk_mq_unquiesce_tagset(&host->tag_set);
    device_unlock(dev);
    mutex_unlock(&host->scan_mutex);
    pm_runtime_put(dev);
    pm_runtime_put(hba->dev);
    return ret;
parent:
    device_unlock(dev);
    mutex_unlock(&host->scan_mutex);
    pm_runtime_put(hba->dev);
    return ret;
device:
    device_unlock(dev);
scan:
    mutex_unlock(&host->scan_mutex);
    return ret;
}

static void wl_worker(struct work_struct *work)
{
    struct wl_job *job = container_of(work, struct wl_job, work);
    struct scsi_device *sdev = pin_wlun(&job->t->hba);

    complete(&job->pinned);
    if (!sdev) {
        job->result = -ENODEV;
        return;
    }
    if (!wait_for_completion_timeout(&job->proceed, 2 * HZ))
        job->result = -ETIMEDOUT;
    else
        job->result = try_wlun(job, sdev);
    scsi_device_put(sdev);
}

static void wl_free(struct device *dev)
{
    kfree(container_of(dev, struct scsi_device, sdev_gendev));
}

static void wl_cleanup(void *data)
{
    struct device *dev = data;

    pm_runtime_disable(dev);
    dev->driver = NULL;
    put_device(dev);
}

static void wl_trial(struct kunit *test, enum wl_fault fault, int expected)
{
    struct trial *t = test->priv;
    struct ufs_hba *hba = &t->hba;
    struct Scsi_Host *host = hba->host;
    struct wl_job job = { .t = t, .result = -EINPROGRESS };
    struct scsi_device *sdev;
    struct device *dev;
    unsigned long flags;
    unsigned int refs;
    bool awake = fault != WL_ASLEEP;

    /* No device_add, no SCSI scan. The synthetic disk budget and this
     * device WLUN are distinct objects.
     */
    sdev = kzalloc(sizeof(*sdev), GFP_KERNEL);
    KUNIT_ASSERT_NOT_NULL(test, sdev);
    host->hostt = &wl_template;
    sdev->host = host;
    sdev->sdev_state = fault == WL_CANCEL ? SDEV_CANCEL : SDEV_RUNNING;
    hba->ufs_device_wlun = sdev;
    dev = &sdev->sdev_gendev;
    device_initialize(dev);
    dev->parent = hba->dev;
    dev->type = &child_type;
    dev->release = wl_free;
    dev->driver = &wl_driver;
    dev_set_drvdata(dev, t);
    pm_runtime_enable(dev);
    KUNIT_ASSERT_EQ(test, kunit_add_action_or_reset(test, wl_cleanup, dev), 0);
    KUNIT_ASSERT_EQ(test, dev_set_name(dev, "test-wlun"), 0);
    if (awake) {
        KUNIT_ASSERT_EQ(test, pm_runtime_resume_and_get(dev), 0);
        ufshcd_set_ufs_dev_active(hba);
        ufshcd_set_link_active(hba);
    }
    t->variant.ref_clk_enabled = fault != WL_CACHE_OFF;
    t->clock_sample = REFCLK_REQUEST | REFCLK_ACK;
    if (fault == WL_NO_CLOCK)
        t->clock_sample = REFCLK_REQUEST;
    if (fault == WL_ACK_ONLY)
        t->clock_sample = REFCLK_ACK;
    if (fault == WL_CLOCK_CLEAR)
        t->clock_sample = 0;
    if (fault == WL_INVALID_READ)
        t->clock_sample = U32_MAX;
    if (fault == WL_DRAIN)
        t->doorbell = 1;
    if (fault == WL_PM_DISABLED)
        pm_runtime_disable(dev);

    refs = kref_read(&dev->kobj.kref);
    init_completion(&job.pinned);
    init_completion(&job.proceed);
    INIT_WORK(&job.work, wl_worker);
    schedule_work(&job.work);
    KUNIT_EXPECT_TRUE(test, wait_for_completion_timeout(&job.pinned, HZ));
    KUNIT_EXPECT_EQ(test, kref_read(&dev->kobj.kref),
                    refs + (fault != WL_CANCEL));

    /* Change identity or binding after lookup, or keep a conflicting
     * lock until the other task returns. No real devices are removed.
     */
    if (fault == WL_REMOVE) {
        mutex_lock(&host->scan_mutex);
        spin_lock_irqsave(host->host_lock, flags);
        hba->ufs_device_wlun = NULL;
        spin_unlock_irqrestore(host->host_lock, flags);
        mutex_unlock(&host->scan_mutex);
    }
    if (fault == WL_UNBIND) {
        device_lock(dev);
        dev->driver = NULL;
        device_unlock(dev);
    }
    if (fault == WL_SCAN_BUSY)
        mutex_lock(&host->scan_mutex);
    if (fault == WL_DEVICE_BUSY)
        device_lock(dev);
    if (fault == WL_SCALE_BUSY)
        down_read(&hba->clk_scaling_lock);
    complete(&job.proceed);
    flush_work(&job.work);
    if (fault == WL_SCALE_BUSY)
        up_read(&hba->clk_scaling_lock);
    if (fault == WL_DEVICE_BUSY)
        device_unlock(dev);
    if (fault == WL_SCAN_BUSY)
        mutex_unlock(&host->scan_mutex);
    if (fault == WL_PM_DISABLED)
        pm_runtime_enable(dev);

    KUNIT_EXPECT_EQ(test, job.result, expected);
    KUNIT_EXPECT_EQ(test, kref_read(&dev->kobj.kref), refs);
    KUNIT_EXPECT_EQ(test, t->resumes, awake ? 1 : 0);
    KUNIT_EXPECT_EQ(test, t->grants, expected == 0);
    KUNIT_EXPECT_EQ(test, t->holds, t->drops);
    KUNIT_EXPECT_EQ(test, t->holds, fault == WL_DRAIN ? 1 :
                    (expected == -EAGAIN || !expected ? 2 : 0));
    KUNIT_EXPECT_EQ(test, t->clock_writes, 0);
    KUNIT_EXPECT_EQ(test, t->clock_reads,
                    t->holds == 2 && fault != WL_CACHE_OFF);
    KUNIT_EXPECT_EQ(test, atomic_read(&dev->power.usage_count), awake ? 1 : 0);
    KUNIT_EXPECT_EQ(test, atomic_read(&hba->dev->power.usage_count), 0);
    if (awake)
        KUNIT_EXPECT_GE(test, pm_runtime_put_sync_suspend(dev), 0);
    KUNIT_EXPECT_TRUE(test, pm_runtime_suspended(dev));
    pm_runtime_barrier(hba->dev);
    KUNIT_EXPECT_GE(test, pm_runtime_suspend(hba->dev), 0);
    check_exit(t, 0);
}

#define WL_TEST(name, fault, status)                         \
    static void name(struct kunit *test)                     \
    {                                                        \
        wl_trial(test, fault, status);                       \
    }

WL_TEST(wlun_ready, WL_NONE, 0)
WL_TEST(wlun_asleep, WL_ASLEEP, -EBUSY)
WL_TEST(wlun_disabled, WL_PM_DISABLED, -EBUSY)
WL_TEST(wlun_unbound, WL_UNBIND, -ENODEV)
WL_TEST(wlun_cancelled, WL_CANCEL, -ENODEV)
WL_TEST(wlun_removed, WL_REMOVE, -ENODEV)
WL_TEST(wlun_scan_busy, WL_SCAN_BUSY, -EBUSY)
WL_TEST(wlun_device_busy, WL_DEVICE_BUSY, -EBUSY)
WL_TEST(wlun_scale_busy, WL_SCALE_BUSY, -EBUSY)
WL_TEST(wlun_drain_timeout, WL_DRAIN, -EBUSY)
WL_TEST(wlun_no_clock, WL_NO_CLOCK, -EAGAIN)
WL_TEST(wlun_ack_only, WL_ACK_ONLY, -EAGAIN)
WL_TEST(wlun_clock_clear, WL_CLOCK_CLEAR, -EAGAIN)
WL_TEST(wlun_invalid_read, WL_INVALID_READ, -EAGAIN)
WL_TEST(wlun_cache_off, WL_CACHE_OFF, -EAGAIN)
#undef WL_TEST

#endif
