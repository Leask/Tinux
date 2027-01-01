// Diskless ARM64 lab only. The interpreter starts before devtmpfs exists.
#define _POSIX_C_SOURCE 200809L
#include <signal.h>
#include <stdio.h>
#include <sys/random.h>
#include <sys/reboot.h>
#include <unistd.h>

static volatile sig_atomic_t expired;

static void timeout(int sig)
{
    (void)sig;
    expired = 1;
}

static void reject(const char *stage)
{
    dprintf(STDERR_FILENO, "TINUX_REJECT %s\nPOWER OFF IN 60s\n", stage);
    sleep(60);
    reboot(RB_POWER_OFF);
    for (;;)
        pause();
}

int main(void)
{
    struct sigaction action = { .sa_handler = timeout };
    unsigned char sample;
    char *const argv[] = {
        "/usr/bin/python3.13", "-IBS", "/libexec/tinux-md.py", NULL
    };
    char *const env[] = { NULL };

    if (getpid() != 1 || geteuid() != 0)
        return 1;

    // CPython's nonblocking bootstrap cannot open /dev/urandom here.
    // Wait on the kernel itself. Never pass a seed to the interpreter.
    puts("TINUX_MD RANDOM_WAIT");
    fflush(stdout);
    sigemptyset(&action.sa_mask);
    if (sigaction(SIGALRM, &action, NULL))
        reject("random-timer");
    alarm(60);
    ssize_t rc = getrandom(&sample, sizeof(sample), 0);
    alarm(0);
    if (rc != 1 || expired)
        reject("random-source");

    puts("TINUX_MD RANDOM_READY");
    fflush(stdout);
    execve(argv[0], argv, env);
    reject("interpreter");
}
