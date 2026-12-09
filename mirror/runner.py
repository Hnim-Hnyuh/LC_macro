import random, threading, time
import limbus_macro as lm
from mirror.cfg import MirrorLogger
from mirror.handlers import HANDLERS, RunCtx
from mirror.screens import classify, read_floor

def safe_rand_worker(done_ev, tap_safe, log_fn):
    while not done_ev.wait(random.uniform(60, 120)):
        if lm.stop_ev.is_set() or done_ev.is_set():
            return
        if not tap_safe.is_set():
            continue
        try:
            lm.tap_random(lm.get_rect(), (1, 3), (0.05, 0.2), log_fn, "Safe random tap")
        except Exception as e:
            log_fn(f"safe_rand_worker err: {e}")

def run_mirror(mcfg, gui_log=None, on_status=None):
    logger = MirrorLogger(gui_log, save_debug_png=mcfg.get("save_debug_png", True))
    tap_safe, done_ev = threading.Event(), threading.Event()
    ctx = RunCtx(mcfg, logger, tap_safe)
    total_runs = max(1, int(mcfg.get("runs", 1)))
    unk_lim = float(mcfg.get("unknown_timeout", 20))
    same_lim = float(mcfg.get("same_state_timeout", 60))
    hard_cap = float(mcfg.get("max_runtime_min", 60)) * 60.0
    tick = max(0.5, float(mcfg.get("tick_sec", 0.5)))

    if not ctx.dry:
        threading.Thread(
            target=safe_rand_worker,
            args=(done_ev, tap_safe, lambda m: logger.log(0, ctx.floor, "SAFE_RAND", m)),
            daemon=True,
        ).start()

    t0 = time.time()
    try:
        rect = lm.get_rect(focus=not ctx.dry)
        lm.scan_screen_profile(rect, lambda m: logger.log(1, ctx.floor, "RUNNER", m))
        for run_i in range(1, total_runs + 1):
            ctx.run_idx, ctx.floor, ctx.done_run, ctx.claimed = run_i, 1, False, False
            last_st, same_since, unk_since, fails = None, time.time(), None, 0
            logger.log(1, ctx.floor, "RUNNER", f"Start run {run_i}/{total_runs} dry={ctx.dry} resume={mcfg.get('start_from_current')}")
            while not lm.stop_ev.is_set() and not ctx.done_run:
                now = time.time()
                if now - t0 > hard_cap:
                    logger.error(0, ctx.floor, last_st or "UNKNOWN", f"Hard runtime cap {hard_cap/60:.0f}m exceeded")
                    return False
                rect = lm.get_rect()
                lm.scan_screen_profile(rect, lambda m: logger.log(1, ctx.floor, "RUNNER", m))
                fr = lm.grab(rect)
                st, step, name, pt, sc = classify(fr, last_st, rect)
                if on_status:
                    on_status(f"Run {run_i}/{total_runs} F{ctx.floor} {st}")
                if st == "THEME_PACK":
                    rf = read_floor(fr, rect)
                    if rf:
                        ctx.floor = rf
                if st in ("LOADING", "BATTLE"):
                    tap_safe.set()
                else:
                    tap_safe.clear()
                    if ctx.in_load:
                        ctx.in_load = False
                        # Wait 0.5-1.0s after leaving NOW LOADING so next screen finishes animating
                        if not ctx.dry:
                            lm.sleep(random.uniform(0.5, 1.0))
                            fr = lm.grab(rect)
                            st, step, name, pt, sc = classify(fr, last_st, rect)
                if st == "UNKNOWN":
                    unk_since = unk_since or now
                    if now - unk_since > unk_lim:
                        logger.error(0, ctx.floor, st, f"Unknown screen > {unk_lim}s", fr)
                        return False
                    lm.sleep(tick)
                    continue
                unk_since = None
                if st == last_st:
                    if now - same_since > same_lim:
                        logger.error(step, ctx.floor, st, f"Stuck in {st} > {same_lim}s", fr)
                        return False
                else:
                    if st != "MAP":
                        ctx.map_zoomed = False
                        ctx.map_panned = False
                    last_st, same_since = st, now
                if ctx.claimed and st in ("MAIN", "DRIVE", "DUNGEON_SELECT"):
                    logger.log(52, ctx.floor, st, f"Finished run {run_i}/{total_runs}")
                    ctx.done_run = True
                    break
                t_h = time.time()
                ok = HANDLERS[st](ctx, fr, rect, step, st, name, pt, sc)
                if st == "BATTLE" or (ok and (time.time() - t_h) >= 10.0):
                    same_since = time.time()
                if ok:
                    fails = 0
                else:
                    fails += 1
                    if fails >= 3:
                        logger.error(step, ctx.floor, st, "3 consecutive handler failures", fr)
                        return False
                if ctx.dry:
                    logger.log(step, ctx.floor, st, "Dry-run single tick done")
                    return True
                lm.sleep(tick)
        logger.log(52, ctx.floor, "RUNNER", f"Completed {total_runs} run(s)")
        return True
    finally:
        tap_safe.clear()
        done_ev.set()
