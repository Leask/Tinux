// SPDX-License-Identifier: GPL-2.0-only
/* Included in the built-in CCCI FSM only for passive RAM trials. */
#include <linux/init.h>
#include <linux/sched.h>
#include <linux/sysfs.h>

extern int tinux_ufs_idle_window(int (*action)(void *), void *data);

/*
 * One pinned consumer in RAM. Observe for the full lifetime of the binding.
 * This notifier never grants a transition or calls PM from a PM callback.
 * The lab provider independently refuses to switch the MD domain.
 */
static atomic_t tinux_md_event = ATOMIC_INIT(0);

static int tinux_no_switch(struct notifier_block *nb, unsigned long event,
                           void *unused)
{
    atomic_set(&tinux_md_event, 1);
    return notifier_from_errno(-EPERM);
}

static struct notifier_block tinux_md_watch = {
    .notifier_call = tinux_no_switch,
};

static void tinux_unwatch(void *data)
{
    dev_pm_genpd_remove_notifier(data);
}

/* Called with the device pinned. OFF here is Linux's logical state. */
static bool tinux_md_quiet(struct device *dev, bool frozen)
{
    struct generic_pm_domain *pd;

    if (!dev->pm_domain || atomic_read(&tinux_md_event) ||
        !pm_runtime_status_suspended(dev) ||
        dev->power.disable_depth != (frozen ? 1 : 0) ||
        dev->power.runtime_error || atomic_read(&dev->power.usage_count) ||
        atomic_read(&dev->power.child_count))
        return false;
    pd = pd_to_genpd(dev->pm_domain);
    return !strcmp(pd->name, "md") && pd->flags & GENPD_FLAG_ACTIVE_WAKEUP &&
           READ_ONCE(pd->status) == GENPD_STATE_OFF &&
           READ_ONCE(pd->device_count) == 1 &&
           !atomic_read(&pd->sd_count) && list_empty(&pd->parent_links) &&
           list_empty(&pd->child_links);
}

/* Drain a pending resume before taking any storage locks. */
static int tinux_frozen_window(struct device *dev, int (*verify)(void *),
                               void *data)
{
    int ret = -EBUSY;

    if (!tinux_md_quiet(dev, false))
        return ret;
    pm_runtime_disable(dev);
    if (tinux_md_quiet(dev, true))
        ret = verify(data);
    if (!tinux_md_quiet(dev, true))
        ret = -EIO;
    pm_runtime_enable(dev);
    return tinux_md_quiet(dev, false) ? ret : -EIO;
}

/* One platform MD, one attempt, even on failure. Held under fsm_lock. */
static bool tinux_attempted;
static bool tinux_verified;

static int tinux_lk_ready(struct mtk_ccci *md)
{
    if (power_ctrl || mtk_ccci_rt_enabled() || md->hif_on ||
        md->state != MTK_CCCI_FSM_LK_OWNED ||
        md->md_domain_held || md->lk_modem_gone || !md->topckgen ||
        !device_may_wakeup(md->dev) || device_out_band_wakeup(md->dev))
        return -EPERM;
    return mtk_ccci_md_pwr_ack(md) == 1 ? 0 : -EIO;
}

static int tinux_guard_only(void *data)
{
    struct mtk_ccci *md = data;

    if (md->md_domain && !tinux_md_quiet(md->dev, true))
        return -EBUSY;
    return tinux_lk_ready(md);
}

static int tinux_check_storage(void *data)
{
    return tinux_ufs_idle_window(tinux_guard_only, data);
}

static ssize_t tinux_window_show(struct device *dev,
                                 struct device_attribute *attr, char *buf)
{
    struct mtk_ccci *md = dev_get_drvdata(dev);
    int ret = -EPERM;

    if (task_pid_nr(current) != 1 || !device_trylock(dev))
        return ret;
    if (mutex_trylock(&md->fsm_lock)) {
        if (tinux_verified && !tinux_lk_ready(md)) {
            if (!md->md_domain)
                ret = sysfs_emit(buf, "lk\n");
            else if (tinux_md_quiet(dev, false))
                ret = sysfs_emit(buf, "attached\n");
        }
        mutex_unlock(&md->fsm_lock);
    }
    device_unlock(dev);
    return ret;
}

static ssize_t tinux_window_store(struct device *dev,
                                  struct device_attribute *attr,
                                  const char *buf, size_t count)
{
    struct mtk_ccci *md = dev_get_drvdata(dev);
    int ret = -EPERM;

    if (task_pid_nr(current) != 1 || !device_trylock(dev))
        return ret;
    if (!mutex_trylock(&md->fsm_lock))
        goto out;
    if (!tinux_attempted && !tinux_lk_ready(md)) {
        tinux_attempted = true;
        if (md->md_domain && sysfs_streq(buf, "attach"))
            ret = tinux_frozen_window(dev, tinux_check_storage, md);
        if (!md->md_domain && sysfs_streq(buf, "guard"))
            ret = tinux_check_storage(md);
        tinux_verified = !ret;
    }
    mutex_unlock(&md->fsm_lock);
out:
    device_unlock(dev);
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
    int ret;

    if (!of_property_present(dev->of_node, "tinux,ram-window"))
        return 0;
    if (!of_machine_is_compatible("unihertz,titan2") ||
        !strstr(saved_command_line, " rdinit=/tinux-ram-test ") ||
        of_property_present(dev->of_node, "power-domains") ||
        of_property_read_string(dev->of_node, "tinux,ram-window", &mode) ||
        strcmp(mode, md->md_domain ? "attach" : "guard"))
        return -EINVAL;
    if (md->md_domain) {
        ret = dev_pm_genpd_add_notifier(dev, &tinux_md_watch);
        if (ret)
            return ret;
        ret = devm_add_action_or_reset(dev, tinux_unwatch, dev);
        if (ret)
            return ret;
    }
    return devm_device_add_group(dev, &tinux_group);
}
