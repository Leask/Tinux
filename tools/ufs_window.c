// SPDX-License-Identifier: GPL-2.0-only
/* Included only in the pinned built-in MediaTek UFS lab driver. */
#include <linux/blk-mq.h>
#include <linux/pm_runtime.h>
#include <scsi/scsi_host.h>

int tinux_ufs_idle_window(int (*action)(void *), void *data);

static bool tinux_idle(struct ufs_hba *hba)
{
    struct ufs_mtk_host *host = ufshcd_get_variant(hba);
    struct device *dev = hba->dev;

    /* No register reads on a powered-down controller. */
    return pm_runtime_status_suspended(dev) &&
           !atomic_read(&dev->power.usage_count) &&
           !atomic_read(&dev->power.child_count) &&
           !dev->power.runtime_error && !hba->mcq_enabled &&
           !hba->shutting_down && !hba->is_sys_suspended &&
           !hba->pm_op_in_progress && !hba->outstanding_tasks &&
           !hba->outstanding_reqs &&
           hba->ufshcd_state == UFSHCD_STATE_OPERATIONAL &&
           ufshcd_is_ufs_dev_sleep(hba) && ufshcd_is_link_hibern8(hba) &&
           ufs_mtk_is_rtff_mtcmos(hba) &&
           host->tinux_h8_ack && !host->ref_clk_enabled;
}

/*
 * Only an idle, unmounted RAM test. The normal runtime suspend has already
 * drained the host. Never use the active-host doorbell helper here. Pin the
 * suspended state and repeat the checks after the PM barrier and at exit.
 */
static int tinux_guard(struct ufs_hba *hba, int (*action)(void *), void *data)
{
    struct device *dev = hba->dev;
    struct Scsi_Host *shost = hba->host;
    int ret = -EBUSY;

    if (!pm_runtime_suspended(dev))
        return ret;

    /* A pending resume may run here. Hold no SCSI or scaling locks. */
    pm_runtime_disable(dev);
    if (!pm_runtime_status_suspended(dev) ||
        !mutex_trylock(&shost->scan_mutex))
        goto restore_pm;
    blk_mq_quiesce_tagset(&shost->tag_set);
    if (down_write_trylock(&hba->clk_scaling_lock)) {
        if (tinux_idle(hba)) {
            ret = action(data);
            if (!tinux_idle(hba))
                ret = -EIO;
        }
        up_write(&hba->clk_scaling_lock);
    }
    pm_runtime_enable(dev);
    blk_mq_unquiesce_tagset(&shost->tag_set);
    mutex_unlock(&shost->scan_mutex);
    return ret;
restore_pm:
    pm_runtime_enable(dev);
    return ret;
}

int tinux_ufs_idle_window(int (*action)(void *), void *data)
{
    struct device_node *np;
    struct platform_device *pdev;
    struct device *dev;
    struct ufs_hba *hba;
    int ret = -ENODEV;

    np = of_find_node_by_path("/soc@0/ufshci@112b0000");
    if (!np)
        return ret;
    pdev = of_find_device_by_node(np);
    of_node_put(np);
    if (!pdev)
        return ret;

    dev = &pdev->dev;
    if (device_trylock(dev)) {
        if (dev->driver && !strcmp(dev->driver->name, "ufshcd-mtk") &&
            of_device_is_compatible(dev->of_node, "mediatek,mt8183-ufshci")) {
            hba = dev_get_drvdata(dev);
            if (hba && hba->dev == dev && ufshcd_get_variant(hba))
                ret = tinux_guard(hba, action, data);
        }
        device_unlock(dev);
    }
    put_device(dev);
    return ret;
}
