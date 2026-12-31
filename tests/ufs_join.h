/* SPDX-License-Identifier: GPL-2.0-only */
/* Shared only by the built-in, diskless KUnit translation units. */
#ifndef TINUX_UFS_JOIN_H
#define TINUX_UFS_JOIN_H

enum release_step {
    SCALE_UNLOCKED = 1, QUEUES_RESUMED, SCAN_UNLOCKED, PM_DROPPED
};

struct ufs_join {
    void (*observe)(struct ufs_join *join, enum release_step step);
    struct task_struct *owner;
    enum release_step step;
    bool held, fail_put;
};

struct owner;
int tinux_test_rpc_hold(struct kunit *test, struct owner *owner,
                        struct ufs_join *join, bool lose_reply);
int tinux_test_pause(struct kunit *test, struct ufs_join *join);
int tinux_test_resume(struct kunit *test, struct ufs_join *join);
void tinux_test_dispose(struct kunit *test, struct ufs_join *join, bool held);

#endif
