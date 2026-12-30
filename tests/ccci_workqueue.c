/* KUnit only, two real queues, no drivers, RPC packets or block devices. */
#include <kunit/test.h>
#include <linux/completion.h>
#include <linux/jiffies.h>
#include <linux/mutex.h>
#include <linux/workqueue.h>

#include "ccci_owner.h"

struct trial {
    struct owner owner;
    struct mutex lock;
    struct work_struct worker, rx;
    struct completion started, proceed, drained;
    uint64_t ticket;
    enum result reply;
    bool timed_out, duplicate;
};

static void mock_storage(struct work_struct *work)
{
    struct trial *t = container_of(work, struct trial, worker);

    /* Never wait for RX while holding the owner mutex. */
    complete(&t->started);
    t->timed_out = !wait_for_completion_timeout(&t->proceed,
                                               msecs_to_jiffies(1000));
    mutex_lock(&t->lock);
    if (t->timed_out)
        close_epoch(&t->owner, t->owner.epoch, false);
    t->reply = finish(&t->owner, t->ticket, OK);
    mutex_unlock(&t->lock);
}

static void mock_rx(struct work_struct *work)
{
    struct trial *t = container_of(work, struct trial, rx);

    mutex_lock(&t->lock);
    t->duplicate = !!admit(&t->owner, t->owner.epoch, HOLD);
    mutex_unlock(&t->lock);
    complete(&t->drained);
}

enum scenario { NORMAL, POWER_OFF, DEADLINE, LATE_RELEASE };

static void run_trial(struct kunit *test, enum scenario scenario)
{
    struct trial t = { .owner = { .off = true, .closed = true } };
    struct workqueue_struct *rxq, *storage;
    bool progress;

    mutex_init(&t.lock);
    init_completion(&t.started);
    init_completion(&t.proceed);
    init_completion(&t.drained);
    INIT_WORK(&t.worker, mock_storage);
    INIT_WORK(&t.rx, mock_rx);
    KUNIT_ASSERT_TRUE(test, open_epoch(&t.owner));
    t.ticket = admit(&t.owner, t.owner.epoch, HOLD);
    if (scenario == LATE_RELEASE) {
        KUNIT_ASSERT_EQ(test, finish(&t.owner, t.ticket, OK), COMPLETE);
        t.ticket = admit(&t.owner, t.owner.epoch, RELEASE);
    }
    KUNIT_ASSERT_NE(test, t.ticket, 0);
    rxq = alloc_ordered_workqueue("test_ccci_rx", 0);
    KUNIT_ASSERT_NOT_NULL(test, rxq);
    storage = alloc_ordered_workqueue("test_ccci_storage", 0);
    if (!storage) {
        destroy_workqueue(rxq);
        KUNIT_FAIL(test, "storage queue unavailable");
        return;
    }

    queue_work(storage, &t.worker);
    KUNIT_EXPECT_TRUE(test, wait_for_completion_timeout(&t.started, HZ));
    queue_work(rxq, &t.rx);
    progress = wait_for_completion_timeout(&t.drained, msecs_to_jiffies(500));
    KUNIT_EXPECT_TRUE(test, progress);
    cancel_work_sync(&t.rx);
    KUNIT_EXPECT_FALSE(test, t.duplicate);

    if (scenario == POWER_OFF || scenario == LATE_RELEASE) {
        mutex_lock(&t.lock);
        close_epoch(&t.owner, t.owner.epoch, true);
        KUNIT_EXPECT_FALSE(test, open_epoch(&t.owner));
        mutex_unlock(&t.lock);
    }
    if (scenario != DEADLINE)
        complete(&t.proceed);
    flush_work(&t.worker);
    destroy_workqueue(rxq);
    destroy_workqueue(storage);

    KUNIT_EXPECT_EQ(test, t.timed_out, scenario == DEADLINE);
    KUNIT_EXPECT_EQ(test, t.reply, scenario == NORMAL ? COMPLETE : IGNORE);
    if (scenario == NORMAL)
        KUNIT_EXPECT_TRUE(test, t.owner.blocked);
    close_epoch(&t.owner, t.owner.epoch, true);
    KUNIT_EXPECT_EQ(test, t.owner.stage, IDLE);
    KUNIT_EXPECT_EQ(test, t.owner.puts, 1);
    KUNIT_EXPECT_EQ(test, t.owner.gets, t.owner.puts);
    KUNIT_EXPECT_EQ(test, t.owner.freezes, t.owner.thaws);
    KUNIT_EXPECT_TRUE(test, open_epoch(&t.owner));
    KUNIT_EXPECT_EQ(test, finish(&t.owner, t.ticket, OK), IGNORE);
    KUNIT_EXPECT_EQ(test, t.owner.stage, IDLE);
}

static void independent_rx(struct kunit *test)
{
    run_trial(test, NORMAL);
}

static void close_during_hold(struct kunit *test)
{
    run_trial(test, POWER_OFF);
}

static void expired_wait(struct kunit *test)
{
    run_trial(test, DEADLINE);
}

static void close_during_release(struct kunit *test)
{
    run_trial(test, LATE_RELEASE);
}

static struct kunit_case cases[] = {
    KUNIT_CASE(independent_rx),
    KUNIT_CASE(close_during_hold),
    KUNIT_CASE(expired_wait),
    KUNIT_CASE(close_during_release),
    {}
};

static struct kunit_suite suite = {
    .name = "tinux-ccci-owner",
    .test_cases = cases,
};

kunit_test_suite(suite);
