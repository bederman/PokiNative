// karpur.exe --probe-hostfn: the per-call cost of the host-function dispatch, with and without the per-call count
// (hostfn_set_counting), over an empty slot and one shaped like nn::os::GetTlsValue (two dependent loads off tpidrro,
// the shape the all-threads captures pay the most samples through). Both run the rt_call path the game's lifted code
// reaches through the dispatch table, so the counting share is the difference between the two modes.
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include "host.h"

static void empty_fn(Cpu *c) { (void)c; }

// f_7005379fc0 (sdk+0x379fc0) as generated/sdk/sdk_0022.c lifts it: x8 = tpidrro's OsThread, then the slot's value at
// OsThread+0x80, x8 left holding os + slot*8. tpidrro points at probe_tls, so both loads stay inside it.
static uint64_t probe_tls[1024];
static void getter_fn(Cpu *c) {
    uint64_t x8 = c->tpidrro;
    x8 = LD64(x8 + 0x1f8);
    x8 += (uint32_t)c->x[0] << 3;
    c->x[0] = LD64(x8 + 0x80);
    c->x[8] = x8;
}

static double slot_ns(Cpu *c, uint64_t a, uint64_t n) {
    uint64_t best = 0;
    for (int rep = 0; rep < 5; rep++) {   // the least-disturbed rep of 5 is the cleanest estimate
        uint64_t t0 = kern_now_ns();
        for (uint64_t i = 0; i < n; i++) rt_call(c, a, 0);
        uint64_t dt = kern_now_ns() - t0;
        if (!best || dt < best) best = dt;
    }
    return (double)best / (double)n;
}

static void bench_mode(Cpu *c, uint64_t a, const char *label, const char *path, int counting, uint64_t n) {
    hostfn_set_counting(counting);
    double ns = slot_ns(c, a, n);
    hostfn_set_counting(1);
    printf("probe-hostfn: %-7s %-7s counting %s: %5.1f ns/call\n", label, path, counting ? "on " : "off", ns);
}

int probe_hostfn(void) {
    RtModule mods[16];
    rt_linked_modules(mods, 16);
    uint64_t a0 = hostfn_register("<probe empty>", empty_fn);
    uint64_t a1 = hostfn_register("<probe getter>", getter_fn);
    uint64_t a2 = hostfn_register("_ZN2nn2os11GetTlsValueENS0_7TlsSlotE", getter_fn);   // the hot list marks it
    hostfn_seal();
    memset(probe_tls, 0, sizeof probe_tls);
    probe_tls[0x1f8 / 8] = (uint64_t)(uintptr_t)probe_tls + 0x400;   // tpidrro+0x1f8: the fake OsThread, whose +0x80 slot the getter reads
    Cpu c = {0};
    c.tpidrro = (uint64_t)(uintptr_t)probe_tls;
    static struct { int preempt; int depth; } fake_thread;   // kern_host_depth reads (int*)thread + 1
    Cpu t = c;
    t.thread = &fake_thread;   // hostfn_tracked's path: the game's when asynchronous preemption is on
    for (int warm = 0; warm < 2; warm++)   // warm the dispatch table's pages before timing
        for (uint64_t i = 0; i < 200000; i++) rt_call(&c, a0, 0);
    uint64_t n = 5000000;
    printf("probe-hostfn: %llu calls per timing, best of 5\n", (unsigned long long)n);
    bench_mode(&c, a0, "empty", "plain", 1, n);
    bench_mode(&c, a0, "empty", "plain", 0, n);
    bench_mode(&c, a1, "getter", "plain", 1, n);
    bench_mode(&c, a1, "getter", "plain", 0, n);
    int track = kern_host_track;
    kern_host_track = 1;
    bench_mode(&t, a1, "getter", "tracked", 1, n);
    bench_mode(&t, a1, "getter", "tracked", 0, n);
    bench_mode(&t, a2, "getter", "hot", 1, n);
    kern_host_track = track;
    return 0;
}
