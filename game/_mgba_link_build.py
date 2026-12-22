"""Build the two-core link-cable binding (cffi) — a PROTOTYPE for #363 (a trade partner for trade evolutions).

    python -m game._mgba_link_build        # compiles game/_mgba_link*.so (separate from the main binding on purpose)

libmgba ships the cable protocol (`GBASIOLockstep`, exported, internal headers installed) but not the host half: a table of callbacks (`mLockstep`: lock / unlock / signal / wait / addCycles /
useCycles / unusedCycles / unload) that lets one core sleep while the other catches up. mGBA's Qt frontend writes them on top of its core threads; here "asleep" is a flag, because both cores
run on the CALLING thread: `link_run_keys` steps one run-loop slice at a time, always of a core that is awake, and of the one that is behind in emulated time when both are.

One thread, not two, because of a race in the GAME (LeafGreen's src/link.c). A slave goes live inside its serial interrupt; if that lands in the ~100 cycles of LinkMain1 between the state switch
and the status word, the game handles the LAST packet of the previous connection again. After a trade that packet is "ready to close the link", so the slave leaves the next one early: a bad
checksum on the master, "Communication error... turn the power OFF and ON" on both. Whether it lands there depends only on how far apart the two cores are within a frame. With a thread per core
the OS scheduler picked that offset anew for every link (a dice roll, about 1 in 2000 per reconnect); on one thread it is fixed, and `link_align` sets it far from the window.

`link_run(n)` runs every attached core for at least n frames and returns when all are done. Core handles are `pycore_load()` handles of the main binding (its first member is the `struct mCore*`).
"""
import os

import cffi

PREFIX = os.environ.get("MGBA_PREFIX", "/opt/homebrew")
INCLUDE = os.path.join(PREFIX, "include")
LIBDIR = os.path.join(PREFIX, "lib")

ffi = cffi.FFI()
ffi.cdef("""
    int      link_create(void);                          /* 0 = ok */
    void     link_destroy(void);
    int      link_attach(void* pycore);                  /* the node id (0 = master), or -1 */
    int      link_align(int lead_lines);                 /* put core 1 this many scanlines (0-227) ahead of core 0 within the frame; 0 = ok, 1 = not now (a transfer is under way, or not two cores) */
    int      link_run(int frames, int timeout_ms);       /* 0 = ok, 1 = deadlock (both cores asleep) or timed out */
    int      link_run_keys(int frames, int timeout_ms, uint32_t keys0, uint32_t keys1, int hold);   /* the same, each core holding its keys for its own first `hold` frames */
    int      link_attached(void);
    uint32_t link_frame_counter(int id);
    int      link_scanline(int id);
    int      link_mode(int id);                          /* the SIO mode a node's game has selected */
    int      link_restore_state(void* pycore, const char* path);   /* load a state file INCLUDING its cartridge save (the main binding leaves that out on purpose) */
""")

ffi.set_source(
    "game._mgba_link",
    r"""
    #include <mgba/core/core.h>
    #include <mgba/core/lockstep.h>
    #include <mgba/core/timing.h>
    #include <mgba/internal/gba/gba.h>
    #include <mgba/internal/gba/io.h>
    #include <mgba/internal/gba/video.h>
    #include <mgba/internal/gba/sio.h>
    #include <mgba/internal/gba/sio/lockstep.h>
    #include <mgba/core/serialize.h>
    #include <mgba-util/vfs.h>
    #include <fcntl.h>
    #include <stdlib.h>
    #include <string.h>
    #include <time.h>

    typedef struct { struct mCore* core; } PyCoreHead;           /* the main binding's PyCore starts with its core */

    typedef struct {
        struct mCore* core;
        struct GBASIOLockstepNode node;
        int awake, waitReq;          /* waitReq: asleep, until the other core wakes it */
        unsigned waitMask;
        int32_t cyclesPosted;
        int64_t elapsed;             /* emulated cycles run since link_align: which core is behind (a load_state moves the core's own counters, not this) */
    } Player;

    static struct GBASIOLockstep L;
    static Player P[MAX_GBAS];
    static int NP = 0;
    static int created = 0;

    static void ls_lock(struct mLockstep* l)   { (void)l; }      /* one thread: nothing to exclude */
    static void ls_unlock(struct mLockstep* l) { (void)l; }

    /* mCoreThreadWaitFromThread is a REQUEST: it is honoured between run-loop slices, i.e. after the event handler that asked has returned (so a master that waits still posts its cycles to the
       slaves on the lines after wait()). */
    static void sleep_player(Player* p) { p->awake = 0; p->waitReq = 1; }
    static void wake_player(Player* p) { p->awake = 1; p->waitReq = 0; }

    static bool ls_signal(struct mLockstep* l, unsigned mask) {
        (void)l;
        Player* p = &P[0];
        bool woke = false;
        p->waitMask &= ~mask;
        if (!p->waitMask && p->awake < 1) { wake_player(p); woke = true; }
        return woke;
    }
    static bool ls_wait(struct mLockstep* l, unsigned mask) {
        (void)l;
        Player* p = &P[0];
        bool slept = false;
        p->waitMask |= mask;
        if (p->awake > 0) { slept = true; sleep_player(p); }
        return slept;
    }
    static void ls_addCycles(struct mLockstep* l, int id, int32_t cycles) {
        (void)l;
        if (cycles < 0) abort();
        if (!id) {
            for (int i = 1; i < NP; ++i) {
                Player* p = &P[i];
                if (p->node.d.p->mode > SIO_MULTI) continue;
                p->cyclesPosted += cycles;
                if (p->awake < 1) p->node.nextEvent += p->cyclesPosted;
                wake_player(p);
            }
        } else {
            P[id].cyclesPosted += cycles;
        }
    }
    static int32_t ls_useCycles(struct mLockstep* l, int id, int32_t cycles) {
        (void)l;
        Player* p = &P[id];
        p->cyclesPosted -= cycles;
        if (p->cyclesPosted <= 0) sleep_player(p);
        return p->cyclesPosted;
    }
    static int32_t ls_unusedCycles(struct mLockstep* l, int id) { (void)l; return P[id].cyclesPosted; }
    static void ls_unload(struct mLockstep* l, int id) {
        if (id) {
            P[id].cyclesPosted = 0;
            Player* m = &P[0];
            m->waitMask &= ~(1u << id);
            if (!m->waitMask && m->awake < 1) wake_player(m);
        } else {
            for (int i = 1; i < NP; ++i) {
                Player* p = &P[i];
                p->cyclesPosted += ((struct GBASIOLockstep*)l)->players[0]->eventDiff;
                if (p->awake < 1) { p->node.nextEvent += p->cyclesPosted; wake_player(p); }
            }
        }
    }

    int link_create(void) {
        if (created) return 1;
        memset(P, 0, sizeof P);
        NP = 0;
        mLockstepInit(&L.d);
        GBASIOLockstepInit(&L);
        L.d.context = NULL;
        L.d.lock = ls_lock;  L.d.unlock = ls_unlock;
        L.d.signal = ls_signal;  L.d.wait = ls_wait;
        L.d.addCycles = ls_addCycles;  L.d.useCycles = ls_useCycles;  L.d.unusedCycles = ls_unusedCycles;  L.d.unload = ls_unload;
        created = 1;
        return 0;
    }
    void link_destroy(void) {
        /* A core may outlive the link (the main runtime's does): take our drivers out of its SIO first (NULL unloads + deinits the old driver and clears activeDriver), then detach the nodes. */
        for (int i = 0; i < NP; ++i) {
            struct GBA* gba = (struct GBA*) P[i].core->board;
            GBASIOSetDriver(&gba->sio, NULL, SIO_MULTI);
            GBASIOSetDriver(&gba->sio, NULL, SIO_NORMAL_32);
        }
        for (int i = 0; i < NP; ++i) GBASIOLockstepDetachNode(&L, &P[i].node);
        NP = 0; created = 0;
    }
    int link_attach(void* h) {
        if (!created || NP >= MAX_GBAS || !h) return -1;
        struct mCore* core = ((PyCoreHead*)h)->core;
        Player* p = &P[NP];
        memset(p, 0, sizeof *p);
        p->core = core;
        p->awake = 1;
        GBASIOLockstepNodeCreate(&p->node);
        if (!GBASIOLockstepAttachNode(&L, &p->node)) return -1;
        struct GBA* gba = (struct GBA*) core->board;
        GBASIOSetDriver(&gba->sio, &p->node.d, SIO_MULTI);
        GBASIOSetDriver(&gba->sio, &p->node.d, SIO_NORMAL_32);
        return NP++;
    }
    static struct mTiming* timing_of(Player* p) { return &((struct GBA*) p->core->board)->timing; }
    static int scanline_of(Player* p) { return ((struct GBA*) p->core->board)->memory.io[REG_VCOUNT >> 1] & 0xFF; }
    /* Run core 1 ALONE until it is `lead` scanlines ahead of core 0 within the frame, its lockstep event parked meanwhile. Less than a frame, and never during a transfer. */
    int link_align(int lead) {
        if (NP != 2 || L.d.transferActive != TRANSFER_IDLE || lead < 0 || lead >= VIDEO_VERTICAL_TOTAL_PIXELS) return 1;
        Player* p = &P[1];
        struct mTiming* t = timing_of(p);
        int want = (scanline_of(&P[0]) + lead) % VIDEO_VERTICAL_TOTAL_PIXELS;
        int scheduled = mTimingIsScheduled(t, &p->node.event);
        int32_t when = scheduled ? (int32_t)(p->node.event.when - mTimingCurrentTime(t)) : 0;
        if (scheduled) mTimingDeschedule(t, &p->node.event);
        uint32_t from = (uint32_t) mTimingCurrentTime(t);
        while (scanline_of(p) != want && (uint32_t) mTimingCurrentTime(t) - from < 2 * VIDEO_TOTAL_LENGTH) p->core->step(p->core);
        if (scheduled) mTimingSchedule(t, &p->node.event, when > 0 ? when : 0);
        P[0].elapsed = P[1].elapsed = 0;
        return scanline_of(p) != want;
    }
    static long ms_since(const struct timespec* t0) {
        struct timespec t;
        clock_gettime(CLOCK_MONOTONIC, &t);
        return (t.tv_sec - t0->tv_sec) * 1000 + (t.tv_nsec - t0->tv_nsec) / 1000000;
    }
    /* A core that has run its frames KEEPS RUNNING until every core has: its partner may be asleep waiting for it (a transfer in progress). */
    int link_run_keys(int frames, int timeout_ms, uint32_t keys0, uint32_t keys1, int hold) {
        uint32_t start[MAX_GBAS], keys[MAX_GBAS] = {keys0, keys1};
        struct timespec t0;
        unsigned slices = 0;
        int failed = 0;
        clock_gettime(CLOCK_MONOTONIC, &t0);
        for (int i = 0; i < NP; ++i) { start[i] = P[i].core->frameCounter(P[i].core); if (keys[i]) P[i].core->setKeys(P[i].core, keys[i]); }
        for (;;) {
            Player* next = NULL;
            int done = 1;
            for (int i = 0; i < NP; ++i) {
                struct mCore* core = P[i].core;
                int32_t ran = (int32_t)(core->frameCounter(core) - start[i]);
                if (ran < frames) done = 0;
                if (keys[i] && ran >= hold) { core->setKeys(core, 0); keys[i] = 0; }
                if (!P[i].waitReq && (!next || P[i].elapsed < next->elapsed)) next = &P[i];
            }
            if (done) break;
            if (!next || (!(++slices & 0xFFF) && ms_since(&t0) > timeout_ms)) { failed = 1; break; }      /* everyone asleep: nobody is left to wake them */
            uint32_t before = (uint32_t) mTimingCurrentTime(timing_of(next));
            next->core->runLoop(next->core);
            next->elapsed += (int32_t)((uint32_t) mTimingCurrentTime(timing_of(next)) - before);
        }
        for (int i = 0; i < NP; ++i) if (keys[i]) P[i].core->setKeys(P[i].core, 0);
        return failed;
    }
    int link_run(int frames, int timeout_ms) { return link_run_keys(frames, timeout_ms, 0, 0, 0); }
    int link_attached(void) { return NP; }
    uint32_t link_frame_counter(int id) { return (id >= 0 && id < NP) ? (uint32_t) P[id].core->frameCounter(P[id].core) : 0; }
    int link_mode(int id) { return (id >= 0 && id < NP) ? (int) P[id].node.mode : -1; }
    int link_scanline(int id) { return (id >= 0 && id < NP) ? scanline_of(&P[id]) : -1; }
    int link_restore_state(void* h, const char* path) {
        struct VFile* vf = VFileOpen(path, O_RDONLY);
        if (!vf) return 0;
        int ok = mCoreLoadStateNamed(((PyCoreHead*)h)->core, vf, SAVESTATE_ALL);
        vf->close(vf);
        return ok;
    }
    """,
    include_dirs=[INCLUDE],
    library_dirs=[LIBDIR],
    libraries=["mgba"],
    extra_link_args=[f"-Wl,-rpath,{LIBDIR}"],
)

if __name__ == "__main__":
    ffi.compile(verbose=True)
    print("built game/_mgba_link")
