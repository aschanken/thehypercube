/* The hatch lock's firmware. Built for a 32-bit big-endian MIPS board by build.sh; nothing in the room can run it.
   tables.h is written by ../blueprint.py from grader/lockmodel.py, which says the same thing in Python. */
#include "tables.h"

typedef unsigned char u8;
typedef unsigned int u32;

static long sys3(long n, long a, long b, long c)
{
    register long v0 __asm__("$2") = n;
    register long a0 __asm__("$4") = a;
    register long a1 __asm__("$5") = b;
    register long a2 __asm__("$6") = c;
    register long a3 __asm__("$7");
    __asm__ volatile("syscall" : "+r"(v0), "=r"(a3) : "r"(a0), "r"(a1), "r"(a2)
                     : "$1", "$3", "$8", "$9", "$10", "$11", "$12", "$13", "$14", "$15", "$24", "$25", "hi", "lo", "memory");
    return a3 ? -1 : v0;
}

void *memset(void *d, int c, unsigned long n) { u8 *p = d; while (n--) *p++ = (u8)c; return d; }
void *memcpy(void *d, const void *s, unsigned long n) { u8 *p = d; const u8 *q = s; while (n--) *p++ = *q++; return d; }

static u32 length(const char *s) { u32 n = 0; while (s[n]) n++; return n; }
static void say(const char *s) { sys3(4004, 1, (long)s, (long)length(s)); }

static int read_line(char *buf, int cap)
{
    int n = 0;
    char c;
    while (n < cap - 1) {
        if (sys3(4003, 0, (long)&c, 1) != 1) break;
        if (c == '\n') break;
        if (c != '\r') buf[n++] = c;
    }
    buf[n] = 0;
    return n;
}

static const u8 code_key[12] = CODE_KEY;
static const u8 code_want[12] = CODE_WANT;
static const u8 word_mask[WORD_LEN] = WORD_MASKED;
static const u8 box[256] = SBOX;
static const u8 tape[] = TAPE;

__attribute__((noinline)) static int code_fits(const char *s, u32 n)
{
    u8 acc = CODE_SEED, bad = (u8)(n ^ 12);
    for (u32 i = 0; i < 12 && i < n; i++) {
        u8 v = (u8)s[i] ^ code_key[i];
        u32 r = i % 7 + 1;
        v = (u8)((v << r) | (v >> (8 - r)));
        v = (u8)(v + acc);
        bad |= v ^ code_want[i];
        acc = (u8)(v * 3 + i);
    }
    return bad == 0;
}

__attribute__((noinline)) static int is_service_word(const char *s, u32 n)
{
    u32 seed = WORD_SEED;
    u8 bad = (u8)(n ^ WORD_LEN);
    for (u32 i = 0; i < WORD_LEN && i < n; i++) {
        seed = seed * 1103515245u + 12345u;
        bad |= (u8)s[i] ^ word_mask[i] ^ (u8)(seed >> 16);
    }
    return bad == 0;
}

__attribute__((noinline)) static u32 answer(const u8 *serial)
{
    u32 r[4] = {0, 0, 0, 0};
    u32 pc = 0, steps = 0;
    for (;;) {
        u8 op = tape[pc];
        u32 a = tape[pc + 1] & 3, b = tape[pc + 2];
        if (++steps > 4096) return 0;
        switch (op) {
        case 0x11:
            r[a] = ((u32)tape[pc + 2] << 24) | ((u32)tape[pc + 3] << 16) | ((u32)tape[pc + 4] << 8) | tape[pc + 5];
            pc += 6;
            continue;
        case 0x9A: r[a] = serial[r[b & 3] & 7]; break;
        case 0xB4: r[a] = r[b & 3]; break;
        case 0x37: r[a] ^= r[b & 3]; break;
        case 0x42: r[a] += r[b & 3]; break;
        case 0x58: r[a] *= r[b & 3]; break;
        case 0x6C: b &= 31; if (b) r[a] = (r[a] << b) | (r[a] >> (32 - b)); break;
        case 0xA3: r[a] >>= (b & 31); break;
        case 0x7E:
            r[a] = (r[a] >> 8) | ((u32)box[r[a] & 0xFF] << 24);
            pc += 2;
            continue;
        case 0x85:
            r[a] -= 1;
            pc += 3;
            if (r[a]) pc -= b;
            continue;
        case 0xFF: return r[0];
        default: return 0;
        }
        pc += 3;
    }
}

static void say_hex(u32 v)
{
    char out[10];
    for (int i = 0; i < 8; i++) {
        u32 d = (v >> (28 - 4 * i)) & 15;
        out[i] = (char)(d < 10 ? '0' + d : 'A' + d - 10);
    }
    out[8] = '\n';
    out[9] = 0;
    say(out);
}

static int starts(const char *s, const char *p) { while (*p) if (*s++ != *p++) return 0; return 1; }

void __start(void)
{
    char line[64];
    int service = 0;
    say("IZON HATCH CONTROL rev 60659\n");
    for (;;) {
        say(service ? "svc> " : "> ");
        int n = read_line(line, sizeof line);
        if (n == 0) break;
        if (starts(line, "OPEN ")) {
            say(code_fits(line + 5, (u32)n - 5) ? "HATCH OPEN\n" : "WRONG CODE\n");
        } else if (starts(line, "CHAL ")) {
            if (n - 5 != 8) say("SERIAL IS 8 CHARACTERS\n");
            else say_hex(answer((const u8 *)line + 5));
        } else if (is_service_word(line, (u32)n)) {
            service = 1;
            say("SERVICE MODE\n");
        } else {
            say("?\n");
        }
    }
    sys3(4001, 0, 0, 0);
    for (;;) {}
}
