import random, re, time
import cv2
from core import state as st_mod
from core.state import BASE, STATE_PATH, click_lock, load_state, save_json, stop_ev
from core.capture import find, get_rect, grab, load_tpl, req, wait_find
from core.input import click, jitter_pt, move_abs, press_key, scroll, sleep, tap_random, wait_click

def rand_worker(done_ev, log):
    while not done_ev.wait(random.uniform(60, 120)):
        if stop_ev.is_set():
            return
        try:
            if not done_ev.is_set():
                tap_random(get_rect(), (1, 3), (0.05, 0.2), log, "Random click")
        except Exception:
            pass

def dismiss(log):
    sleep(2)
    rect = get_rect()
    ok = find("result_ok", log=log, rect=rect)
    click(*ok) if ok else click(rect[0] + rect[2] // 2, rect[1] + rect[3] // 2)

def _read_daily_count(frame):
    """Read 'X/10' Daily Count on the Use Lunacy modal via OCR; returns int X or None."""
    try:
        from mirror import ocr
        lines = ocr.read_lines(frame, (680, 240, 1100, 460), min_conf=0.50)
    except Exception:
        return None
    for txt, _, _ in lines:
        m = re.search(r"(\d+)\s*/\s*10", txt)
        if m:
            val = int(m.group(1))
            if 0 <= val <= 10:
                return val
    return None

def charge(n, log):
    while not stop_ev.is_set():
        st = load_state()
        if st["charges"] >= n:
            log(f"Charge limit reached ({st['charges']}/{n})")
            break
        rect = get_rect()
        fr = grab(rect)
        if not find("recharge_text", log=log, frame=fr, rect=rect):
            if not find("tab_lunacy", log=log, frame=fr, rect=rect):
                wait_click("energy_bar", log=log)
            try:
                wait_click("tab_lunacy", log=log)
            except Exception as e:
                return log(f"Abort charge: {e}")
        if not req(wait_find("recharge_text", 4, log=log), "recharge_text", "charge", log):
            return
        rect = get_rect()
        fr = grab(rect)
        dc = _read_daily_count(fr)
        if dc is not None:
            if dc > st["charges"]:
                st["charges"] = dc
                save_json(STATE_PATH, st)
                st_mod.on_state()
            if dc >= n:
                log(f"Daily Count {dc}/10 reached (limit {n}), stop charging")
                break
        elif n <= 2 and find("daily_count_2", 0.83, log=log, frame=fr, rect=rect):
            st["charges"] = max(st["charges"], 2)
            save_json(STATE_PATH, st)
            st_mod.on_state()
            log("Daily Count 2/10 reached, stop charging")
            break
        wait_click("confirm", log=log, clicks=1)
        sleep(1.5)
        dc_after = _read_daily_count(grab(get_rect()))
        if dc_after is not None and dc is not None and dc_after <= dc:
            sleep(0.8)
            dc_after = _read_daily_count(grab(get_rect()))
            if dc_after is not None and dc_after <= dc:
                log(f"Abort charge: Daily Count stayed {dc_after}/10 after confirm")
                break
        st["charges"] = max(st["charges"] + 1, dc_after) if dc_after is not None else st["charges"] + 1
        save_json(STATE_PATH, st)
        log(f"Charged ({st['charges']}/{n})")
        st_mod.on_state()
    if stop_ev.is_set():
        return
    rect = get_rect()
    fr = grab(rect)
    if find("tab_modules", log=log, frame=fr, rect=rect):
        wait_click("tab_modules", log=log)
    elif not find("btn_max", log=log, frame=fr, rect=rect):
        wait_click("energy_bar", log=log)
    if wait_find("btn_max", 4, log=log):
        wait_click("btn_max", log=log)
        wait_click("confirm", log=log, clicks=1)
        sleep(1.5)
        log("Assembled all Enkephalin Modules")
    else:
        log(f"Skip assemble: btn_max not found (best={st_mod.last_score.get('btn_max')})")
        with click_lock:
            press_key("escape")
        sleep(0.5)

def skip10(n, log):
    for i in range(n):
        if stop_ev.is_set():
            return
        pts = find("skip_battle", all=True, log=log)
        if not pts:
            wait_click("drive", log=log)
            wait_click("luxcavation", log=log)
            p = wait_find("exp_tab", 2, log=log)
            if p:
                click(*p)
            pts = wait_find("skip_battle", 8, all=True, log=log)
        if not req(pts, "skip_battle", "skip10", log):
            return
        click(*jitter_pt("skip_battle", *max(pts, key=lambda p: p[0]), get_rect()), label="skip_battle")
        try:
            wait_click("confirm", log=log)
        except TimeoutError as e:
            return log(f"Abort skip10: {e}")
        dismiss(log)
        log(f"Skip10 {i + 1}/{n}")

def find_diff_lv60(log=None, frame=None, rect=None):
    rect = rect or get_rect()
    tpl = load_tpl("diff_lv60", log)
    if tpl is None:
        return None
    fr = grab(rect) if frame is None else frame
    cands = find("diff_lv60", 0.82, all=True, log=log, frame=fr, rect=rect) or []
    th, tw = tpl.shape[:2]
    d1, d2 = int(tw * 0.44), int(tw * 0.72)
    dig6 = tpl[:, d1:d2]
    best_pt, best_d6 = None, 0.85
    for pt in cands:
        bx = int((pt[0] - rect[0]) * BASE[0] / rect[2])
        by = int((pt[1] - rect[1]) * BASE[1] / rect[3])
        x0, y0 = max(0, bx - tw // 2 - 4), max(0, by - th // 2 - 4)
        x1, y1 = min(BASE[0], bx + tw // 2 + 4), min(BASE[1], by + th // 2 + 4)
        patch = fr[y0:y1, x0:x1]
        if patch.shape[0] < dig6.shape[0] or patch.shape[1] < dig6.shape[1]:
            continue
        mv = float(cv2.minMaxLoc(cv2.matchTemplate(patch, dig6, cv2.TM_CCOEFF_NORMED))[1])
        if mv >= best_d6:
            best_d6, best_pt = mv, pt
    return best_pt

def thread(n, log):
    rect = get_rect()
    fr = grab(rect)
    if not any(find(k, log=log, bright=35 if k == "thread_skip_battle" else 0, frame=fr, rect=rect) for k in ("thread_tab", "exp_tab", "thread_skip_battle")):
        wait_click("drive", 2, log=log)
        wait_click("luxcavation", log=log)
    p = wait_find("thread_tab", 3, log=log)
    if p:
        click(*p)
    pt = req(wait_find("thread_skip_battle", 8, log=log, bright=35), "thread_skip_battle", "thread", log)
    if not pt:
        return
    if n > 1:
        cbs = req(wait_find("consecutive_battle", 4, all=True, log=log), "consecutive_battle", "thread", log)
        if not cbs:
            return
        click(*min(cbs, key=lambda c: abs(c[0] - pt[0])))
        bp = req(wait_find("btn_plus", 4, log=log), "btn_plus", "thread", log)
        if not bp:
            return
        for _ in range(n - 1):
            click(*bp, delay=0.25)
    click(*jitter_pt("thread_skip_battle", *pt, get_rect()), label="thread_skip_battle")
    lv, t_end = None, time.time() + 3
    while not lv and time.time() < t_end and not stop_ev.is_set():
        lv = find_diff_lv60(log=log)
        if not lv:
            sleep(0.25)
    for _ in range(6):
        if lv or stop_ev.is_set():
            break
        with click_lock:
            l, t, w, h = get_rect()
            move_abs(l + w // 2, t + h // 2)
            scroll(-600)
        sleep(0.4)
        lv = find_diff_lv60(log=log)
    if not req(lv, "diff_lv60", "thread", log):
        return
    click(*lv)
    try:
        wait_click("confirm", 8, log=log)
    except TimeoutError as e:
        return log(f"Abort thread: {e}")
    dismiss(log)
    log(f"Thread Lv60 x{n} done")

TASKS = {"charge": charge, "skip10": skip10, "thread": thread}
