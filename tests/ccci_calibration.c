/* Offline contract for one serialized calibration owner. No device I/O. */
#include <stdio.h>

#include "ccci_owner.h"

static struct owner fresh(void)
{
    struct owner o = { .off = true, .closed = true };

    assert(open_epoch(&o));
    return o;
}

static void balanced(const struct owner *o)
{
    assert(o->stage == IDLE && !o->pm && !o->blocked && !o->scaled);
    assert(o->gets == o->puts && o->freezes == o->thaws);
}

static void partial_hold(enum outcome failure)
{
    struct owner o = fresh();
    uint64_t ticket = admit(&o, o.epoch, HOLD);

    assert(ticket && finish(&o, ticket, failure) == REJECT);
    assert(finish(&o, ticket, OK) == IGNORE);
    assert(o.gets == (failure != PM_FAIL));
    balanced(&o);
}

/* Permute deadline, power-off notification and a late worker result. */
static void crossing(bool release, bool off_before_join, enum outcome how)
{
    struct owner o = fresh();
    uint64_t old = o.epoch;
    uint64_t ticket = admit(&o, old, HOLD);

    if (release) {
        assert(finish(&o, ticket, OK) == COMPLETE);
        ticket = admit(&o, old, RELEASE);
    }
    assert(ticket);
    close_epoch(&o, old, off_before_join);
    assert(!admit(&o, old, HOLD) && !open_epoch(&o));
    assert(finish(&o, ticket, how) == IGNORE);
    balanced(&o);
    if (!off_before_join) {
        assert(!open_epoch(&o));
        close_epoch(&o, old, true);
    }

    assert(open_epoch(&o));
    assert(!admit(&o, old, HOLD));
    uint64_t next = admit(&o, o.epoch, HOLD);
    assert(next && next != ticket);
    assert(finish(&o, ticket, OK) == IGNORE);
    assert(finish(&o, next, OK) == COMPLETE);
    close_epoch(&o, old, true);
    assert(!admit(&o, old, RELEASE));
    assert(o.stage == PROTECTED && o.pm && o.blocked && o.scaled);
    close_epoch(&o, o.epoch, false);
    assert(o.blocked && !admit(&o, o.epoch, RELEASE));
    close_epoch(&o, o.epoch, true);
    close_epoch(&o, o.epoch, true);
    balanced(&o);
}

static void release_error(enum outcome how)
{
    struct owner o = fresh();
    uint64_t hold = admit(&o, o.epoch, HOLD);

    assert(finish(&o, hold, OK) == COMPLETE);
    uint64_t release = admit(&o, o.epoch, RELEASE);
    assert(release && finish(&o, release, how) == IGNORE);
    assert(o.closed && !open_epoch(&o));
    assert(!admit(&o, o.epoch, HOLD));
    assert(finish(&o, release, OK) == IGNORE);
    assert(o.blocked == (how == UNBLOCK_FAIL));
    close_epoch(&o, o.epoch, true);
    if (how == UNBLOCK_FAIL) {
        assert(o.stage == STUCK && o.blocked && o.pm && !o.puts);
        assert(!open_epoch(&o));
        return;
    }
    balanced(&o);
    assert(o.puts == 1);
}

int main(void)
{
    struct owner o = fresh();
    uint64_t epoch = o.epoch;

    assert(!admit(&o, epoch, 2) && !admit(&o, epoch, RELEASE));
    uint64_t ticket = admit(&o, epoch, HOLD);
    assert(ticket && !admit(&o, epoch, HOLD) && !admit(&o, epoch, RELEASE));
    assert(finish(&o, ticket, OK) == COMPLETE);
    assert(o.pm && o.blocked && o.scaled && !admit(&o, epoch, HOLD));
    assert(finish(&o, ticket, OK) == IGNORE);
    ticket = admit(&o, epoch, RELEASE);
    assert(ticket && !admit(&o, epoch, RELEASE));
    assert(finish(&o, ticket, OK) == COMPLETE);
    balanced(&o);

    ticket = admit(&o, epoch, HOLD);
    assert(finish(&o, ticket, SEND_UNKNOWN) == IGNORE);
    assert(!admit(&o, epoch, HOLD) && !admit(&o, epoch, RELEASE));
    close_epoch(&o, epoch, false);
    assert(o.stage == UNCERTAIN && o.blocked && !open_epoch(&o));
    close_epoch(&o, epoch, true);
    balanced(&o);

    for (enum outcome how = PM_FAIL; how <= CLOCK_FAIL; how++)
        partial_hold(how);
    for (enum outcome how = OK; how <= SEND_UNKNOWN; how++) {
        crossing(false, false, how);
        crossing(false, true, how);
    }
    crossing(true, false, OK);
    crossing(true, true, OK);
    crossing(true, false, SEND_UNKNOWN);
    crossing(true, true, PUT_FAIL);
    release_error(UNBLOCK_FAIL);
    release_error(PUT_FAIL);
    release_error(SEND_UNKNOWN);
    o.epoch = UINT64_MAX;
    assert(!open_epoch(&o));
    o.epoch = 1;
    assert(open_epoch(&o));
    o.ticket = UINT64_MAX;
    assert(!admit(&o, o.epoch, HOLD));
    puts("Calibration owner contract passed.");
    return 0;
}
