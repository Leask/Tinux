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

/* Cases from BOOT_QUEUE onwards reach storage release. */
enum handoff_case {
    BOOT_CONTROL, BOOT_UNSUPPORTED, BOOT_DATA, BOOT_SHORT, BOOT_MAP,
    BOOT_CCB_MISSING, BOOT_CCB_SHORT, BOOT_CCB_ALIGN, BOOT_CCB_MAP,
    BOOT_CCB_STALE, BOOT_CCB_CLEANUP,
    BOOT_DHL_MISSING, BOOT_DHL_SHORT, BOOT_DHL_ALIGN, BOOT_DHL_SPLIT,
    BOOT_EMI, BOOT_ISO, BOOT_READ, BOOT_BUSY, BOOT_INFLIGHT,
    BOOT_LATE, BOOT_CCB,
    BOOT_AFTER_CCB, BOOT_REVOKED,
    BOOT_RESTART, BOOT_PRE_RESET, BOOT_IRQ, BOOT_RACE,
    BOOT_QUEUE,
    BOOT_PUT, BOOT_CLOCK_REPLY, BOOT_NORMAL, BOOT_SAMPLE_ONLY, BOOT_EXCLUSIVE
};

struct device;
int tinux_boot_ack(struct device *dev);
bool tinux_boot_verified(struct device *dev, bool on, bool queue_step);
void tinux_test_handoff(struct kunit *test, struct device *dev,
                        enum handoff_case mode);

struct owner;
int tinux_test_rpc_hold(struct kunit *test, struct owner *owner,
                        struct ufs_join *join, bool lose_reply);
int tinux_test_pause(struct kunit *test, struct ufs_join *join);
int tinux_test_resume(struct kunit *test, struct ufs_join *join);
void tinux_test_dispose(struct kunit *test, struct ufs_join *join, bool held);

#endif
