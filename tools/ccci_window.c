// SPDX-License-Identifier: GPL-2.0-only
/* Included in the built-in CCCI FSM for the separate RAM trials. */
#include <linux/init.h>
#include <linux/sched.h>
#include <linux/sysfs.h>

extern int tinux_ufs_idle_window(int (*action)(void *), void *data);

/* One platform MD, one attempt, even on failure. Held under fsm_lock. */
static bool tinux_attempted;
static bool tinux_verified;

static int tinux_lk_ready(struct mtk_ccci *md)
{
    if (power_ctrl || mtk_ccci_rt_enabled() || md->hif_on ||
        md->state != MTK_CCCI_FSM_LK_OWNED ||
        md->md_domain_held || md->lk_modem_gone || !md->topckgen)
        return -EPERM;
    return mtk_ccci_md_pwr_ack(md) == 1 ? 0 : -EIO;
}

static int tinux_off_confirmed(struct mtk_ccci *md)
{
    unsigned int v;

    if (mtk_ccci_md_pwr_ack(md) != 0 ||
        regmap_read(md->topckgen, TOPCKGEN_MD1_CLK_MOD, &v) ||
        (v & TOPCKGEN_MD1_CLK_MASK) != TOPCKGEN_MD1_CLK_MASK)
        return -EIO;
    return 0;
}

static int tinux_guard_only(void *data)
{
    /* No SiP calls, power domain, HIF or calibration messages. */
    return tinux_lk_ready(data);
}

static int tinux_off_only(void *data)
{
    struct mtk_ccci *md = data;
    struct device *dev = md->dev;
    struct arm_smccc_res res;
    int ret;

    if (!md->md_domain || !device_may_wakeup(dev) || device_out_band_wakeup(dev) ||
        !pm_runtime_suspended(dev) || atomic_read(&dev->power.usage_count))
        return -EBUSY;
    if (tinux_lk_ready(md))
        return -EPERM;
    mtk_ccci_sip(md, CCCI_SIP_MD_POWER_CONFIG,
                 CCCI_SIP_PWR_CHECK_DONE, 0, &res);
    if (res.a0 || mtk_ccci_md_pwr_ack(md) != 1)
        return -EIO;

    /*
     * Match the pinned driver's genpd takeover of an already running MD.
     * No restart path, WDT, CCIF clock request, data port or HS1.
     */
    ret = pm_runtime_resume_and_get(dev);
    if (ret < 0)
        return ret;
    ret = pm_runtime_put_sync_suspend(dev);
    if (ret < 0 || !pm_runtime_suspended(dev) ||
        mtk_ccci_md_pwr_ack(md) != 0)
        return -EIO;

    mdelay(4);
    mtk_ccci_sip(md, CCCI_SIP_MD_FLIGHT_MODE_SET, 1, 0, &res);
    if (res.a0 || mtk_ccci_topckgen_md_clk(md, false) ||
        tinux_off_confirmed(md))
        return -EIO;
    md->lk_modem_gone = true;
    WRITE_ONCE(md->state, MTK_CCCI_FSM_STOPPED);
    return 0;
}

static ssize_t tinux_window_show(struct device *dev,
                                 struct device_attribute *attr, char *buf)
{
    struct mtk_ccci *md = dev_get_drvdata(dev);
    int ret;

    if (task_pid_nr(current) != 1 || !mutex_trylock(&md->fsm_lock))
        return -EPERM;
    if (!tinux_verified || md->hif_on || !device_may_wakeup(dev) ||
        device_out_band_wakeup(dev)) {
        ret = -EPERM;
    } else if (md->md_domain && md->lk_modem_gone) {
        ret = tinux_off_confirmed(md);
        if (!ret)
            ret = sysfs_emit(buf, "off\n");
    } else {
        ret = tinux_lk_ready(md);
        if (!ret)
            ret = sysfs_emit(buf, "lk\n");
    }
    mutex_unlock(&md->fsm_lock);
    return ret;
}

static ssize_t tinux_window_store(struct device *dev,
                                  struct device_attribute *attr,
                                  const char *buf, size_t count)
{
    struct mtk_ccci *md = dev_get_drvdata(dev);
    int ret = -EPERM;

    if (task_pid_nr(current) != 1 || !mutex_trylock(&md->fsm_lock))
        return ret;
    if (!tinux_attempted && !tinux_lk_ready(md)) {
        tinux_attempted = true;
        if (md->md_domain && sysfs_streq(buf, "off"))
            ret = tinux_ufs_idle_window(tinux_off_only, md);
        if (!md->md_domain && sysfs_streq(buf, "guard"))
            ret = tinux_ufs_idle_window(tinux_guard_only, md);
        tinux_verified = !ret;
    }
    mutex_unlock(&md->fsm_lock);
    if (ret)
        return ret;
    return count;
}

static DEVICE_ATTR_ADMIN_RW(tinux_window);
static struct attribute *tinux_attrs[] = {
    &dev_attr_tinux_window.attr, NULL
};
static const struct attribute_group tinux_group = {
    .attrs = tinux_attrs,
};

static int tinux_test_init(struct mtk_ccci *md)
{
    struct device *dev = md->dev;
    const char *mode;

    if (!of_property_present(dev->of_node, "tinux,ram-window"))
        return 0;
    if (!of_machine_is_compatible("unihertz,titan2") ||
        !strstr(saved_command_line, " rdinit=/tinux-ram-test ") ||
        of_property_read_string(dev->of_node, "tinux,ram-window", &mode) ||
        strcmp(mode, md->md_domain ? "off" : "guard"))
        return -EINVAL;
    return devm_device_add_group(dev, &tinux_group);
}
