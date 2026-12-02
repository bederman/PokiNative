// Native stand-ins for the two nn::os getters the all-threads captures pay the most samples through (logs86: ~19% of
// guest-thread time inside their lifted bodies). The bodies mirror the lift (f_7005377320 in generated/sdk/sdk_0021.c,
// f_7005379fc0 in sdk_0022.c) including the x8 writeback; tpidrro is the runtime's TLS base (cpu.h), so both read the
// same memory the lifted code does.
#include "host.h"

// x8 = tpidrro, x0 = the OsThread* cached at TLS+0x1f8.
static void ov_get_current_thread(Cpu *c) {
    c->x[8] = c->tpidrro;
    c->x[0] = LD64(c->tpidrro + 0x1f8);
}

// x8 = OsThread + slot*8, x0 = the slot's value at OsThread+0x80.
static void ov_get_tls_value(Cpu *c) {
    uint64_t x8 = LD64(c->tpidrro + 0x1f8) + ((uint32_t)c->x[0] << 3);
    c->x[8] = x8;
    c->x[0] = LD64(x8 + 0x80);
}

HOST_OVERRIDE("_ZN2nn2os16GetCurrentThreadEv", ov_get_current_thread);
HOST_OVERRIDE("_ZN2nn2os11GetTlsValueENS0_7TlsSlotE", ov_get_tls_value);
