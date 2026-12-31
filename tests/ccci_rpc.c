// SPDX-License-Identifier: GPL-2.0-only
/* Diskless, serialized 0x4017 transport. No actual cdev, modem or UFS. */
#include <kunit/test.h>
#include <linux/completion.h>
#include <linux/kthread.h>
#include <linux/skbuff.h>
#include <linux/unaligned.h>
#include "ccci_owner.h"
#include "ufs_join.h"

#if !IS_ENABLED(CONFIG_KUNIT) || !IS_ENABLED(CONFIG_NET) || \
    IS_ENABLED(CONFIG_SCSI_UFSHCD) || IS_ENABLED(CONFIG_ARCH_MEDIATEK) || \
    IS_ENABLED(CONFIG_MTK_CCCI)
#error "Diskless RPC fixture only"
#endif

/* TINUX_RPC_DEFS */

#define CALIBRATE 0x4017

struct mtk_ccci {
    struct kunit *test;
    struct owner *owner;
    struct ufs_join *join;
    struct sk_buff *tx;
    bool fail_tx;
};

struct recovery {
    struct mtk_ccci *md;
    struct ufs_join join;
    unsigned int checkpoints;
};

static void observe(struct ufs_join *join, enum release_step step)
{
    struct recovery *rec = container_of(join, struct recovery, join);
    struct mtk_ccci *md = rec->md;

    KUNIT_EXPECT_EQ(md->test, md->owner->stage, RELEASING);
    KUNIT_EXPECT_PTR_EQ(md->test, md->tx, NULL);
    KUNIT_EXPECT_EQ(md->test, ++rec->checkpoints, step);
}

static int mtk_ccci_send_skb(struct mtk_ccci *md, int queue,
                             struct sk_buff *skb)
{
    KUNIT_EXPECT_EQ(md->test, queue, MTK_CCCI_Q_RPC);
    KUNIT_EXPECT_PTR_EQ(md->test, md->tx, NULL);
    if (md->fail_tx)
        return -EIO;
    md->tx = skb;
    return 0;
}

#define mtk_ccci_alloc_skb alloc_skb
/* TINUX_RPC_SEND */
#undef mtk_ccci_alloc_skb

/* Use a private linear skb after RX dispatch. Neither the slot nor the
 * transport sequence authorizes a request for a later modem boot.
 */
static int decode(struct sk_buff *skb, struct mtk_ccci_header *out)
{
    struct mtk_ccci_rpc_arg arg[RPC_MAX_ARGS];
    struct mtk_ccci_header hdr;
    u32 num, off, i, op;

    if (skb_is_nonlinear(skb) || skb->len < RPC_HDR_LEN)
        goto bad;
    op = get_unaligned_le32(skb->data + sizeof(hdr));
    if (mtk_ccci_rpc_for_userspace(op) || op != CALIBRATE)
        goto bad;
/* TINUX_RPC_WALK */
    if (num != 1 || arg[0].len != 4 || off != skb->len ||
        le32_to_cpu(hdr.data[1]) != skb->len ||
        (le32_to_cpu(hdr.status) & MTK_CCCI_H_CHANNEL) != MTK_CCCI_CH_RPC_RX)
        goto bad;
    op = get_unaligned_le32(arg[0].buf);
    if (op > HOLD)
        goto bad;
    *out = hdr;
    return op;
bad:
    return -EINVAL;
}

/* This thread owns both edges of the UFS pause. No timeouts or automatic
 * completion. An ambiguous success reply must close the generation.
 */
static int dispatch(struct mtk_ccci *md, struct sk_buff *skb, u64 epoch)
{
    struct owner *o = md->owner;
    struct mtk_ccci_rpc_reply reply = {};
    struct mtk_ccci_header hdr;
    u64 ticket;
    int tx, ret, op = decode(skb, &hdr);

    if (op < 0)
        return op;
    if (o->closed || o->epoch != epoch)
        return -ESTALE;
    ticket = admit(o, epoch, op);
    if (!ticket)
        return -EBUSY;

    ret = op == HOLD ? tinux_test_pause(md->test, md->join) :
                       tinux_test_resume(md->test, md->join);
    if (ret) {
        if (op == RELEASE) {
            finish(o, ticket, md->join->held ? UNBLOCK_FAIL : PUT_FAIL);
            return ret;
        }
        finish(o, ticket, PM_FAIL);
        close_epoch(o, epoch, false);
        return ret;
    }
    /* Two distinct little-endian scalar arguments per Android. */
    rpc_reply_u32(&reply, 0);
    rpc_reply_u32(&reply, ret);
    tx = mtk_ccci_rpc_send(md, &hdr, CALIBRATE, &reply);
    KUNIT_EXPECT_EQ(md->test, finish(o, ticket, tx ? SEND_UNKNOWN : OK),
                    tx ? IGNORE : COMPLETE);
    return tx;
}

static struct sk_buff *packet(u32 op)
{
    struct sk_buff *skb = alloc_skb(RPC_MAX_BUF + 1, GFP_KERNEL);
    u8 *p;

    if (!skb)
        return NULL;
    p = skb_put_zero(skb, 32);
    put_unaligned_le32(42, p);
    put_unaligned_le32(32, p + 4);
    put_unaligned_le32(0x80010000 | MTK_CCCI_CH_RPC_RX, p + 8);
    put_unaligned_le32(1, p + 12);
    put_unaligned_le32(CALIBRATE, p + 16);
    put_unaligned_le32(1, p + 20);
    put_unaligned_le32(4, p + 24);
    put_unaligned_le32(op, p + 28);
    return skb;
}

static void reply_check(struct mtk_ccci *md)
{
    const u32 words[] = { 42, 40, MTK_CCCI_CH_RPC_TX, 1, RPC_RESP | CALIBRATE,
                          2, 4, 0, 4, 0 };
    struct sk_buff *skb = md->tx;
    unsigned int i;

    KUNIT_EXPECT_NOT_NULL(md->test, skb);
    if (!skb)
        return;
    KUNIT_EXPECT_EQ(md->test, skb->len, sizeof(words));
    if (skb->len == sizeof(words))
        for (i = 0; i < ARRAY_SIZE(words); i++)
            KUNIT_EXPECT_EQ(md->test, get_unaligned_le32(skb->data + i * 4),
                            words[i]);
    consume_skb(skb);
    md->tx = NULL;
}

/* Hand an actual held fixture to the checked MD shutdown path. Only the
 * same KUnit thread may thaw it. An unconfirmed reply closes admission
 * immediately and never implies that the peer is finished.
 */
int tinux_test_rpc_hold(struct kunit *test, struct owner *owner,
                        struct ufs_join *join, bool lose_reply)
{
    struct mtk_ccci md = {
        .test = test, .owner = owner, .join = join, .fail_tx = lose_reply,
    };
    struct sk_buff *skb = packet(HOLD);
    int ret;

    if (!skb)
        return -ENOMEM;
    ret = dispatch(&md, skb, owner->epoch);
    consume_skb(skb);
    if (lose_reply) {
        KUNIT_EXPECT_PTR_EQ(test, md.tx, NULL);
        KUNIT_EXPECT_EQ(test, ret, -EIO);
        KUNIT_EXPECT_EQ(test, owner->stage, UNCERTAIN);
        KUNIT_EXPECT_TRUE(test, owner->closed);
    } else if (!ret) {
        reply_check(&md);
        KUNIT_EXPECT_EQ(test, owner->stage, PROTECTED);
    }
    kfree_skb(md.tx);
    return ret;
}

enum mode { PAIR, LOST_HOLD, LOST_RELEASE, STORAGE_ERROR };

static void exercise(struct kunit *test, enum mode mode)
{
    struct owner owner = { .closed = true, .off = true };
    struct owner *o = &owner;
    struct recovery rec = {
        .join = { .observe = observe, .fail_put = mode == STORAGE_ERROR },
    };
    struct mtk_ccci md = { .test = test, .owner = o, .join = &rec.join };
    struct sk_buff *skb = packet(HOLD);
    int ret;

    KUNIT_ASSERT_NOT_NULL(test, skb);
    rec.md = &md;
    KUNIT_EXPECT_TRUE(test, open_epoch(o));
    KUNIT_EXPECT_EQ(test, dispatch(&md, skb, o->epoch - 1), -ESTALE);
    KUNIT_EXPECT_EQ(test, o->ticket, 0);
    md.fail_tx = mode == LOST_HOLD;
    ret = dispatch(&md, skb, o->epoch);
    KUNIT_EXPECT_EQ(test, ret, mode == LOST_HOLD ? -EIO : 0);
    KUNIT_EXPECT_TRUE(test, rec.join.held && o->pm && o->blocked && o->scaled);
    if (!rec.join.owner)
        goto out;
    if (mode == LOST_HOLD) {
        KUNIT_EXPECT_EQ(test, o->stage, UNCERTAIN);
        KUNIT_EXPECT_PTR_EQ(test, md.tx, NULL);
        KUNIT_EXPECT_EQ(test, dispatch(&md, skb, o->epoch), -ESTALE);
        KUNIT_EXPECT_EQ(test, rec.checkpoints, 0);
    } else {
        reply_check(&md);
        KUNIT_EXPECT_EQ(test, dispatch(&md, skb, o->epoch), -EBUSY);
        put_unaligned_le32(RELEASE, skb->data + 28);
        md.fail_tx = mode == LOST_RELEASE;
        ret = dispatch(&md, skb, o->epoch);
        KUNIT_EXPECT_EQ(test, ret, mode == PAIR ? 0 : -EIO);
        KUNIT_EXPECT_EQ(test, rec.checkpoints, 4);
        if (mode == PAIR)
            reply_check(&md);
        KUNIT_EXPECT_PTR_EQ(test, md.tx, NULL);
        KUNIT_EXPECT_EQ(test, dispatch(&md, skb, o->epoch),
                        mode == PAIR ? -EBUSY : -ESTALE);
        KUNIT_EXPECT_EQ(test, tinux_test_resume(test, &rec.join), -EALREADY);
        KUNIT_EXPECT_EQ(test, o->puts, 1);
    }
    KUNIT_EXPECT_EQ(test, o->closed, mode != PAIR);
    tinux_test_dispose(test, &rec.join, mode == LOST_HOLD);
out:
    kfree_skb(md.tx);
    kfree_skb(skb);
}

/* A single task must retain scan_mutex and the scaling writer across
 * independent RX calls. One producer, one request in flight. Stop joins
 * the owner before the test returns, even if the peer lost the reply.
 */
struct inbox {
    struct mtk_ccci *md;
    wait_queue_head_t incoming;
    struct completion done;
    struct sk_buff *request;
    u64 epoch;
    int result;
    bool lost;
};

static int own_requests(void *data)
{
    struct inbox *box = data;
    struct mtk_ccci *md = box->md;
    struct sk_buff *skb;

    for (;;) {
        wait_event(box->incoming, smp_load_acquire(&box->request) ||
                   kthread_should_stop());
        if (kthread_should_stop())
            break;
        skb = smp_load_acquire(&box->request);
        box->result = dispatch(md, skb, box->epoch);
        consume_skb(skb);
        if (!box->result)
            reply_check(md);
        KUNIT_EXPECT_PTR_EQ(md->test, md->tx, NULL);
        WRITE_ONCE(box->request, NULL);
        complete(&box->done);
    }
    if (md->join->owner)
        tinux_test_dispose(md->test, md->join, box->lost);
    kfree_skb(md->tx);
    return 0;
}

static int submit(struct inbox *box, u32 op, u64 epoch)
{
    struct sk_buff *skb = packet(op);

    if (!skb)
        return -ENOMEM;
    box->epoch = epoch;
    smp_store_release(&box->request, skb);
    wake_up(&box->incoming);
    wait_for_completion(&box->done);
    return box->result;
}

static void threaded(struct kunit *test, bool lost)
{
    struct owner o = { .off = true, .closed = true };
    struct recovery rec = { .join = { .observe = observe } };
    struct mtk_ccci md = {
        .owner = &o, .join = &rec.join, .test = test, .fail_tx = lost,
    };
    struct inbox box = { .md = &md, .lost = lost };
    struct task_struct *task;

    rec.md = &md;
    init_waitqueue_head(&box.incoming);
    init_completion(&box.done);
    KUNIT_ASSERT_TRUE(test, open_epoch(&o));
    task = kthread_run(own_requests, &box, "tinux-rpc-owner");
    KUNIT_ASSERT_FALSE(test, IS_ERR(task));

    /* No fatal assertions with a live task referencing this stack. */
    KUNIT_EXPECT_EQ(test, submit(&box, HOLD, o.epoch), lost ? -EIO : 0);
    KUNIT_EXPECT_PTR_EQ(test, rec.join.owner, task);
    KUNIT_EXPECT_TRUE(test, rec.join.held);
    KUNIT_EXPECT_EQ(test, tinux_test_resume(test, &rec.join), -EPERM);
    KUNIT_EXPECT_EQ(test, submit(&box, RELEASE, o.epoch - 1), -ESTALE);
    KUNIT_EXPECT_EQ(test, submit(&box, HOLD, o.epoch),
                    lost ? -ESTALE : -EBUSY);
    KUNIT_EXPECT_EQ(test, rec.checkpoints, 0);
    KUNIT_EXPECT_EQ(test, submit(&box, RELEASE, o.epoch),
                    lost ? -ESTALE : 0);
    KUNIT_EXPECT_EQ(test, o.stage, lost ? UNCERTAIN : IDLE);
    KUNIT_EXPECT_EQ(test, o.closed, lost);
    KUNIT_EXPECT_EQ(test, o.gets, 1);
    KUNIT_EXPECT_EQ(test, o.puts, lost ? 0 : 1);
    KUNIT_EXPECT_EQ(test, rec.checkpoints, lost ? 0 : 4);
    KUNIT_EXPECT_EQ(test, rec.join.held, lost);
    KUNIT_EXPECT_EQ(test, kthread_stop(task), 0);
}

static void threaded_pair(struct kunit *test) { threaded(test, false); }
static void threaded_lost(struct kunit *test) { threaded(test, true); }

static void malformed(struct kunit *test)
{
    static const struct { u32 offset, value; } invalid[] = {
        { 4, 31 }, { 8, MTK_CCCI_CH_RPC_TX }, { 12, RPC_SLOTS + 1 },
        { 16, RPC_AMMS_DRDI_CONTROL }, { 16, RPC_RESP | CALIBRATE },
        { 20, 0 }, { 20, 2 }, { 20, U32_MAX }, { 24, 0 }, { 24, 3 },
        { 24, 5 }, { 24, U32_MAX }, { 28, 2 }, { 28, U32_MAX },
    };
    struct owner owner = { .epoch = 1 };
    struct mtk_ccci md = { .test = test, .owner = &owner };
    struct sk_buff *skb = packet(RELEASE);
    unsigned int i;

    KUNIT_ASSERT_NOT_NULL(test, skb);
    KUNIT_EXPECT_EQ(test, dispatch(&md, skb, 1), -EBUSY);
    for (i = 0; i < ARRAY_SIZE(invalid); i++) {
        u8 *p = skb->data + invalid[i].offset;
        u32 saved = get_unaligned_le32(p);

        put_unaligned_le32(invalid[i].value, p);
        KUNIT_EXPECT_EQ(test, dispatch(&md, skb, 1), -EINVAL);
        put_unaligned_le32(saved, p);
    }
    skb_put_zero(skb, RPC_MAX_BUF + 1 - skb->len);
    for (i = RPC_MAX_BUF + 1; ; i--) {
        if (i == 32)
            continue;
        skb_trim(skb, i);
        if (i >= 8)
            put_unaligned_le32(i, skb->data + 4);
        KUNIT_EXPECT_EQ(test, dispatch(&md, skb, 1), -EINVAL);
        if (!i)
            break;
    }
    KUNIT_EXPECT_EQ(test, owner.ticket, 0);
    KUNIT_EXPECT_PTR_EQ(test, md.tx, NULL);
    kfree_skb(skb);
}

static void pair(struct kunit *test) { exercise(test, PAIR); }
static void lost_hold(struct kunit *test) { exercise(test, LOST_HOLD); }
static void lost_release(struct kunit *test) { exercise(test, LOST_RELEASE); }
static void storage_error(struct kunit *test) { exercise(test, STORAGE_ERROR); }

static struct kunit_case cases[] = {
    KUNIT_CASE(pair),
    KUNIT_CASE(lost_hold),
    KUNIT_CASE(lost_release),
    KUNIT_CASE(storage_error),
    KUNIT_CASE(malformed),
    KUNIT_CASE(threaded_pair),
    KUNIT_CASE(threaded_lost),
    {}
};

static struct kunit_suite suite = {
    .name = "tinux-ccci-rpc",
    .test_cases = cases,
};
kunit_test_suite(suite);
