import os, random, time
import cv2
from core.state import ASSETS_DIR, BASE, TEAM_MARKS, click_lock, last_scale, last_score, stop_ev
from core.capture import find, get_rect, grab, grab_raw, req, wait_find
from core.input import click, drag, jitter_pt, move_abs, press_key, sleep, tap_random

def _team_list_geom(hdr_y, rect_h):
    """Compute TEAMS list geometry proportionally to client height (39.8px/slot at 814px height)."""
    sh = rect_h * (39.8 / 814.0)
    y0 = hdr_y + 0.70 * sh
    return y0, sh, y0 + 0.35 * sh, y0 + 5.65 * sh, 3.0

def select_team(tid, log):
    tid = max(0, min(39, int(tid)))
    rect = get_rect(focus=True)
    roi = (0, 0, int(rect[2] * 0.22), rect[3])
    hdr = req(wait_find("teams_hdr", 5, log=log, raw=True, roi=roi), "teams_hdr", "team", log)
    if not hdr:
        return False
    lm_thr = 0.78
    tx = hdr[0]
    y0, sh, y_min, y_max, step_slots = _team_list_geom(hdr[1], rect[3])
    m_id, m_name = min(TEAM_MARKS, key=lambda m: abs(m[0] - tid))

    def vis_mark(fr):
        for mid, mn in TEAM_MARKS:
            pt = find(mn, lm_thr, log=log, frame=fr, rect=rect, raw=True, roi=roi)
            if pt:
                return mid, pt
        return None, None

    fr = grab_raw(rect)
    mpt = find(m_name, lm_thr, log=log, frame=fr, rect=rect, raw=True, roi=roi)
    cur_m = m_id if mpt else vis_mark(fr)[0]
    if not mpt and (cur_m is None or (m_id == 0 and cur_m != 0)):
        for _ in range(16):
            if stop_ev.is_set():
                return False
            mpt = find(m_name, lm_thr, log=log, frame=fr, rect=rect, raw=True, roi=roi)
            if mpt:
                cur_m = m_id
                break
            if find("teams/lm_0", lm_thr, log=log, frame=fr, rect=rect, raw=True, roi=roi):
                cur_m = 0
                break
            drag(tx, int(y0 + sh * 1.5), tx, int(y0 + sh * (1.5 + step_slots)), 0.28, hold=0.18)
            fr = grab_raw(rect)
        else:
            cur_m, _ = vis_mark(fr)
    if not mpt:
        mpt = find(m_name, lm_thr, log=log, frame=fr, rect=rect, raw=True, roi=roi)
    if not mpt:
        down = True if cur_m is None else (m_id > cur_m)
        y_a, y_b = (int(y0 + sh * (1.5 + step_slots)), int(y0 + sh * 1.5)) if down else (int(y0 + sh * 1.5), int(y0 + sh * (1.5 + step_slots)))
        stop_lm = "teams/lm_39" if down else "teams/lm_0"
        for _ in range(18):
            if stop_ev.is_set():
                return False
            drag(tx, y_a, tx, y_b, 0.35, hold=0.30)
            fr = grab_raw(rect)
            mpt = find(m_name, lm_thr, log=log, frame=fr, rect=rect, raw=True, roi=roi)
            if mpt or find(stop_lm, lm_thr, log=log, frame=fr, rect=rect, raw=True, roi=roi):
                break
    if not req(mpt, m_name, "team", log):
        return False
    ty = mpt[1] + (tid - m_id) * sh
    for _ in range(2):
        if y_min <= ty <= y_max:
            break
        sgn = 1 if ty > y_max else -1
        dy = min(sh * step_slots, abs(ty - (y0 + sh * 3.0)))
        ya = int(y0 + sh * (4.5 if sgn > 0 else 1.5))
        drag(tx, ya, int(ya - sgn * dy), 0.35, hold=0.30)
        nm = find(m_name, lm_thr, log=log, frame=grab_raw(rect), rect=rect, raw=True, roi=roi)
        ty = (nm[1] + (tid - m_id) * sh) if nm else (ty - sgn * dy)
    base_y = int(max(y_min, min(y_max, ty)))
    jtx, jty = jitter_pt("team_slot", tx, base_y, rect)
    jty = int(max(y_min, min(y_max, jty)))
    click(jtx, jty, delay=0.5, label="team_slot")
    log(f"Selected Team ID #{tid} (via landmark #{m_id})")
    return True

def deploy_sinners(order_ids, log):
    if not order_ids:
        log("No sinners selected")
        return False
    rect = get_rect(focus=True)
    fr = grab(rect)
    sx, sy = rect[2] / BASE[0], rect[3] / BASE[1]
    cs, rs, dx, dy = 167.2 * sx, 251.0 * sy, int(-60 * sx), int(105 * sy)
    found = {i: (pt, last_score.get(f"sinners/s{i}", 0.0)) for i in range(12) if (pt := find(f"sinners/s{i}", 0.72, log=log, frame=fr, rect=rect))}
    if not found:
        log("Abort deploy: no sinner logo found")
        return False
    ai, (apt, _) = max(found.items(), key=lambda kv: kv[1][1])
    gx0, gy0 = apt[0] - (ai % 6) * cs, apt[1] - (ai // 6) * rs
    for idx, sid in enumerate(order_ids):
        if stop_ev.is_set():
            return False
        lx, ly = found[sid][0] if sid in found and found[sid][1] >= 0.78 else (int(round(gx0 + (sid % 6) * cs)), int(round(gy0 + (sid // 6) * rs)))
        with click_lock:
            move_abs(lx, ly)
            sleep(0.08)
        click(lx + dx, ly + dy, delay=random.uniform(0.15, 0.3))
        log(f"Deployed Sinner #{sid + 1} (order {idx + 1})")
    return True

WINRATE_TO_ENTER_DELAY = (0.5, 0.8)

def _battle_entered(fr_raw, fr_b, rect, log=None):
    """Return True if battle UI is visible via << MAX, Win Rate, or mid-turn || Pause."""
    return bool(
        find("battle_max", 0.72, log=log, frame=fr_raw, rect=rect, raw=True)
        or find("mirror/battle_max", 0.72, log=log, frame=fr_b, rect=rect)
        or find("win_rate", 0.74, log=log, frame=fr_raw, rect=rect, raw=True)
        or find("win_rate", 0.74, log=log, frame=fr_b, rect=rect)
        or find("mirror/battle_pause", 0.76, log=log, frame=fr_b, rect=rect, roi=(1350, 0, 1460, 100))
    )

def combat_loop(log, timeout=1200, exit_check=None, turn_timeout=240):
    log("Waiting for battle screen (<< MAX)...")
    rect = get_rect(focus=True)
    in_load, load_left = False, 0
    t_battle = time.time()
    t_last_act = t_battle

    def handle_loading(fr_1532):
        nonlocal in_load, load_left
        if find("now_loading", 0.72, log=log, frame=fr_1532, rect=rect):
            if not in_load:
                in_load, load_left = True, random.randint(1, 2)
            if load_left > 0:
                tap_random(
                    rect, (2, 5), (0.1, 0.2), log, "Now Loading tap",
                    zone=(0.18, 0.52, 0.08, 0.22),
                    stop_if=lambda: not find("now_loading", 0.72, rect=rect),
                )
                load_left -= 1
                sleep(0.6)
            else:
                sleep(0.5)
            return True
        in_load = False
        return False

    end, entered = time.time() + 45, False
    while time.time() < end and not stop_ev.is_set():
        fr_raw = grab_raw(rect)
        fr_b = cv2.resize(fr_raw, BASE)
        if _battle_entered(fr_raw, fr_b, rect, log=log):
            entered = True
            break
        if exit_check and (ex := exit_check(fr_b, rect)):
            log(f"Battle already ended -> {ex}")
            return ex
        if not handle_loading(fr_b):
            sleep(0.4)
    if not req(entered, "battle_max", "combat", log):
        return False
    log("Battle started (<< MAX / Win Rate detected)")
    in_load, turn = False, 0
    t_last_act = time.time()

    while not stop_ev.is_set():
        now = time.time()
        if now - t_battle > timeout:
            log(f"Abort combat: timeout > {timeout}s")
            return "timeout"
        if now - t_last_act > turn_timeout:
            log(f"Abort combat: turn stall > {turn_timeout}s")
            return "timeout"
        fr_raw = grab_raw(rect)
        fr_b = cv2.resize(fr_raw, BASE)
        if handle_loading(fr_b):
            t_last_act = time.time()
            continue
        if exit_check and (ex := exit_check(fr_b, rect)):
            log(f"Battle ended -> {ex}")
            return ex
        if find("victory", 0.78, log=log, frame=fr_raw, rect=rect, raw=True):
            log("Victory detected!")
            pt = req(wait_find("victory_confirm", 6, 0.72, log=log) or wait_find("confirm", 3, 0.72, log=log), "victory_confirm", "victory", log)
            if not pt:
                return False
            pt = jitter_pt("victory_confirm", *pt, rect)
            click(*pt, random.randint(1, 5), label="victory_confirm")
            log("Victory confirmed")
            in_load = False
            for _ in range(4):
                sleep(0.5)
                if not handle_loading(grab(rect)):
                    break
            return "victory"
        wr = find("win_rate", 0.74, log=log, frame=fr_raw, rect=rect, raw=True) or find("win_rate", 0.74, log=log, frame=fr_b, rect=rect)
        if wr:
            turn += 1
            sleep(random.uniform(2.0, 4.0))
            with click_lock:
                press_key("p")
            sleep(random.uniform(*WINRATE_TO_ENTER_DELAY))
            bs_tpl = "mirror/battle_start" if os.path.exists(os.path.join(ASSETS_DIR, "mirror/battle_start.png")) else "battle_start"
            bst = wait_find(bs_tpl, 2.5, 0.75, log=log, raw=True)
            if not bst:
                click(*wr, delay=0.35)
                bst = wait_find(bs_tpl, 2.5, 0.75, log=log, raw=True)
            if bst:
                with click_lock:
                    press_key("enter")
                sleep(0.4)
                if find(bs_tpl, 0.75, log=log, raw=True):
                    click(bst[0], bst[1] + int(55 * last_scale.get(bs_tpl, 1.0)), delay=0.3)
                log(f"Turn {turn}: Win Rate (P) -> Start (Enter)")
                t_last_act = time.time()
                sleep(1.5)
                if turn > 1 and random.random() < 0.2:
                    tap_random(rect, (2, 5), (0.1, 0.2), log, "Mid-battle tap")
                continue
        sleep(0.5)
    return False

def run_battle(tid, order_ids, log):
    if not select_team(tid, log):
        return False
    sleep(0.3)
    if find("selected_banner", 0.80, log=log, raw=True):
        log("Sinners already selected, skip deploy")
    elif not deploy_sinners(order_ids, log):
        return False
    pt = req(wait_find("to_battle", 5, 0.78, log=log, raw=True), "to_battle", "battle", log)
    if not pt:
        return False
    click(*pt)
    log("Clicked To Battle!")
    return combat_loop(log)
