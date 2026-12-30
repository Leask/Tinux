/* The caller serializes state transitions. This model has no UFS backend. */
#ifndef TINUX_TEST_OWNER_H
#define TINUX_TEST_OWNER_H

#ifdef __KERNEL__
#include <linux/bug.h>
#include <linux/types.h>
#define owner_check(expr) WARN_ON(!(expr))
#else
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#define owner_check(expr) assert(expr)
#endif

enum operation { RELEASE = 0, HOLD = 1 };
enum stage { IDLE, ACQUIRING, PROTECTED, RELEASING, UNCERTAIN, STUCK };
enum result { IGNORE, REJECT, COMPLETE };

/*
 * Epoch is assigned before enqueue. Ticket is assigned by the single
 * owner on admission. Neither comes from a packet or an RPC slot ID.
 * The owner runs completion, reply and teardown in the same serial order.
 */
struct owner {
    uint64_t epoch, ticket;
    enum stage stage;
    bool closed, off;
    bool pm, blocked, scaled;
    unsigned int gets, puts, freezes, thaws;
};

static bool open_epoch(struct owner *o)
{
    if (!o->closed || !o->off || o->stage != IDLE || o->epoch == ~(uint64_t)0)
        return false;
    owner_check(!o->pm && !o->blocked && !o->scaled);
    o->epoch++;
    o->closed = o->off = false;
    return true;
}

static uint64_t admit(struct owner *o, uint64_t epoch, unsigned int op)
{
    if (o->closed || epoch != o->epoch || o->ticket == ~(uint64_t)0)
        return 0;
    if (op == HOLD && o->stage == IDLE)
        o->stage = ACQUIRING;
    else if (op == RELEASE && o->stage == PROTECTED)
        o->stage = RELEASING;
    else
        return 0;
    return ++o->ticket;
}

/* Treat the PM put as consuming its reference even on an error. */
static void unwind(struct owner *o)
{
    o->scaled = false;
    if (o->blocked) {
        o->blocked = false;
        o->thaws++;
    }
    if (o->pm) {
        o->pm = false;
        o->puts++;
    }
    o->stage = IDLE;
}

/*
 * Stop admission immediately. A timeout or exception alone does not
 * establish that calibration has ended. A worker with a pending ticket
 * owns its resources until its completion has been joined.
 */
static void close_epoch(struct owner *o, uint64_t epoch, bool confirmed_off)
{
    if (epoch != o->epoch)
        return;
    o->closed = true;
    o->off |= confirmed_off;
    if (o->off && (o->stage == PROTECTED || o->stage == UNCERTAIN))
        unwind(o);
}

/*
 * Worker result records resources already taken on the worker thread.
 * Only the owner publishes a reply and only to the still-open epoch.
 */
enum outcome {
    OK, PM_FAIL, DRAIN_FAIL, CLOCK_FAIL, SEND_UNKNOWN, UNBLOCK_FAIL, PUT_FAIL
};

static enum result finish(struct owner *o, uint64_t ticket, enum outcome how)
{
    if (!ticket || o->ticket != ticket ||
        (o->stage != ACQUIRING && o->stage != RELEASING))
        return IGNORE;

    if (o->stage == ACQUIRING) {
        /* Simulate resume_and_get. An error takes no reference. */
        owner_check(how != UNBLOCK_FAIL && how != PUT_FAIL);
        if (how == PM_FAIL)
            goto rejected;
        o->pm = true;
        o->gets++;
        o->blocked = true;
        o->freezes++;
        if (how == DRAIN_FAIL)
            goto rejected;
        o->scaled = true;
        if (how == CLOCK_FAIL || o->closed)
            goto rejected;
        o->stage = PROTECTED;
        if (how == SEND_UNKNOWN) {
            /* The peer may already be calibrating. Never grant a retry. */
            o->stage = UNCERTAIN;
            o->closed = true;
            return IGNORE;
        }
    } else {
        owner_check(how == OK || how == SEND_UNKNOWN ||
               how == UNBLOCK_FAIL || how == PUT_FAIL);
        /* A valid release means the peer says its calibration is done. */
        owner_check(o->pm && o->blocked && o->scaled);
        if (how == UNBLOCK_FAIL) {
            /* A modem shutdown alone cannot fix a failed UFS unblock. */
            o->stage = STUCK;
            o->closed = true;
            return IGNORE;
        }
        unwind(o);
        if (how != OK) {
            o->closed = true;
            return IGNORE;
        }
    }
    return o->closed ? IGNORE : COMPLETE;
rejected:
    unwind(o);
    return o->closed ? IGNORE : REJECT;
}

#undef owner_check
#endif
