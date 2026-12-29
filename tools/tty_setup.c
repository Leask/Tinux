/* Prepare tty1 only on the disposable Titan 2 RAM system. */
#define _GNU_SOURCE
#include <fcntl.h>
#include <linux/input-event-codes.h>
#include <linux/kd.h>
#include <linux/keyboard.h>
#include <stdio.h>
#include <sys/ioctl.h>
#include <unistd.h>

static int enlarge(int fd)
{
    /* The kernel uses 32 raster lines per glyph, even for 8x16. */
    static unsigned char src[512 * 32];
    static unsigned char dst[512 * 32 * 2];
    struct console_font_op op = {
        .op = KD_FONT_OP_GET, .width = 8, .height = 32,
        .charcount = 512, .data = src
    };
    if (ioctl(fd, KDFONTOP, &op) || op.width != 8 || op.height != 16 ||
        (op.charcount != 256 && op.charcount != 512))
        return -1;

    for (unsigned int glyph = 0; glyph < op.charcount; ++glyph) {
        for (unsigned int y = 0; y < 16; ++y) {
            unsigned int line = src[32 * glyph + y];
            unsigned int wide = 0;
            for (unsigned int x = 0; x < 8; ++x)
                if (line & (1u << x))
                    wide |= 3u << (2 * x);
            unsigned int i = 64 * glyph + 4 * y;
            dst[i] = dst[i + 2] = wide >> 8;
            dst[i + 1] = dst[i + 3] = wide & 255;
        }
    }
    op.op = KD_FONT_OP_SET;
    op.width = 16;
    op.height = 32;
    op.data = dst;
    if (ioctl(fd, KDFONTOP, &op))
        return -1;
    op.op = KD_FONT_OP_GET;
    return ioctl(fd, KDFONTOP, &op) || op.width != 16 || op.height != 32;
}

static int bind_key(int fd, unsigned char table, unsigned char code,
                    unsigned short value)
{
    struct kbentry entry = {
        .kb_table = table, .kb_index = code, .kb_value = value
    };
    if (ioctl(fd, KDSKBENT, &entry))
        return -1;
    entry.kb_value = 0;
    return ioctl(fd, KDGKBENT, &entry) || entry.kb_value != value;
}

static int keymap(int fd)
{
    const unsigned char alt = 1 << KG_ALTGR;
    const unsigned char digits[] = {
        KEY_Q, KEY_W, KEY_E, KEY_R, KEY_T, KEY_Y, KEY_U, KEY_I, KEY_O, KEY_P
    };
    const unsigned char codes[] = {
        KEY_H, KEY_J, KEY_K, KEY_L, KEY_F, KEY_D, KEY_S, KEY_A,
        KEY_X, KEY_C, KEY_V, KEY_B, KEY_N, KEY_M, KEY_G, KEY_Z
    };
    const unsigned short symbols[] = {
        K_LEFT, K_DOWN, K_UP, K_RIGHT, '/', '-', '_', '|',
        ':', '.', ',', '=', '+', '?', '\t', 27
    };
    _Static_assert(sizeof(codes) == sizeof(symbols) / sizeof(symbols[0]),
                   "symbol table mismatch");
    if (bind_key(fd, 0, KEY_RIGHTALT, K_ALTGR) ||
        bind_key(fd, 0, KEY_PROG3, K_ALTGR) ||
        bind_key(fd, 0, KEY_PROG4, K_CTRL))
        return -1;
    for (unsigned int i = 0; i < sizeof(digits); ++i)
        if (bind_key(fd, alt, digits[i], "1234567890"[i]))
            return -1;
    for (unsigned int i = 0; i < sizeof(codes); ++i)
        if (bind_key(fd, alt, codes[i], symbols[i]))
            return -1;
    return 0;
}

int main(void)
{
    int fd = open("/dev/tty1", O_RDWR | O_CLOEXEC | O_NOCTTY);
    if (fd < 0)
        return 1;
    puts(enlarge(fd) ? "FONT_DEFAULT" : "FONT_16X32");
    puts(keymap(fd) ? "MAP_INCOMPLETE" : "MAP_OK");
    close(fd);
    return 0;
}
