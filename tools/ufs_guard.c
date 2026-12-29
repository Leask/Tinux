/* Early UFS protection. No block data I/O. */
#define _GNU_SOURCE
#include <dirent.h>
#include <err.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <linux/fs.h>
#include <stdbool.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/stat.h>
#include <sys/sysmacros.h>
#include <unistd.h>

#if defined(TINUX_TARGET) && defined(TINUX_UFS_LAB)
#error "Select a single target"
#endif
#if defined(TINUX_TARGET) && TINUX_TARGET != 1 && TINUX_TARGET != 2
#error "Unknown target"
#endif
#if defined(TINUX_UFS_LAB) || defined(TINUX_TARGET)
#define TINUX_WINDOW
#endif
#if defined(TINUX_PREFLIGHT) && defined(TINUX_WINDOW)
#error "The preflight guard must never include lab writes"
#endif

#define PARTS 77
#define BLOCK "/sys/class/block/"
#define DT "/sys/firmware/devicetree/base/soc@0/ufshci@112b0000"
typedef unsigned long long sector_t;

struct extent {
    sector_t start, size;
};

static struct extent layout[PARTS];
static sector_t sizes[] = {8192, 8192, 0};
static char host[PATH_MAX];
static unsigned index_no;
static bool pci, lock, rescue;

#ifdef TINUX_WINDOW
/* Absent from the ordinary rescue and preflight guards. */
static char parent_node[PATH_MAX], target_node[PATH_MAX];
static bool parent_rw, target_rw;
#endif

static void verify(bool ok, const char *step)
{
    if (!ok)
        errx(1, "TINUX_UFS_REJECT %s", step);
}

static void fmt(char *buf, const char *format, ...)
    __attribute__((format(printf, 2, 3)));

static void fmt(char *buf, const char *format, ...)
{
    va_list args;
    va_start(args, format);
    int len = vsnprintf(buf, PATH_MAX, format, args);
    va_end(args);
    verify(len >= 0 && len < PATH_MAX, "path");
}

static FILE *input(const char *path)
{
    FILE *f = fopen(path, "re");
    verify(f != NULL, "open");
    return f;
}

static sector_t value(const char *dir, const char *attr)
{
    char path[PATH_MAX], tail;
    long long n;
    fmt(path, "%s/%s", dir, attr);
    FILE *f = input(path);
    verify(fscanf(f, "%lli%c", &n, &tail) == 2 && n >= 0 &&
           tail == '\n',
           "attribute");
    fclose(f);
    return (sector_t)n;
}

static DIR *directory(const char *name)
{
    DIR *d = opendir(name);
    verify(d != NULL, "directory");
    return d;
}

static const char *next(DIR *dir)
{
    for (;;) {
        errno = 0;
        struct dirent *entry = readdir(dir);
        if (!entry) {
            verify(!errno, "readdir");
            return NULL;
        }
        if (strcmp(entry->d_name, ".") && strcmp(entry->d_name, ".."))
            return entry->d_name;
    }
}

static void profile(const char *path)
{
    char tag[16], line[4096];
    FILE *f = input(path);
    verify(fscanf(f, "%15s %llu", tag, &sizes[2]) == 2 && sizes[2] > 0,
           "profile");
    pci = !strcmp(tag, "pci");
    verify(pci || !strcmp(tag, "board"), "mode");
    for (unsigned i = 0; i < PARTS; i++) {
        struct extent *e = &layout[i];
        verify(fscanf(f, "%llu %llu", &e->start, &e->size) == 2 &&
               e->size && e->start < sizes[2] &&
               e->size <= sizes[2] - e->start, "geometry");
    }
    verify(fscanf(f, "%1s", tag) == EOF && feof(f), "trailing");
    fclose(f);
    f = input("/proc/cmdline");
    verify(fgets(line, sizeof(line), f) && strchr(line, '\n'), "cmdline");
    fclose(f);
    const char *mode = pci ? "tinux.ufs=pci" : "tinux.ufs=board";
    int matched = 0, opt_in = 0;
    for (char *s = strtok(line, " \n"); s; s = strtok(NULL, " \n")) {
        if (!strcmp(s, "tinux.rescue=1"))
            opt_in++;
        if (!strncmp(s, "tinux.ufs=", 10)) {
            verify(!strcmp(s, mode), "target");
            matched++;
        }
    }
    verify(matched == 1 && (!rescue || opt_in == 1), "opt-in");
}

static void controller(void)
{
    char path[PATH_MAX], actual[PATH_MAX], tail;
    DIR *d = directory("/sys/class/scsi_host");
    const char *h = next(d);
    verify(h && sscanf(h, "host%u%c", &index_no, &tail) == 1, "host");
    fmt(path, "/sys/class/scsi_host/%s/device", h);
    verify(realpath(path, host) && !next(d), "ambiguous-host");
    closedir(d);
    if (pci) {
        verify(strstr(host, ".pcie/pci0000:") &&
               value(host, "../vendor") == 0x1b36 &&
               value(host, "../device") == 0x13, "pci");
    } else {
        fmt(path, "%s/../of_node", host);
        verify(realpath(path, actual) && !strcmp(actual, DT), "ufshci");
    }
}

static int address(const char *link)
{
    const unsigned units[] = {0, 1, 2, 0xc130, 0xc144, 0xc150};
    char wanted[PATH_MAX];
    for (int i = 0; i < 6; i++) {
        fmt(wanted, "%s/target%u:0:0/%u:0:0:%u", host, index_no, index_no,
            units[i]);
        if (!strcmp(link, wanted))
            return i;
    }
    errx(1, "TINUX_UFS_REJECT ancestry");
}

static void scsi(void)
{
    char path[PATH_MAX], link[PATH_MAX];
    DIR *d = directory("/sys/class/scsi_device");
    unsigned found = 0;
    const char *name;
    while ((name = next(d))) {
        fmt(path, "/sys/class/scsi_device/%s/device", name);
        verify(realpath(path, link) != NULL, "scsi");
        int i = address(link);
        verify(!(found & (1u << i)) && !strcmp(strrchr(link, '/') + 1, name) &&
               value(link, "type") == (i < 3 ? 0u : 30u), "unit");
        found |= 1u << i;
    }
    closedir(d);
    verify(found == 63, "unit-set");
}

static void protect(const char *name, const char *dir)
{
    char path[PATH_MAX], line[4096];
    unsigned maj, min;
    fmt(path, "%s/dev", dir);
    FILE *f = input(path);
    verify(fscanf(f, "%u:%u", &maj, &min) == 2, "dev");
    fclose(f);
    fmt(path, "/dev/%s", name);
    int fd = open(path, O_RDONLY | O_NONBLOCK | O_NOFOLLOW | O_CLOEXEC);
    struct stat st;
    verify(fd >= 0 && !fstat(fd, &st) && S_ISBLK(st.st_mode) &&
           st.st_rdev == makedev(maj, min), "node");
    int ro = 1, expected = 1;
    if (lock)
        verify(ioctl(fd, BLKROSET, &ro) == 0, "setro");
#ifdef TINUX_WINDOW
    if ((parent_rw && !strcmp(parent_node, name)) ||
        (target_rw && !strcmp(target_node, name)))
        expected = 0;
#endif
    ro = 0;
    verify(ioctl(fd, BLKROGET, &ro) == 0 && ro == expected &&
           value(dir, "ro") == (unsigned)expected, "getro");
    close(fd);
    fmt(path, "%s/holders", dir);
    DIR *d = directory(path);
    verify(!next(d), "busy");
    closedir(d);
    f = input("/proc/self/mountinfo");
    while (fgets(line, sizeof(line), f)) {
        unsigned a = 0, b = 0;
        verify(strchr(line, '\n') &&
               sscanf(line, "%*u %*u %u:%u", &a, &b) == 2, "mountinfo");
        verify(a != maj || b != min, "mounted");
    }
    verify(feof(f), "mountinfo-read");
    fclose(f);
}

/* An unavailable layout must not keep the independent RAM root from
 * starting. Seal all visible SCSI nodes, without authorizing a mount.
 * The original full check is still mandatory before inspection. */
static void seal(void)
{
    char dir[PATH_MAX], path[PATH_MAX], link[PATH_MAX], tail;
    DIR *d = directory(BLOCK);
    for (int partitions = 0; partitions <= 1; partitions++) {
        const char *name;
        rewinddir(d);
        while ((name = next(d))) {
            fmt(dir, BLOCK "%s", name);
            verify(realpath(dir, link) != NULL, "syspath");
            unsigned loop;
            if (sscanf(link, "/sys/devices/virtual/block/loop%u%c",
                       &loop, &tail) == 1) {
                fmt(path, "%s/loop/backing_file", dir);
                verify(access(path, F_OK) && errno == ENOENT, "active-loop");
                continue;
            }
            verify(!strncmp(name, "sd", 2), "foreign");
            fmt(path, "%s/partition", dir);
            int part = access(path, F_OK) == 0;
            verify(part || errno == ENOENT, "partition-attribute");
            if (part == partitions)
                protect(name, dir);
        }
    }
    closedir(d);
}

static void inventory(void)
{
    char dir[PATH_MAX], link[PATH_MAX], disks[3][PATH_MAX] = {{0}};
    char path[PATH_MAX], tail;
    bool seen[PARTS] = {false};
    unsigned count = 0, parents = 0;
    const char *name;
    DIR *d = directory(BLOCK);
    while ((name = next(d))) {
        fmt(dir, BLOCK "%s", name);
        verify(realpath(dir, link) != NULL, "syspath");
        unsigned loop;
        if (sscanf(link, "/sys/devices/virtual/block/loop%u%c",
                   &loop, &tail) == 1) {
            fmt(path, "%s/loop/backing_file", dir);
            verify(access(path, F_OK) && errno == ENOENT, "active-loop");
            continue;
        }
        verify(!strncmp(name, "sd", 2), "foreign");
        fmt(path, "%s/partition", dir);
        if (!access(path, F_OK))
            continue;
        verify(errno == ENOENT, "partition-attribute");
        fmt(path, "%s/device", dir);
        verify(realpath(path, link) != NULL, "disk");
        int unit = address(link);
        verify(unit < 3 && !*disks[unit], "disk-set");
        fmt(disks[unit], "%s", name);
        protect(name, dir);
        verify(value(dir, "queue/logical_block_size") == 4096 &&
               value(dir, "size") == sizes[unit], "capacity");
        parents++;
    }
    verify(parents == 3, "missing-disk");
#ifdef TINUX_WINDOW
    if (!*parent_node) {
        fmt(parent_node, "%s", disks[2]);
        fmt(target_node, "%s75", disks[2]);
    }
    verify(!strcmp(parent_node, disks[2]), "changed-parent");
#endif
    rewinddir(d);
    while ((name = next(d))) {
        fmt(dir, BLOCK "%s", name);
        fmt(path, "%s/partition", dir);
        if (access(path, F_OK)) {
            verify(errno == ENOENT, "partition-attribute");
            continue;
        }
        sector_t ordinal = value(dir, "partition");
        verify(ordinal && ordinal <= PARTS, "partition-number");
        unsigned i = (unsigned)ordinal - 1;
        fmt(path, "%s%u", disks[2], i + 1);
        verify(!seen[i] && !strcmp(path, name), "partition-name");
        fmt(path, BLOCK "%s/%s", disks[2], name);
        char parent[PATH_MAX];
        verify(realpath(path, parent) && realpath(dir, link) &&
               !strcmp(link, parent), "partition-parent");
        protect(name, dir);
        verify(value(dir, "size") == layout[i].size &&
               value(dir, "start") == layout[i].start, "extent");
        count++;
        seen[i] = true;
    }
    closedir(d);
    verify(count == PARTS, "partition-count");
}

#ifdef TINUX_WINDOW
static void inactive_swap(void)
{
    if (!access("/proc/swaps", F_OK)) {
        FILE *f = input("/proc/swaps");
        char line[512];
        verify(fgets(line, sizeof(line), f) && !strncmp(line, "Filename", 8)
               && fgetc(f) == EOF && feof(f), "swap-active");
        fclose(f);
    } else {
        verify(errno == ENOENT, "swap-state");
    }
}

static void writable(const char *name)
{
    char path[PATH_MAX];
    fmt(path, "/dev/%s", name);
    int fd = open(path, O_RDONLY | O_NONBLOCK | O_NOFOLLOW | O_CLOEXEC);
    int ro = 0;
    verify(fd >= 0 && ioctl(fd, BLKROSET, &ro) == 0, "enable");
    close(fd);
}

static void window(const char *action)
{
#ifdef TINUX_TARGET
    verify(getppid() == 1 && !strcmp(action, "target-open"), "target-pid");
    /* The pinned profile also checks the exact start and length of every
     * partition. Never accept the small virtual target on physical UFS. */
#if TINUX_TARGET == 1
    verify(!pci && layout[74].size > (400ULL << 21) &&
           layout[74].size < (490ULL << 21), "board-window");
#else
    verify(pci && layout[74].start == 16384 && layout[74].size == 25165824,
           "virtual-window");
#endif
#else
    /* Only the QEMU PCI controller and the 12 GiB test partition. */
    verify(pci && getppid() == 1 && layout[74].start == 16384 &&
           layout[74].size == 25165824, "fixture");
#endif
    inactive_swap();
    controller();
    scsi();
#ifdef TINUX_TARGET
    lock = false;
#else
    lock = !strcmp(action, "lab-lock");
#endif
    inventory();
#ifdef TINUX_UFS_LAB
    if (lock) {
        puts("TINUX_LAB_LOCKED");
        return;
    }
    verify(!strcmp(action, "lab-open"), "lab-action");
#endif
    char path[PATH_MAX], line[256];
    fmt(path, BLOCK "%s/uevent", target_node);
    FILE *f = input(path);
    bool found = false;
    while (fgets(line, sizeof(line), f))
        if (!strcmp(line, "PARTNAME=userdata\n"))
            found = true;
    verify(feof(f) && found, "userdata");
    fclose(f);
    /* Read-only on the whole disk overrides the child. Keep each
     * sibling independently locked and verify both transitions. */
    writable(parent_node);
    parent_rw = true;
    inventory();
    writable(target_node);
    target_rw = true;
    inventory();
    scsi();
    printf("%s\n", target_node);
}
#endif

int main(int argc, char **argv)
{
    verify(argc == 3, "arguments");
#ifdef TINUX_WINDOW
#ifdef TINUX_TARGET
    if (!strcmp(argv[1], "target-open")) {
#else
    if (!strncmp(argv[1], "lab-", 4)) {
#endif
        profile(argv[2]);
        window(argv[1]);
        return 0;
    }
#endif
    lock = !strcmp(argv[1], "lock") || !strcmp(argv[1], "seal");
    rescue = !strcmp(argv[1], "seal") || !strcmp(argv[1], "sealed");
    verify(rescue || lock || !strcmp(argv[1], "check"), "phase");
    profile(argv[2]);
#ifdef TINUX_TARGET
    verify(!rescue && getppid() == 1, "target-phase");
    inactive_swap();
#elif defined(TINUX_PREFLIGHT)
    /* The disk kernel supports swap. PID 1 must never activate it here. */
    verify(!rescue && getppid() == 1, "preflight");
    FILE *f = input("/proc/swaps");
    char line[512];
    verify(fgets(line, sizeof(line), f) && !strncmp(line, "Filename", 8)
           && fgetc(f) == EOF && feof(f), "swap-active");
    fclose(f);
#else
    verify(access("/proc/swaps", F_OK) && errno == ENOENT, "swap");
#endif
    if (rescue) {
        seal();
        puts("TINUX_RESCUE_SEALED");
        return 0;
    }
    controller();
    inventory();
    scsi();
    puts("TINUX_UFS_OK disks=3 partitions=77 ro=80");
    return 0;
}
