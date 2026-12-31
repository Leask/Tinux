// SPDX-License-Identifier: GPL-2.0-only
/* Diskless KUnit. Run the same negative gate used by the RAM lab. */
/* TINUX_PASSIVE_GATE */

/* Each nibble is a notification plus one so no event is lost at zero. */
#define EVENTS(a, b) (((GENPD_NOTIFY_##a + 1) << 4) | (GENPD_NOTIFY_##b + 1))
#define OFF_OK EVENTS(PRE_OFF, OFF)
#define OFF_ROLLBACK EVENTS(PRE_OFF, ON)
#define ON_OK EVENTS(PRE_ON, ON)
#define ON_ROLLBACK EVENTS(PRE_ON, OFF)

struct fence_case {
    struct kunit *test;
    struct device *dev;
    enum path_kind phase;
    unsigned int checks;
    struct notifier_block observer;
    struct task_struct *owner;
    /* genpd orders the events. Only the initiating task can qualify. */
    unsigned int sequence;
    bool invalid;
};

static int track_event(struct notifier_block *nb, unsigned long event,
                       void *unused)
{
    struct fence_case *c = container_of(nb, struct fence_case, observer);

    if (current != c->owner || c->sequence > 0xfff ||
        event > GENPD_NOTIFY_ON)
        c->invalid = true;
    else
        c->sequence = (c->sequence << 4) | (event + 1);
    return NOTIFY_OK;
}

static int inside_freeze(void *data)
{
    struct fence_case *c = data;
    struct device *dev = c->dev;
    int ret;

    c->checks++;
    if (!tinux_md_quiet(dev, true))
        return -EINVAL;
    if (c->phase == PASSIVE_GET || c->phase == TRACK_OFF) {
        ret = pm_runtime_resume_and_get(dev);
        KUNIT_EXPECT_EQ(c->test, ret, -EACCES);
        if (ret >= 0) {
            pm_runtime_put_noidle(dev);
            return -EIO;
        }
    }
    if (c->phase == PASSIVE_NORESUME)
        pm_runtime_get_noresume(dev);
    if (c->phase == PASSIVE_CORRUPT)
        return -ETIMEDOUT;
    return 0;
}

static void passive_trial(struct kunit *test, struct fixture *f,
                          struct device *dev, enum path_kind phase)
{
    struct fence_case c = { .test = test, .dev = dev, .phase = phase };
    struct generic_pm_domain *pd = &f->pd.genpd;
    const struct dev_pm_ops *ops = &dev->pm_domain->ops;
    int ret;

    atomic_set(&tinux_md_event, 0);
    KUNIT_ASSERT_EQ(test, dev_pm_genpd_add_notifier(dev, &tinux_md_watch), 0);
    if (phase == PASSIVE_DENIED) {
        ret = pm_runtime_resume_and_get(dev);
        KUNIT_EXPECT_LT(test, ret, 0);
        if (ret >= 0)
            pm_runtime_put_noidle(dev);
        KUNIT_EXPECT_EQ(test, atomic_read(&tinux_md_event), 1);
    }
    if (phase == PASSIVE_MISSING)
        pd->flags &= ~GENPD_FLAG_ACTIVE_WAKEUP;
    if (phase == PASSIVE_SHARED)
        pd->device_count++;
    ret = tinux_frozen_window(dev, inside_freeze, &c);
    if (phase == PASSIVE_NORESUME) {
        KUNIT_EXPECT_EQ(test, ret, -EIO);
        KUNIT_EXPECT_EQ(test, atomic_read(&dev->power.usage_count), 1);
        pm_runtime_put_noidle(dev);
    } else if (phase == PASSIVE_DENIED || phase == PASSIVE_SHARED ||
               phase == PASSIVE_MISSING) {
        KUNIT_EXPECT_EQ(test, ret, -EBUSY);
        KUNIT_EXPECT_EQ(test, c.checks, 0);
    } else {
        KUNIT_EXPECT_EQ(test, ret, phase == PASSIVE_CORRUPT ? -ETIMEDOUT : 0);
        KUNIT_EXPECT_EQ(test, c.checks, 1);
    }
    if (phase == PASSIVE_SHARED)
        pd->device_count--;
    if (phase == PASSIVE_WAKE) {
        device_set_wakeup_path(dev);
        KUNIT_EXPECT_EQ(test, ops->suspend_noirq(dev), 0);
        KUNIT_EXPECT_EQ(test, ops->resume_noirq(dev), 0);
        KUNIT_EXPECT_TRUE(test, tinux_md_quiet(dev, false));
    }
    KUNIT_EXPECT_TRUE(test, pm_runtime_enabled(dev));
    KUNIT_EXPECT_EQ(test, atomic_read(&dev->power.usage_count), 0);
    KUNIT_EXPECT_EQ(test, f->commands, 0);
    KUNIT_EXPECT_EQ(test, f->off_calls, 0);
    KUNIT_EXPECT_EQ(test, f->trace, 0);
    KUNIT_EXPECT_EQ(test, pd->status, GENPD_STATE_OFF);
    KUNIT_EXPECT_TRUE(test, matches_power(f, true));
    tinux_unwatch(dev);
    KUNIT_EXPECT_EQ(test, dev_pm_genpd_remove_notifier(dev), -ENODEV);
    atomic_set(&tinux_md_event, 0);
}

/*
 * Separate, diskless-only observer. A failed PRE_ON can also end in
 * OFF. Install before the synchronous call and remove before freeing c.
 */
static void observe_transition(struct kunit *test, struct fixture *f,
                               struct device *dev, enum path_kind phase)
{
    struct fence_case c = {
        .test = test, .dev = dev, .phase = phase, .owner = current,
        .observer.notifier_call = track_event,
    };
    struct owner o = { .closed = true, .off = true };
    bool extra = phase == TRACK_MISSED;
    bool reactivated = phase == TRACK_RESTART;
    bool success = phase == TRACK_OFF;
    int ret;

    KUNIT_ASSERT_TRUE(test, open_epoch(&o));
    KUNIT_ASSERT_EQ(test, finish(&o, admit(&o, o.epoch, HOLD), OK), COMPLETE);
    close_epoch(&o, o.epoch, false);
    if (phase != TRACK_LOST_ON)
        KUNIT_ASSERT_EQ(test, pm_runtime_resume_and_get(dev), 0);
    KUNIT_ASSERT_EQ(test, dev_pm_genpd_add_notifier(dev, &c.observer), 0);
    if (phase == TRACK_LOST_ON) {
        f->fault = ACK_ON;
        f->ack = false;
        ret = pm_runtime_resume_and_get(dev);
        KUNIT_EXPECT_LT(test, ret, 0);
        if (ret >= 0)
            pm_runtime_put_noidle(dev);
    } else {
        if (extra)
            pm_runtime_get_noresume(dev);
        if (phase == TRACK_FAIL)
            f->fault = SET_EMI;
        ret = pm_runtime_put_sync(dev);
        KUNIT_EXPECT_GE(test, ret, 0);
        if (reactivated) {
            int rc = pm_runtime_resume_and_get(dev);

            KUNIT_EXPECT_EQ(test, rc, 0);
            if (!rc)
                pm_runtime_put_noidle(dev);
        }
    }
    if (ret >= 0 && !c.invalid && c.sequence == OFF_OK)
        ret = tinux_frozen_window(dev, inside_freeze, &c);
    else
        ret = -EIO;
    KUNIT_EXPECT_EQ(test, dev_pm_genpd_remove_notifier(dev), 0);
    KUNIT_EXPECT_FALSE(test, c.invalid);
    KUNIT_EXPECT_EQ(test, c.sequence,
                    extra ? 0 :
                    reactivated ? ((OFF_OK << 8) | ON_OK) :
                    phase == TRACK_LOST_ON ? ON_ROLLBACK :
                    phase == TRACK_FAIL ? OFF_ROLLBACK : OFF_OK);
    KUNIT_EXPECT_EQ(test, c.checks, (unsigned int)success);
    close_epoch(&o, o.epoch, !ret && !c.invalid &&
                c.sequence == OFF_OK && confirmed(f, false));
    KUNIT_EXPECT_EQ(test, o.puts, (unsigned int)success);
    KUNIT_EXPECT_EQ(test, o.thaws, (unsigned int)success);
    KUNIT_EXPECT_EQ(test, o.blocked, !success);
    KUNIT_EXPECT_EQ(test, open_epoch(&o), success);
    KUNIT_EXPECT_EQ(test, atomic_read(&dev->power.usage_count), (int)extra);
    if (extra)
        pm_runtime_put_noidle(dev);
}
