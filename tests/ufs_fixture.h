/* Fake UFS state and locking shared by both host harnesses. */
struct device {
    struct {
        int usage_count, child_count, runtime_error;
    } power;
    int suspended, disabled;
};

struct Scsi_Host {
    int scan_mutex, tag_set;
};

struct ufs_mtk_host {
    int tinux_h8_ack, ref_clk_enabled;
};

struct ufs_hba {
    struct device *dev;
    struct Scsi_Host *host;
    int mcq_enabled, shutting_down, is_sys_suspended, pm_op_in_progress;
    int outstanding_tasks, outstanding_reqs, ufshcd_state, clk_scaling_lock;
};

static struct device disk;
static struct Scsi_Host scsi;
static struct ufs_hba hba;
static struct ufs_mtk_host variant;
static int resume_pending, h8;

#define UFSHCD_STATE_OPERATIONAL 1
#define ufshcd_get_variant(h) (&variant)
#define atomic_read(p) (*(p))
#define ufshcd_is_ufs_dev_sleep(h) 1
#define ufshcd_is_link_hibern8(h) h8
#define ufs_mtk_is_rtff_mtcmos(h) 1
#define pm_runtime_status_suspended(d) ((d)->suspended)
#define pm_runtime_suspended(d) ((d)->suspended && !(d)->disabled)
#define mutex_trylock(p) acquire(p)
#define down_write_trylock(p) acquire(p)
#define blk_mq_quiesce_tagset(p) assert(acquire(p))
#define blk_mq_unquiesce_tagset(p) release(p)
#define mutex_unlock(p) release(p)
#define up_write(p) release(p)

static int acquire(int *p)
{
    if (*p)
        return 0;
    *p = 1;
    return 1;
}

static void release(int *p)
{
    assert(*p);
    *p = 0;
}

static void pm_runtime_disable(struct device *dev)
{
    assert(dev == &disk && !disk.disabled);
    dev->disabled = 1;
    if (resume_pending)
        dev->suspended = 0;
}

static void pm_runtime_enable(struct device *dev)
{
    assert(dev == &disk && disk.disabled);
    dev->disabled = 0;
}
