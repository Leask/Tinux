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

/* Serlk maps LOW_POWER during probe. Only sample the two time counters
 * and the publication guards. Do not start HIF or use the SiP service.
 */
enum tinux_lp_state {
    LP_UNMAPPED,
    LP_BLANK,
    LP_GUARD,
    LP_SEQUENCE,
    LP_CHANGING,
    LP_OK,
};

static const char * const tinux_lp_names[] = {
    [LP_UNMAPPED] = "unmapped",
    [LP_BLANK] = "blank",
    [LP_GUARD] = "guard",
    [LP_SEQUENCE] = "sequence",
    [LP_CHANGING] = "changing",
    [LP_OK] = "ok",
};

struct tinux_lp_value {
    enum tinux_lp_state state;
    u32 count;
    u64 ticks;
    u64 usec;
};

static enum tinux_lp_state tinux_lp_read(void __iomem *base,
                                         struct tinux_lp_value *v)
{
    u64 head = readq(base);
    u64 tail = readq(base + 0x1f8);
    enum tinux_lp_state state;

    if (!head && !tail)
        state = LP_BLANK;
    else if (lower_32_bits(head) != 0x536c702e ||
             upper_32_bits(tail) != 0x536c702e)
        state = LP_GUARD;
    else if (upper_32_bits(head) != lower_32_bits(tail))
        state = LP_SEQUENCE;
    else {
        state = LP_OK;
        v->count = upper_32_bits(head);
        v->ticks = readq(base + 0x28);
        v->usec = readq(base + 0x38);
    }
    /* Recheck even invalid markers. Blank refers only to these two words. */
    if (readq(base + 0x1f8) != tail || readq(base) != head)
        return LP_CHANGING;
    return state;
}

static enum tinux_lp_state tinux_lp_sample(void __iomem *base,
                                           struct tinux_lp_value *v)
{
    struct tinux_lp_value again;
    enum tinux_lp_state state;

    if (!base)
        return LP_UNMAPPED;
    state = tinux_lp_read(base, v);
    if (state != LP_OK)
        return state;
    if (tinux_lp_read(base, &again) != LP_OK ||
        v->count != again.count || v->ticks != again.ticks ||
        v->usec != again.usec)
        return LP_CHANGING;
    return LP_OK;
}

struct tinux_lp_pair {
    struct tinux_lp_value before;
    struct tinux_lp_value after;
    struct mtk_ccci *owner;
    unsigned int samples;
    void __iomem *mapping;
};

static struct tinux_lp_pair tinux_lp;

/* One suspend pair only. Userspace is frozen around these PM callbacks.
 * Extra calls (including PM retries) invalidate the observation.
 */
void tinux_md_noirq(struct mtk_ccci *md, bool wake);
void tinux_md_noirq(struct mtk_ccci *md, bool wake)
{
    struct tinux_lp_pair *p = &tinux_lp;
    struct tinux_lp_value *v;
    void __iomem *base;

    if (md != READ_ONCE(p->owner))
        return;
    if (p->samples != (wake ? 1 : 0) || !tinux_verified ||
        !md->md_domain || md->state != MTK_CCCI_FSM_LK_OWNED ||
        md->md_domain_held || md->lk_modem_gone || md->hif_on ||
        power_ctrl || mtk_ccci_rt_enabled()) {
        p->samples = 3;
        return;
    }
    p->samples++;
    base = md->sleep.md_lp;
    if (!wake)
        p->mapping = base;
    else if (base && p->mapping && base != p->mapping) {
        p->samples = 3;
        return;
    }
    /* A bad entry record must not hide a first publication at wake. */
    v = wake ? &p->after : &p->before;
    v->state = tinux_lp_sample(base, v);
}

/* A completed update can straddle the AP interval. Do not infer residency
 * from a stale, torn, decreasing or implausibly long record.
 */
static ssize_t tinux_lp_report(const struct tinux_lp_pair *p, char *buf)
{
    const struct tinux_lp_value *b = &p->before;
    const struct tinux_lp_value *a = &p->after;
    u64 ticks, usec;

    if (p->samples != 2)
        return -EIO;
    if (b->state == LP_UNMAPPED && a->state == LP_UNMAPPED)
        return sysfs_emit(buf, "unmapped\n");
    if (b->state != LP_OK || a->state != LP_OK)
        return sysfs_emit(buf, "invalid before=%s after=%s\n",
                          tinux_lp_names[b->state], tinux_lp_names[a->state]);
    if (a->count == b->count && a->ticks == b->ticks && a->usec == b->usec)
        return sysfs_emit(buf, "unchanged\n");
    if (a->count <= b->count || a->ticks < b->ticks || a->usec < b->usec)
        return sysfs_emit(buf, "inconsistent\n");
    ticks = a->ticks - b->ticks;
    usec = a->usec - b->usec;
    if (ticks > 25 * 32768 || usec > 25000000)
        return sysfs_emit(buf, "out-of-window\n");
    return sysfs_emit(buf, "updated ticks=%llu md_us=%llu\n", ticks, usec);
}

static ssize_t tinux_lp_show(struct device *dev,
                             struct device_attribute *attr, char *buf)
{
    struct mtk_ccci *md = dev_get_drvdata(dev);

    if (task_pid_nr(current) != 1 || !md || md != READ_ONCE(tinux_lp.owner))
        return -EPERM;
    return tinux_lp_report(&tinux_lp, buf);
}

static DEVICE_ATTR(tinux_lp, 0400, tinux_lp_show, NULL);

extern int tinux_md_frozen(struct device *dev);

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
    if (md->md_domain && tinux_md_frozen(md->dev))
        return -EIO;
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
        if (tinux_verified && md->md_domain)
            WRITE_ONCE(tinux_lp.owner, md);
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
    &dev_attr_tinux_window.attr, &dev_attr_tinux_lp.attr, NULL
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
