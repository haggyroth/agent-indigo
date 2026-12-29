"""Build the two-core link-cable binding (cffi) — a PROTOTYPE for #363 (a trade partner for trade evolutions).

    python -m game._mgba_link_build        # compiles game/_mgba_link*.so (separate from the main binding on purpose)

libmgba ships the cable protocol (the SIO lockstep "coordinator" and its drivers, exported, internal headers installed) but not the host half: two callbacks (`mLockstepUser`: sleep / wake) that stop
one core while the other catches up. mGBA's Qt frontend writes them on top of its core threads; here "asleep" is a flag, because both cores run on the CALLING thread: `link_run_keys` steps one
run-loop slice at a time, always of a core that is awake, and of the one that is behind in emulated time when both are. This is libmgba 0.11's API; 0.10's was a different one and is not supported.

One thread, not two, because of a race in the GAME (LeafGreen's src/link.c). A slave goes live inside its serial interrupt; if that lands in the ~100 cycles of LinkMain1 between the state switch
and the status word, the game handles the LAST packet of the previous connection again. After a trade that packet is "ready to close the link", so the slave leaves the next one early: a bad
checksum on the master, "Communication error... turn the power OFF and ON" on both. Whether it lands there depends only on how far apart the two cores are within a frame. With a thread per core
the OS scheduler picked that offset anew for every link (a dice roll, about 1 in 2000 per reconnect); on one thread it is fixed, and `link_align` sets it far from the window.

The cable is unplugged around anything that moves a core outside `link_run` (`link_unplug`, then `link_align`, which plugs it back): loading a state clears the core's timers, the driver's among
them, and the lockstep would never run again.

`link_run(n)` runs every attached core for at least n frames and returns when all are done. Core handles are `pycore_load()` handles of the main binding (its first member is the `struct mCore*`).
"""
import cffi

from game._mgba_build import INCLUDE, LIBDIR, PREAMBLE

ffi = cffi.FFI()
ffi.cdef("""
    int      link_create(void);                          /* 0 = ok */
    void     link_destroy(void);
    int      link_attach(void* pycore);                  /* the node id (0 = master), or -1 */
    void     link_unplug(void);                          /* take the cable out of every attached core; link_align puts it back */
    int      link_align(int lead_lines);                 /* put core 1 this many scanlines (0-227) ahead of core 0 within the frame and plug the cable in; 0 = ok, 1 = not done (a transfer is under way, not two cores, or the scanline was not reached) */
    int      link_run(int frames, int timeout_ms);       /* 0 = ok, 1 = deadlock (both cores asleep) or timed out */
    int      link_run_keys(int frames, int timeout_ms, uint32_t keys0, uint32_t keys1, int hold);   /* the same, each core holding its keys for its own first `hold` frames */
    int      link_attached(void);
    uint32_t link_frame_counter(int id);
    int      link_scanline(int id);
    int      link_mode(int id);                          /* the SIO mode a node's game has selected (-1: no cable) */
    int      link_restore_state(void* pycore, const char* path);   /* load a state file INCLUDING its cartridge save (the main binding leaves that out on purpose) */
""")

ffi.set_source(
    "game._mgba_link",
    PREAMBLE + r"""
    #include <mgba/core/core.h>
    #include <mgba/core/lockstep.h>
    #include <mgba/core/timing.h>
    #include <mgba/core/serialize.h>
    #include <mgba/gba/interface.h>
    #include <mgba/internal/gba/video.h>
    #include <mgba/internal/gba/sio.h>
    #include <mgba/internal/gba/sio/lockstep.h>
    #include <mgba-util/vfs.h>
    #include <fcntl.h>
    #include <string.h>
    #include <time.h>

    #define NODES 2                                              /* the Cable Club trade is two players */
    #define REG_VCOUNT_ADDRESS 0x04000006

    typedef struct { struct mCore* core; } PyCoreHead;           /* the main binding's PyCore starts with its core */

    typedef struct {
        struct mLockstepUser user;   /* FIRST: the callbacks are handed this pointer */
        struct GBASIOLockstepDriver driver;
        struct mCore* core;
        int id;                      /* the node id the coordinator gave it */
        int asleep;
        int64_t elapsed;             /* emulated cycles run since link_align: which core is behind */
    } Player;

    static struct GBASIOLockstepCoordinator C;
    static Player P[NODES];
    static int NP = 0;
    static int created = 0;
    static int plugged = 0;          /* how many of P have the cable in */

    /* The coordinator calls these from inside the core it is putting to sleep or waking, and ends that core's run-loop slice itself. */
    static void user_sleep(struct mLockstepUser* u) { ((Player*)u)->asleep = 1; }
    static void user_wake(struct mLockstepUser* u)  { ((Player*)u)->asleep = 0; }
    static int  user_requested_id(struct mLockstepUser* u) { return (int)((Player*)u - P); }       /* the order of attaching: core 0 is the master */
    static void user_id_changed(struct mLockstepUser* u, int id) { ((Player*)u)->id = id; }

    static int plug(Player* p) {
        memset(&p->driver, 0, sizeof p->driver);
        p->asleep = 0;
        GBASIOLockstepDriverCreate(&p->driver, &p->user);
        GBASIOLockstepCoordinatorAttach(&C, &p->driver);
        p->core->setPeripheral(p->core, mPERIPH_GBA_LINK_PORT, &p->driver.d);
        if (!p->driver.d.p) return 0;                           /* the core did not take it */
        ++plugged;
        return 1;
    }
    void link_unplug(void) {
        if (!plugged) return;
        for (int i = plugged - 1; i >= 0; --i) P[i].core->setPeripheral(P[i].core, mPERIPH_GBA_LINK_PORT, NULL);
        plugged = 0;
        GBASIOLockstepCoordinatorDeinit(&C);                    /* every link starts from a new coordinator */
        GBASIOLockstepCoordinatorInit(&C);
    }

    int link_create(void) {
        if (created) return 1;
        memset(P, 0, sizeof P);
        NP = 0; plugged = 0;
        GBASIOLockstepCoordinatorInit(&C);
        created = 1;
        return 0;
    }
    void link_destroy(void) {
        /* A core may outlive the link (the main runtime's does): take our drivers out of its SIO before their memory is reused. */
        if (!created) return;
        link_unplug();
        GBASIOLockstepCoordinatorDeinit(&C);
        NP = 0; created = 0;
    }
    int link_attach(void* h) {
        if (!created || NP >= NODES || plugged != NP || !h) return -1;
        Player* p = &P[NP];
        memset(p, 0, sizeof *p);
        p->core = ((PyCoreHead*)h)->core;
        p->user.sleep = user_sleep;
        p->user.wake = user_wake;
        p->user.requestedId = user_requested_id;
        p->user.playerIdChanged = user_id_changed;
        if (!plug(p)) return -1;
        ++NP;
        return p->id;
    }
    static int scanline_of(Player* p) { return p->core->busRead16(p->core, REG_VCOUNT_ADDRESS) & 0xFF; }
    /* Run core 1 ALONE until it is `lead` scanlines ahead of core 0 within the frame, with the cable out (the lockstep would hold it back). Less than a frame, and never during a transfer.
       Plugging in afterwards keeps the offset: the coordinator counts each core's time from the moment it was plugged. */
    int link_align(int lead) {
        if (NP != NODES || (plugged && C.transferActive) || lead < 0 || lead >= VIDEO_VERTICAL_TOTAL_PIXELS) return 1;
        link_unplug();
        Player* p = &P[1];
        int want = (scanline_of(&P[0]) + lead) % VIDEO_VERTICAL_TOTAL_PIXELS;
        uint32_t from = (uint32_t) mTimingCurrentTime(p->core->timing);
        while (scanline_of(p) != want && (uint32_t) mTimingCurrentTime(p->core->timing) - from < 2 * VIDEO_TOTAL_LENGTH) p->core->step(p->core);
        int missed = scanline_of(p) != want;
        for (int i = 0; i < NP; ++i) {
            P[i].elapsed = 0;
            if (!plug(&P[i])) return 1;
        }
        return missed;
    }
    static long ms_since(const struct timespec* t0) {
        struct timespec t;
        clock_gettime(CLOCK_MONOTONIC, &t);
        return (t.tv_sec - t0->tv_sec) * 1000 + (t.tv_nsec - t0->tv_nsec) / 1000000;
    }
    /* A core that has run its frames KEEPS RUNNING until every core has: its partner may be asleep waiting for it (a transfer in progress). */
    int link_run_keys(int frames, int timeout_ms, uint32_t keys0, uint32_t keys1, int hold) {
        uint32_t start[NODES], keys[NODES] = {keys0, keys1};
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
                if (!P[i].asleep && (!next || P[i].elapsed < next->elapsed)) next = &P[i];
            }
            if (done) break;
            if (!next || (!(++slices & 0xFFF) && ms_since(&t0) > timeout_ms)) { failed = 1; break; }      /* everyone asleep: nobody is left to wake them */
            uint32_t before = (uint32_t) mTimingCurrentTime(next->core->timing);
            next->core->runLoop(next->core);
            next->elapsed += (int32_t)((uint32_t) mTimingCurrentTime(next->core->timing) - before);
        }
        for (int i = 0; i < NP; ++i) if (keys[i]) P[i].core->setKeys(P[i].core, 0);
        return failed;
    }
    int link_run(int frames, int timeout_ms) { return link_run_keys(frames, timeout_ms, 0, 0, 0); }
    int link_attached(void) { return NP; }
    uint32_t link_frame_counter(int id) { return (id >= 0 && id < NP) ? (uint32_t) P[id].core->frameCounter(P[id].core) : 0; }
    int link_mode(int id) { return (id >= 0 && id < plugged) ? (int) P[id].driver.d.p->mode : -1; }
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
