// SPDX-License-Identifier: GPL-2.0-only
/* Diskless KUnit. Run the same negative gate used by the RAM lab. */
#include "ufs_join.h"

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
    KUNIT_EXPECT_TRUE(test, tinux_md_fields(&f->pd, true));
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

/*
 * Diskless only. Try to resume the sole Linux consumer from a separate
 * worker at a chosen boundary. Never wait inside a genpd notification.
 */
struct resume_attempt {
    struct work_struct work;
    struct device *dev;
    int result;
};

static void try_resume(struct work_struct *work)
{
    struct resume_attempt *a = container_of(work, struct resume_attempt, work);

    a->result = pm_runtime_resume_and_get(a->dev);
    if (a->result >= 0)
        pm_runtime_put_noidle(a->dev);
}

static int competing_get(struct device *dev)
{
    struct resume_attempt a = { .dev = dev, .result = -EINPROGRESS };

    INIT_WORK_ONSTACK(&a.work, try_resume);
    schedule_work(&a.work);
    flush_work(&a.work);
    destroy_work_on_stack(&a.work);
    return a.result;
}

struct shutdown_tail {
    struct fence_case c;
    struct owner storage;
    struct ufs_join join;
    struct mtk_ccci md;
    atomic_t veto;
};

/* Permit the owner's single shutdown. Keep the veto until after thaw. */
static int tail_event(struct notifier_block *nb, unsigned long event,
                      void *unused)
{
    struct fence_case *c = container_of(nb, struct fence_case, observer);
    struct shutdown_tail *t = container_of(c, struct shutdown_tail, c);

    if (current == c->owner &&
        ((!c->sequence && event == GENPD_NOTIFY_PRE_OFF) ||
         (c->sequence == GENPD_NOTIFY_PRE_OFF + 1 &&
          event == GENPD_NOTIFY_OFF)))
        return track_event(nb, event, unused);
    atomic_set(&t->veto, 1);
    return notifier_from_errno(-EPERM);
}

static bool tail_quiet(struct shutdown_tail *t)
{
    return !atomic_read(&t->veto) && t->c.sequence == OFF_OK &&
           !t->c.invalid && tinux_md_quiet(t->c.dev, true) &&
           confirmed(bank(t->md.scpsys), false);
}

/* Treat the mock register as independent of the write return code. */
static bool gates_confirmed(const struct shutdown_tail *t)
{
    return t->c.phase != TAIL_READ_ERROR &&
           (t->md.clock_value & TOPCKGEN_MD1_CLK_MASK) == TOPCKGEN_MD1_CLK_MASK;
}

/* Called from the diskless UFS fixture, outside genpd callbacks. */
static void during_resume(struct ufs_join *join, enum release_step step)
{
    struct shutdown_tail *t = container_of(join, struct shutdown_tail, join);
    struct device *dev = t->c.dev;
    enum path_kind phase = t->c.phase;

    KUNIT_EXPECT_EQ(t->c.test, (int)dev->power.disable_depth, 1);
    KUNIT_EXPECT_TRUE(t->c.test, t->storage.blocked);
    if ((step == SCALE_UNLOCKED && phase == TAIL_SCALE_GET) ||
        (step == QUEUES_RESUMED && phase == TAIL_QUEUES_GET) ||
        (step == SCAN_UNLOCKED && phase == TAIL_SCAN_GET) ||
        (step == PM_DROPPED && phase == TAIL_PM_GET))
        KUNIT_EXPECT_EQ(t->c.test, competing_get(dev), -EACCES);
    if (step == SCALE_UNLOCKED && phase == TAIL_SCALE_REF)
        pm_runtime_get_noresume(dev);
    if (step == QUEUES_RESUMED && phase == TAIL_QUEUE_GATE)
        t->md.clock_value &= ~BIT(8);
}

/* Simulated final calls and owner release under the runtime PM guard. */
static int finish_tail(void *data)
{
    struct shutdown_tail *t = data;
    struct device *dev = t->c.dev;
    struct fixture *f = bank(t->md.scpsys);
    enum path_kind phase = t->c.phase;
    struct arm_smccc_res res = {};
    int ret;

    if (phase == TAIL_BEFORE)
        KUNIT_EXPECT_EQ(t->c.test, competing_get(dev), -EACCES);
    if (!tail_quiet(t))
        return -EBUSY;
    mtk_ccci_sip(&t->md, CCCI_SIP_MD_FLIGHT_MODE_SET, 1, 0, &res);
    if (phase == TAIL_BETWEEN)
        KUNIT_EXPECT_EQ(t->c.test, competing_get(dev), -EACCES);
    if (res.a0 || !tail_quiet(t) || mtk_ccci_topckgen_md_clk(&t->md, false))
        return -EIO;
    if (phase == TAIL_GATE_LOW)
        t->md.clock_value &= ~BIT(8);
    if (phase == TAIL_GATE_HIGH)
        t->md.clock_value &= ~BIT(9);
    if (!gates_confirmed(t) || !tail_quiet(t))
        return -EIO;

    /* A fresh no-resume reference can still invalidate the last sample. */
    if (phase == TAIL_END)
        KUNIT_EXPECT_EQ(t->c.test, competing_get(dev), -EACCES);
    if (phase == TAIL_REF)
        pm_runtime_get_noresume(dev);
    if (phase == TAIL_EMI || phase == TAIL_LOST_EMI)
        f->read_fault = EMI_INCOMPLETE;
    if (phase == TAIL_GATE_LATE || phase == TAIL_LOST_GATE)
        t->md.clock_value &= ~BIT(8);
    if (!gates_confirmed(t) || !tail_quiet(t))
        return -EIO;
    ret = tinux_test_resume(t->c.test, &t->join);

    if (t->join.held)
        return -EIO;
    close_epoch(&t->storage, t->storage.epoch, true);
    if (ret)
        return ret;

    /* The storage thaw cannot be undone once published. */
    if (phase == TAIL_RELEASED_GET)
        KUNIT_EXPECT_EQ(t->c.test, competing_get(dev), -EACCES);
    if (phase == TAIL_RELEASED_REF)
        pm_runtime_get_noresume(dev);
    if (phase == TAIL_RELEASED_GATE)
        t->md.clock_value &= ~BIT(9);
    return gates_confirmed(t) && tail_quiet(t) ? 0 : -EIO;
}

static void test_tail(struct kunit *test, struct fixture *f,
                      struct device *dev, enum path_kind phase)
{
    struct shutdown_tail t = {
        .c = { .test = test, .dev = dev, .phase = phase, .owner = current,
               .observer.notifier_call = tail_event },
        .md = { .dev = dev, .scpsys = f->spm.base, .clock_value = BIT(15) },
        .storage = { .closed = true, .off = true },
        .veto = ATOMIC_INIT(0),
        .join = {
            .observe = during_resume,
            .fail_put = phase == TAIL_PUT_ERROR || phase == TAIL_LOST_PUT,
        },
    };
    struct owner *o = &t.storage;
    bool lost = phase >= TAIL_LOST;
    bool pass = phase == TAIL_CLEAN || phase == TAIL_BEFORE ||
                phase == TAIL_BETWEEN || phase == TAIL_END ||
                phase == TAIL_RELEASED_GET || phase == TAIL_SCALE_GET ||
                phase == TAIL_QUEUES_GET || phase == TAIL_SCAN_GET ||
                phase == TAIL_PM_GET || phase == TAIL_LOST;
    bool late = phase == TAIL_RELEASED_REF || phase == TAIL_RELEASED_GATE ||
                phase == TAIL_SCALE_REF || phase == TAIL_QUEUE_GATE ||
                phase == TAIL_PUT_ERROR || phase == TAIL_LOST_PUT;
    bool thawed = pass || late;
    bool extra = phase == TAIL_REF || phase == TAIL_RELEASED_REF ||
                 phase == TAIL_SCALE_REF;
    unsigned int commands;
    int ret;

    KUNIT_ASSERT_TRUE(test, open_epoch(o));
    KUNIT_ASSERT_EQ(test, pm_runtime_resume_and_get(dev), 0);

    if (phase == TAIL_CONTROL) {
        KUNIT_EXPECT_EQ(test, finish(o, admit(o, o->epoch, HOLD), OK), COMPLETE);
        close_epoch(o, o->epoch, false);
        /* A valid readback by itself cannot reserve the domain. */
        KUNIT_ASSERT_EQ(test, pm_runtime_put_sync(dev), 0);
        KUNIT_ASSERT_TRUE(test, confirmed(f, false));
        KUNIT_EXPECT_EQ(test, competing_get(dev), 0);
        KUNIT_EXPECT_TRUE(test, confirmed(f, true));
        KUNIT_EXPECT_TRUE(test, o->blocked && !o->thaws);
        return;
    }

    KUNIT_ASSERT_EQ(test, dev_pm_genpd_add_notifier(dev, &t.c.observer), 0);
    ret = tinux_test_rpc_hold(test, o, &t.join, lost);
    KUNIT_EXPECT_EQ(test, ret, lost ? -EIO : 0);
    if (!t.join.held) {
        dev_pm_genpd_remove_notifier(dev);
        pm_runtime_put_noidle(dev);
        KUNIT_FAIL(test, "fixture admission failed: %d", ret);
        return;
    }
    close_epoch(o, o->epoch, false);
    KUNIT_EXPECT_FALSE(test, admit(o, o->epoch, RELEASE));
    KUNIT_EXPECT_TRUE(test, o->blocked && o->scaled && o->pm && !o->thaws);
    ret = pm_runtime_put_sync(dev);
    commands = f->commands;
    KUNIT_EXPECT_EQ(test, ret, 0);
    KUNIT_EXPECT_EQ(test, t.c.sequence, OFF_OK);
    if (phase == TAIL_EARLY)
        KUNIT_EXPECT_EQ(test, competing_get(dev), -EPERM);
    if (phase == TAIL_FIRMWARE)
        f->during_stop = FLIGHT_ERROR;
    if (phase == TAIL_CLOCK)
        f->during_stop = GATE_ERROR;
    if (ret == 0 && !atomic_read(&t.veto) && t.c.sequence == OFF_OK)
        ret = tinux_frozen_window(dev, finish_tail, &t);
    else
        ret = -EIO;

    /* The single owner has not yet reopened admission. If the final
     * checks failed after release, never issue a second thaw or start.
     */
    tinux_test_dispose(test, &t.join, !thawed);
    if (ret && o->thaws) {
        o->stage = STUCK;
        o->off = false;
    }
    KUNIT_EXPECT_EQ(test, dev_pm_genpd_remove_notifier(dev), 0);
    KUNIT_EXPECT_EQ(test, atomic_read(&t.veto), phase == TAIL_EARLY);
    KUNIT_EXPECT_EQ(test, f->commands, commands);
    KUNIT_EXPECT_EQ(test, f->off_calls, 1);
    KUNIT_EXPECT_FALSE(test, f->ack || f->requested);
    KUNIT_EXPECT_TRUE(test, t.md.clock_value & BIT(15));
    KUNIT_EXPECT_EQ(test, t.md.firmware, phase != TAIL_EARLY);
    KUNIT_EXPECT_EQ(test, t.md.gates, phase != TAIL_EARLY &&
                    phase != TAIL_FIRMWARE);
    KUNIT_EXPECT_EQ(test, ret == 0, pass);
    KUNIT_EXPECT_EQ(test, o->stage, late ? STUCK : pass ? IDLE :
                    lost ? UNCERTAIN : PROTECTED);
    if (late)
        close_epoch(o, o->epoch, true); /* Replay a stale success. */
    KUNIT_EXPECT_EQ(test, o->puts, (unsigned int)thawed);
    KUNIT_EXPECT_EQ(test, o->thaws, (unsigned int)thawed);
    KUNIT_EXPECT_EQ(test, o->blocked, !thawed);
    KUNIT_EXPECT_EQ(test, o->scaled, !thawed);
    KUNIT_EXPECT_EQ(test, o->pm, !thawed);
    KUNIT_EXPECT_EQ(test, open_epoch(o), pass);
    KUNIT_EXPECT_TRUE(test, pm_runtime_enabled(dev));
    KUNIT_EXPECT_EQ(test, atomic_read(&dev->power.usage_count), (int)extra);
    if (extra)
        pm_runtime_put_noidle(dev);
    if (late) {
        KUNIT_EXPECT_EQ(test, o->stage, STUCK);
        KUNIT_EXPECT_FALSE(test, open_epoch(o));
    }
    if (pass) {
        /* Prove the successful path did not leave PM disabled. */
        KUNIT_EXPECT_EQ(test, competing_get(dev), 0);
        KUNIT_EXPECT_TRUE(test, confirmed(f, true));
    }
}

/* Only the checked translation unit exposes these synthetic callbacks. */
int tinux_boot_ack(struct device *dev)
{
    struct fixture *f = dev_get_drvdata(dev);
    struct mtk_ccci md = { .scpsys = f->spm.base };

    return mtk_ccci_md_pwr_ack(&md);
}

bool tinux_boot_verified(struct device *dev, bool on, bool queue_step)
{
    struct fixture *f = dev_get_drvdata(dev);

    if (queue_step && f->change_queue)
        f->status[2] = f->pd.data->bp_cfg[2].bus_prot_sta_mask;
    return f->off_calls == 1 && f->last_caller == task_pid_nr(current) &&
           atomic_read(&dev->power.usage_count) == (int)on &&
           confirmed(f, on);
}

static void first_start(struct kunit *test, struct fixture *f,
                        struct device *dev, enum handoff_case mode)
{
    if (mode == BOOT_EMI)
        f->during_stop = SET_EMI;
    if (mode == BOOT_ISO)
        f->during_stop = ISO_SET_LOST;
    if (mode == BOOT_READ)
        f->after_put = EMI_LATE_CHANGE;
    if (mode == BOOT_RESTART)
        f->during_stop = CLEAR_EMI;
    if (mode == BOOT_QUEUE)
        f->change_queue = true;
    dev_set_drvdata(dev, f);
    tinux_test_handoff(test, dev, mode);
    dev_set_drvdata(dev, NULL);
    KUNIT_EXPECT_EQ(test, f->off_calls, (int)(mode >= BOOT_EMI));
    KUNIT_EXPECT_EQ(test, atomic_read(&dev->power.usage_count), 0);
}
