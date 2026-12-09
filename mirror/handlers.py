import random, cv2, numpy as np
import limbus_macro as lm
from mirror.screens import classify, match_ms, read_floor
from mirror import mapnav, ocr

GRACE_EA_ROI = (1350, 540, 1532, 720)
GRACE_ENTER_ROI = (1300, 680, 1532, 814)
GRACE_CONFIRM_ROI = (700, 540, 1250, 810)
KW_GRID_ROI = (120, 140, 920, 770)
GIFT_BTN_ROI = (960, 600, 1490, 740)
TOGGLE_ROI = (940, 10, 1220, 95)
REFRESH_ROI = (1180, 10, 1430, 95)
PACK_ROW_ROI = (80, 180, 1460, 660)

ACTION_DELAY = 0.5

def _b2s(bx, by, rect):
    return rect[0] + int(bx * rect[2] / lm.BASE[0]), rect[1] + int(by * rect[3] / lm.BASE[1])

def _s2b(sx, sy, rect):
    return int((sx - rect[0]) * lm.BASE[0] / max(1, rect[2])), int((sy - rect[1]) * lm.BASE[1] / max(1, rect[3]))

def _m2_delay():
    return random.uniform(ACTION_DELAY, ACTION_DELAY + 0.25)

class RunCtx:
    def __init__(self, mcfg, logger, tap_safe):
        self.cfg = mcfg
        self.logger = logger
        self.tap_safe = tap_safe
        self.floor = 1
        self.run_idx = 1
        self.nodes = 0
        self.refreshes = 0
        self.map_zoomed = False
        self.map_panned = False
        self.floor_entered = True
        self.expected_floor = None
        self.blocked_nodes = set()
        self.click_counts = {}
        self.dry = bool(mcfg.get("dry_run", False))
        self.done_run = False
        self.claimed = False
        self.in_load = False
        self.load_left = 0

    def act_click(self, step, state, label, pt, score=None, times=1, delay=None, gap=None, rect=None):
        if lm.should_jitter(label) and pt is not None:
            pt = lm.jitter_pt(label, pt[0], pt[1], rect or lm.get_rect())
        self.logger.log(step, self.floor, state, f"{'[DRY] ' if self.dry else ''}click {label}", score=score, pt=pt)
        if not self.dry:
            eff_delay = max(ACTION_DELAY, delay) if delay is not None else ACTION_DELAY
            with lm.click_lock:
                lm.human_move(pt[0], pt[1], dur=random.uniform(0.15, 0.30))
            lm.click(pt[0], pt[1], times=times, delay=eff_delay, gap=gap, label=label)
        return True

def confirm_once(ctx, step, state, names, roi=None, thr=0.74, timeout=6, frame=None, rect=None, delay=None, ocr_text="confirm"):
    end = lm.time.time() + (0 if frame is not None else timeout)
    first = True
    while first or lm.time.time() < end:
        first = False
        if lm.stop_ev.is_set():
            raise InterruptedError("Stopped")
        r = rect or lm.get_rect()
        fr = frame if frame is not None else lm.grab(r)
        frame = None
        for name in names:
            hit = match_ms(name, fr, r, roi, thr)
            if hit:
                return ctx.act_click(step, state, name, hit[0], score=hit[1], times=1, delay=delay, rect=r)
        if ocr_text:
            oh = ocr.find_text(fr, ocr_text, roi=roi, rect=r)
            if oh:
                return ctx.act_click(step, state, f"ocr:{ocr_text}", oh[0], score=oh[1], times=1, delay=delay, rect=r)
        if lm.time.time() < end:
            lm.sleep(0.3)
    return False

def confirm_until_gone(ctx, step, state, names, roi=None, thr=0.74, max_clicks=6):
    for _ in range(max_clicks):
        if lm.stop_ev.is_set():
            raise InterruptedError("Stopped")
        r = lm.get_rect()
        fr = lm.grab(r)
        hit = None
        for name in names:
            m = match_ms(name, fr, r, roi, thr)
            if m:
                hit = (name, m[0], m[1])
                break
        if not hit:
            return True
        ctx.act_click(step, state, hit[0], hit[1], score=hit[2], times=1, rect=r)
        if ctx.dry:
            return True
        lm.sleep(0.5)
    return False

# --- M2: S1-S6 Handlers ---
def h_main(ctx, fr, rect, step, st, name, pt, sc):
    dpt = lm.find("drive", 0.72, frame=fr, rect=rect) or lm.fb_pt("drive", rect)
    if not dpt:
        return False
    return ctx.act_click(1, st, "drive", dpt, score=lm.last_score.get("drive"), times=2, delay=_m2_delay(), gap=0.67, rect=rect)

def h_drive(ctx, fr, rect, step, st, name, pt, sc):
    return ctx.act_click(1, st, "mirror/tile", pt, score=sc, delay=_m2_delay(), rect=rect)

def h_dungeon_select(ctx, fr, rect, step, st, name, pt, sc):
    if not ctx.dry:
        ctx.logger.log(2, ctx.floor, st, "wait 5s before clicking dungeon08")
        lm.sleep(5)
        # Re-verify dungeon08 is still on screen after waiting (avoid clicking stale pt on TEAM_SELECT)
        hit = match_ms("mirror/dungeon08", lm.grab(rect), rect, (220, 0, 1320, 260), 0.78)
        if not hit:
            ctx.logger.log(2, ctx.floor, st, "screen changed during 5s wait, skip click")
            return True
        pt, sc = hit
    return ctx.act_click(2, st, "mirror/dungeon08", pt, score=sc, delay=_m2_delay(), rect=rect)

def h_enter_dialog(ctx, fr, rect, step, st, name, pt, sc):
    ctx.act_click(3, st, "mirror/enter_btn", pt, score=sc, times=1, delay=_m2_delay(), rect=rect)
    if not ctx.dry:
        # Wait for "! Exploring !" chain animation + CONNECTING transition so DUNGEON_SELECT is not re-triggered
        lm.sleep(4.5)
    return True

def h_team_select(ctx, fr, rect, step, st, name, pt, sc):
    tid = ctx.cfg.get("team_id", 0)
    if ctx.dry:
        ctx.logger.log(4, ctx.floor, st, f"[DRY] select_team({tid})")
        return ctx.act_click(4, st, "mirror/confirm_team", pt, score=sc, times=1, delay=_m2_delay(), rect=rect)
    if not lm.select_team(tid, lambda m: ctx.logger.log(4, ctx.floor, st, m)):
        return False
    lm.sleep(_m2_delay())
    ctx.act_click(4, st, "mirror/confirm_team", pt, score=sc, times=1, delay=_m2_delay(), rect=rect)
    # Handle optional "average level lower than recommended -> Proceed anyway?" popup
    lm.sleep(ACTION_DELAY)
    if confirm_once(ctx, 4, st, ["mirror/confirm_grace", "confirm", "mirror/confirm_gift"], roi=(680, 480, 1240, 740), thr=0.72, timeout=2.0, delay=_m2_delay()):
        lm.sleep(ACTION_DELAY)
    return True

def _ea_btn(fr, rect, tpl_name, min_bright=150):
    tpl = lm.load_tpl(tpl_name)
    if tpl is None:
        return None
    pt = lm.find(tpl_name, thr=0.72, frame=fr, rect=rect, roi=GRACE_EA_ROI)
    if not pt:
        return None
    th, tw = tpl.shape[:2]
    bx = int((pt[0] - rect[0]) * lm.BASE[0] / rect[2])
    by = int((pt[1] - rect[1]) * lm.BASE[1] / rect[3])
    patch = fr[max(0, by - th // 2):min(lm.BASE[1], by + th // 2), max(0, bx - tw // 2):min(lm.BASE[0], bx + tw // 2)]
    return pt if patch.size > 0 and int(patch.max()) >= min_bright else None

def _grace_card_pt(rect, gid):
    bx = 160 + int(((gid % 5) + 0.5) * 236)
    by = 250 if gid < 5 else 545
    return rect[0] + int(bx * rect[2] / lm.BASE[0]), rect[1] + int(by * rect[3] / lm.BASE[1])

def h_grace(ctx, fr, rect, step, st, name, pt, sc):
    ea = ctx.cfg.get("enhance_all", {})
    cur_fr = fr
    for key, tpl_name, lbl in (("plus", "mirror/plus", "EnhanceAll+"), ("plus2", "mirror/plus2", "EnhanceAll++")):
        if ea.get(key):
            bpt = _ea_btn(cur_fr, rect, tpl_name)
            if bpt:
                ctx.act_click(5, st, lbl, bpt, score=lm.last_score.get(tpl_name), times=1, delay=_m2_delay(), rect=rect)
                if not ctx.dry:
                    cur_fr = lm.grab(rect)
            else:
                ctx.logger.log(5, ctx.floor, st, f"{lbl} disabled/missing, skip")
    for gid, on in enumerate(ctx.cfg.get("graces", [False] * 10)):
        if lm.stop_ev.is_set():
            raise InterruptedError("Stopped")
        if on:
            ctx.act_click(5, st, f"Grace{gid+1}", _grace_card_pt(rect, gid), times=1, delay=_m2_delay(), rect=rect)
    ent = lm.find("mirror/grace_enter", 0.74, frame=cur_fr, rect=rect, roi=GRACE_ENTER_ROI)
    if not ent:
        ctx.logger.log(5, ctx.floor, st, f"grace_enter not found (best={lm.last_score.get('mirror/grace_enter')})")
        return False
    return ctx.act_click(5, st, "mirror/grace_enter", ent, score=lm.last_score.get("mirror/grace_enter"), times=1, delay=_m2_delay(), rect=rect)

def h_grace_confirm(ctx, fr, rect, step, st, name, pt, sc):
    return confirm_once(ctx, 6, st, ["mirror/confirm_grace", "confirm", "mirror/confirm_gift"], roi=GRACE_CONFIRM_ROI, frame=fr, rect=rect, delay=_m2_delay())

def h_confirm_dialog(ctx, fr, rect, step, st, name, pt, sc):
    return ctx.act_click(step, st, name, pt, score=sc, times=1, delay=_m2_delay(), rect=rect)

# --- M3: S7-S15 Handlers ---
# BOOKMARK: S7-gifts (extensible keyword dict in mirror_config.json)
def h_start_gift(ctx, fr, rect, step, st, name, pt, sc):
    kw = ctx.cfg.get("keyword", "Pierce")
    kinfo = ctx.cfg.get("keywords", {}).get(kw, {"tpl": f"mirror/kw_{kw.lower()}", "gifts": [1, 3]})
    kw_tpl = kinfo.get("tpl", "mirror/kw_pierce")
    slots = ctx.cfg.get("gift_slots") or kinfo.get("gifts", [1, 3])
    cur_fr = fr
    hit = match_ms(kw_tpl, cur_fr, rect, KW_GRID_ROI, 0.72)
    for _ in range(4):
        if hit or ctx.dry or lm.stop_ev.is_set():
            break
        p1, p2 = _b2s(520, 620, rect), _b2s(520, 260, rect)
        ctx.logger.log(7, ctx.floor, st, f"drag-scroll keyword grid for {kw}")
        lm.drag(p1[0], p1[1], p2[0], p2[1], 0.4, hold=0.3)
        cur_fr = lm.grab(rect)
        hit = match_ms(kw_tpl, cur_fr, rect, KW_GRID_ROI, 0.72)
    if not hit:
        ctx.logger.log(7, ctx.floor, st, f"{kw_tpl} not found (best={lm.last_score.get(kw_tpl)})")
        return False
    ctx.act_click(7, st, kw_tpl, hit[0], score=hit[1], delay=0.3, rect=rect)
    slot_ys = (315, 450, 585)
    for idx in slots[:2]:
        y = slot_ys[max(0, min(2, int(idx) - 1))]
        ctx.act_click(7, st, f"gift_slot_{idx}", _b2s(1160, y, rect), delay=0.25, rect=rect)
    sel_hit = match_ms("mirror/gift_select", cur_fr if ctx.dry else lm.grab(rect), rect, GIFT_BTN_ROI, 0.74)
    if not sel_hit:
        ctx.logger.log(7, ctx.floor, st, f"gift_select not found (best={lm.last_score.get('mirror/gift_select')})")
        return False
    return ctx.act_click(7, st, "mirror/gift_select", sel_hit[0], score=sel_hit[1], delay=0.4, rect=rect)

def h_gift_get(ctx, fr, rect, step, st, name, pt, sc):
    if ctx.dry:
        return ctx.act_click(step, st, name, pt, score=sc, rect=rect)
    return confirm_until_gone(ctx, step, st, ["mirror/confirm_gift", "confirm"], roi=(420, 540, 1120, 810), thr=0.74)

def h_gift_search(ctx, fr, rect, step, st, name, pt, sc):
    rhit = match_ms("mirror/gift_refuse", fr, rect, GIFT_BTN_ROI, 0.74)
    if not rhit:
        ctx.logger.log(9, ctx.floor, st, f"gift_refuse not found (best={lm.last_score.get('mirror/gift_refuse')})")
        return False
    ctx.act_click(9, st, "mirror/gift_refuse", rhit[0], score=rhit[1], delay=0.35, rect=rect)
    if ctx.dry:
        return True
    return confirm_once(ctx, 10, st, ["confirm", "mirror/confirm_gift"], roi=(640, 480, 1280, 760), timeout=4)

PACK_OCR = {
    "pack_flatbroke": ("flat-broke", "gambler"),
    "pack_hells": ("hell", "chicken"),
    "pack_hatred": ("hatred", "despair"),
}

AVOID_PACK_OCR = ("full-stopped", "full stopped", "stopped by", "bullet")
PACK_SLOT_XS = (265, 515, 766, 1017, 1268)

def _pick_safe_fallback_pack(fr, rect):
    """Return (slot_idx_1based, screen_pt, skipped_list) for the leftmost non-avoided Theme Pack slot."""
    lines = ocr.read_lines(fr, roi=(80, 420, 1460, 620), min_conf=0.40)
    skipped = []
    for idx, bx in enumerate(PACK_SLOT_XS, start=1):
        slot_txt = " ".join(t.lower() for t, (tx, _), _ in lines if abs(tx - bx) <= 125)
        bad = next((kw for kw in AVOID_PACK_OCR if kw in slot_txt), None)
        if bad:
            skipped.append(f"slot#{idx}({bad})")
            continue
        return idx, _b2s(bx, 420, rect), skipped
    return 1, _b2s(PACK_SLOT_XS[0], 420, rect), skipped

def _find_theme_pack(pack_key, fr, rect):
    """Find a Theme Pack strictly (template >= 0.78, else OCR on pack title band)."""
    hit = match_ms(f"mirror/{pack_key}", fr, rect, PACK_ROW_ROI, 0.78)
    if hit:
        return hit
    kws = PACK_OCR.get(pack_key)
    if kws:
        oh = ocr.find_text(fr, kws, roi=(80, 440, 1460, 620), rect=rect, min_conf=0.55)
        if oh:
            return oh[0], oh[1]
    return None

def _refresh_btn_status(fr, rect):
    """Return (is_exhausted_0_of_3, click_pt). Uses OCR first, then brightness fallback."""
    hit = match_ms("mirror/refresh_03", fr, rect, REFRESH_ROI, 0.72)
    tpl = lm.load_tpl("mirror/refresh_03")
    pt = hit[0] if hit else _b2s(1300, 46, rect)
    cnt = ocr.read_refresh_count(fr, REFRESH_ROI)
    if cnt is not None:
        return (cnt == 0), pt
    if not hit or tpl is None:
        return False, pt
    bx = int((pt[0] - rect[0]) * lm.BASE[0] / rect[2])
    by = int((pt[1] - rect[1]) * lm.BASE[1] / rect[3])
    th, tw = tpl.shape[:2]
    patch = fr[max(0, by - th // 2):min(lm.BASE[1], by + th // 2), max(0, bx - tw // 2):min(lm.BASE[0], bx + tw // 2)]
    exhausted = patch.size > 0 and float(np.percentile(patch, 95)) < 100.0
    return exhausted, pt

def _floor_pack_list(fcfg):
    """CR-12: Parse priority list of packs from fcfg['packs'] or comma-separated fcfg['pack']."""
    if isinstance(fcfg.get("packs"), (list, tuple)) and fcfg["packs"]:
        return [str(p).strip() for p in fcfg["packs"] if str(p).strip()]
    raw = str(fcfg.get("pack", "")).strip()
    return [p.strip() for p in raw.split(",") if p.strip()] or ["pack_flatbroke"]

def h_theme_pack(ctx, fr, rect, step, st, name, pt, sc):
    f = read_floor(fr, rect) or ctx.floor
    if f != ctx.floor:
        ctx.refreshes = 0
    ctx.floor = f
    if f > ctx.cfg.get("floors_to_run", 3):
        # If Dungeon Progress modal is already open over Floor 4 Theme Pack, click Forfeit directly (do not toggle gear_menu closed!)
        fh = match_ms("mirror/forfeit", fr, rect, (260, 380, 1260, 740), 0.74)
        if fh:
            return ctx.act_click(47, "PROGRESS", "mirror/forfeit", fh[0], score=fh[1], delay=0.5, rect=rect)
        ofh = ocr.find_text(fr, "forfeit", roi=(260, 380, 1260, 740), rect=rect)
        if ofh:
            return ctx.act_click(47, "PROGRESS", "ocr:forfeit", ofh[0], score=ofh[1], delay=0.5, rect=rect)
        ctx.logger.log(46, f, st, f"{'[DRY] ' if ctx.dry else ''}Floor {f} reached -> press Esc for Forfeit")
        # Click top-right Gear icon directly (focuses game & opens Dungeon Progress reliably even if Esc is ignored)
        ctx.act_click(46, st, "gear_menu", _b2s(1466, 54, rect), delay=0.8, rect=rect)
        if not ctx.dry:
            fr2 = lm.grab(rect)
            ofh2 = ocr.find_text(fr2, "forfeit", roi=(260, 380, 1260, 740), rect=rect)
            if ofh2:
                return ctx.act_click(47, "PROGRESS", "ocr:forfeit", ofh2[0], score=ofh2[1], delay=0.5, rect=rect)
        return True
    fcfg = ctx.cfg["floors"][max(0, min(2, f - 1))]
    mode = fcfg.get("mode", "keep")
    # Toggle Hard/Normal mode per floor rule (Q4: Floor 2 keeps toggle untouched)
    if mode == "normal":
        hh = match_ms("mirror/hard_on", fr, rect, TOGGLE_ROI, 0.74)
        if hh:
            return ctx.act_click(11, st, "toggle_to_normal", hh[0], score=hh[1], delay=random.uniform(0.5, 1.0), rect=rect)
    elif mode == "hard":
        nh = match_ms("mirror/normal", fr, rect, TOGGLE_ROI, 0.74)
        if nh:
            return ctx.act_click(45, st, "toggle_to_hard", nh[0], score=nh[1], delay=random.uniform(0.5, 1.0), rect=rect)
    packs = _floor_pack_list(fcfg)
    primary = packs[0]
    pack_tpl = f"mirror/{primary}"
    chosen_pack, phit = primary, _find_theme_pack(primary, fr, rect)
    if not phit:
        exhausted, rpt = _refresh_btn_status(fr, rect)
        if not exhausted and ctx.refreshes < 3:
            ctx.refreshes += 1
            ctx.logger.log(12, f, st, f"pack {primary} not found (best={lm.last_score.get(pack_tpl)}), refresh {ctx.refreshes}/3")
            return ctx.act_click(12, st, f"refresh_{ctx.refreshes}", rpt, delay=random.uniform(0.6, 1.1), rect=rect)
        # CR-12: When refreshes exhausted (0/3), scan secondary priority packs before falling back to leftmost
        for alt in packs[1:]:
            ahit = _find_theme_pack(alt, fr, rect)
            if ahit:
                chosen_pack, phit = alt, ahit
                break
    if not phit:
        # Fallback: leftmost non-avoided pack when refreshes exhausted (0/3) and no priority pack found
        slot_idx, base_pt, skipped = _pick_safe_fallback_pack(fr, rect)
        pick_pt = lm.jitter_pt("pack_leftmost" if slot_idx == 1 else f"pack_slot_{slot_idx}", base_pt[0], base_pt[1], rect)
        if skipped:
            ctx.logger.log(13, f, st, f"{'[DRY] ' if ctx.dry else ''}pack {primary} missing (0/3, best={lm.last_score.get(pack_tpl)}), skip {','.join(skipped)} -> drag slot#{slot_idx}", pt=pick_pt)
        else:
            ctx.logger.log(13, f, st, f"{'[DRY] ' if ctx.dry else ''}pack {primary} missing (0/3, best={lm.last_score.get(pack_tpl)}), drag leftmost", pt=pick_pt)
    else:
        pick_pt = lm.jitter_pt(f"mirror/{chosen_pack}", phit[0][0], phit[0][1], rect)
        ctx.logger.log(12, f, st, f"{'[DRY] ' if ctx.dry else ''}drag pack {chosen_pack} down", score=phit[1], pt=pick_pt)
    ctx.refreshes = 0
    ctx.map_zoomed = False
    ctx.map_panned = False
    ctx.floor_entered = True
    ctx.expected_floor = f
    if not ctx.dry:
        with lm.click_lock:
            lm.human_move(pick_pt[0], pick_pt[1], dur=random.uniform(0.15, 0.30))
        dx_end = int(random.randint(-18, 18) * rect[2] / lm.BASE[0])
        dy = int(random.randint(195, 235) * rect[3] / lm.BASE[1])
        lm.drag(pick_pt[0], pick_pt[1], pick_pt[0] + dx_end, pick_pt[1] + dy, dur=0.35, hold=0.12)
    return True

def h_loading(ctx, fr, rect, step, st, name, pt, sc):
    if not ctx.in_load:
        ctx.in_load, ctx.load_left = True, random.randint(1, 2)
    if ctx.load_left > 0:
        if ctx.dry:
            ctx.logger.log(21, ctx.floor, st, "[DRY] Now Loading tap_random")
        else:
            lm.tap_random(
                rect, (2, 5), (0.1, 0.2),
                lambda m: ctx.logger.log(21, ctx.floor, st, m),
                "Now Loading tap",
                zone=(0.18, 0.52, 0.08, 0.22),
                stop_if=lambda: not lm.find("now_loading", 0.72, rect=rect),
            )
        ctx.load_left -= 1
    if not ctx.dry:
        lm.sleep(ACTION_DELAY)
    return True

def h_gift_choice(ctx, fr, rect, step, st, name, pt, sc):
    # Find all "Acquire E.G.O Gift" headers (works for 1, 2, or 3 cards) and click center of leftmost card
    hdrs = lm.find("mirror/acquire_gift", 0.74, all=True, frame=fr, rect=rect, roi=(240, 140, 1300, 260)) or ([pt] if pt else [])
    if hdrs:
        hx, hy = min(hdrs, key=lambda p: p[0])
        card_pt = (hx - int(60 * rect[2] / lm.BASE[0]), hy + int(180 * rect[3] / lm.BASE[1]))
    else:
        card_pt = _b2s(766, 430, rect)
    ctx.act_click(14, st, "leftmost_gift", card_pt, delay=0.3, rect=rect)
    shit = match_ms("mirror/gift_select", fr if ctx.dry else lm.grab(rect), rect, GIFT_BTN_ROI, 0.74)
    if not shit:
        ctx.logger.log(14, ctx.floor, st, f"gift_select not found (best={lm.last_score.get('mirror/gift_select')})")
        return False
    return ctx.act_click(14, st, "mirror/gift_select", shit[0], score=shit[1], delay=0.4, rect=rect)

# --- M4: S16-S23 Handlers (Map Nav & Combat) ---
def _grab_bgr(rect):
    sct = getattr(lm.tls, "sct", None) or setattr(lm.tls, "sct", lm.mss.mss()) or lm.tls.sct
    im = np.asarray(sct.grab({"left": rect[0], "top": rect[1], "width": rect[2], "height": rect[3]}))
    return cv2.resize(im[:, :, :3], lm.BASE)

def _read_map_floor(fr):
    """Read current floor number from top-left 'Exploring Floor X' header via OCR; returns int or None."""
    import re
    lines = ocr.read_lines(fr, roi=(20, 75, 420, 180), min_conf=0.35)
    for txt, _, _ in lines:
        m = re.search(r"floor\s*(\d+)", txt, re.IGNORECASE)
        if m:
            return int(m.group(1))
    hdr_txt = " ".join(txt for txt, (_, by), _ in sorted(lines, key=lambda it: it[1][0]) if by <= 135)
    m = re.search(r"floor\s*(\d+)", hdr_txt, re.IGNORECASE)
    return int(m.group(1)) if m else None

def _wait_floor_map_ready_ex(ctx, rect, expected_floor=None, timeout=6.0):
    """Scan zoomed-out map until target floor is active and entrance animation settles.
    Returns (frame, saw_other_floor).
    """
    t_end = lm.time.time() + timeout
    prev = None
    last_fr = None
    saw_other = False
    while lm.time.time() < t_end and not lm.stop_ev.is_set():
        fr = lm.grab(rect)
        last_fr = fr
        cur_f = _read_map_floor(fr)
        if cur_f is None or (expected_floor is not None and cur_f != expected_floor):
            if cur_f is not None and expected_floor is not None and cur_f != expected_floor:
                saw_other = True
            prev = None
            lm.sleep(0.35)
            continue
        if expected_floor is None:
            ctx.floor = cur_f
        roi_cur = fr[200:640, 100:1360]
        if prev is not None and prev.shape == roi_cur.shape:
            diff = float(np.abs(roi_cur.astype(np.int16) - prev.astype(np.int16)).mean())
            if diff < 2.5:
                return fr, saw_other
        prev = roi_cur
        lm.sleep(0.35)
    return last_fr, saw_other

def _wait_floor_map_ready(ctx, rect, expected_floor=None, timeout=6.0):
    """Scan screen until target floor map is active (not old floor exit door) and entrance animation settles."""
    fr, _ = _wait_floor_map_ready_ex(ctx, rect, expected_floor=expected_floor, timeout=timeout)
    return fr

def _do_zoom_out(cp, n_scrolls):
    with lm.click_lock:
        lm.human_move(cp[0], cp[1], dur=0.2)
        for _ in range(n_scrolls):
            lm.scroll(-500)
            lm.sleep(0.25)

def h_map(ctx, fr, rect, step, st, name, pt, sc):
    if not ctx.map_zoomed:
        cp = _b2s(766, 380, rect)
        first_floor_zoom = getattr(ctx, "floor_entered", False)
        n_scrolls = 4 if first_floor_zoom else 3
        ctx.logger.log(17, ctx.floor, st, f"{'[DRY] ' if ctx.dry else ''}zoom out x{n_scrolls}", pt=cp)
        if not ctx.dry:
            if not first_floor_zoom:
                lm.sleep(0.6)
            _do_zoom_out(cp, n_scrolls)
            if first_floor_zoom:
                exp_f = getattr(ctx, "expected_floor", None)
                ctx.logger.log(17, ctx.floor, st, f"scan floor {exp_f or ctx.floor} map ready after zoom")
                ready_fr, saw_other = _wait_floor_map_ready_ex(ctx, rect, expected_floor=exp_f, timeout=6.0)
                if saw_other:
                    # Initial zoom fired during old-floor exit animation; re-zoom now that target floor settled
                    ctx.logger.log(17, ctx.floor, st, f"floor {exp_f or ctx.floor} arrived -> zoom out x{n_scrolls}", pt=cp)
                    _do_zoom_out(cp, n_scrolls)
                    lm.sleep(ACTION_DELAY)
                    ready_fr = lm.grab(rect)
                if ready_fr is not None:
                    fr = ready_fr
            else:
                lm.sleep(ACTION_DELAY)
                fr = lm.grab(rect)
        ctx.map_zoomed = True
        ctx.floor_entered = False
        ctx.expected_floor = None
    bgr = getattr(ctx, "dry_bgr", None) if ctx.dry else _grab_bgr(rect)
    nodes = mapnav.detect_nodes(fr, rect, bgr=bgr)
    # Guard against pointless repeated pan on linear fog maps (e.g. F3 Hatred and Despair: 1-2 nodes straight ahead on one row)
    st_n0 = next((n for n in nodes if n["kind"] == "start"), None)
    sx_s, sy_s = rect[2] / lm.BASE[0], rect[3] / lm.BASE[1]
    near = [n for n in nodes if n["kind"] != "start" and (st_n0 is None or (st_n0["x"] + 40 * sx_s <= n["x"] <= st_n0["x"] + 520 * sx_s))]
    ys_near = [n["y"] for n in near]
    is_linear_fog = bool(near) and len(near) <= 2 and ((max(ys_near) - min(ys_near)) <= 60 * sy_s)
    # If Boss (Col 6) is still off the right edge on a branching floor map, gently pan camera right once so full DP can plan from C0 -> Boss
    if not ctx.map_panned and nodes and not is_linear_fog and not any(n["kind"] == "boss" for n in nodes):
        p1, p2 = _b2s(1080, 400, rect), _b2s(720, 400, rect)
        ctx.logger.log(17, ctx.floor, st, f"{'[DRY] ' if ctx.dry else ''}pan map right to reveal boss", pt=p1)
        ctx.map_panned = True
        if not ctx.dry:
            lm.drag(p1[0], p1[1], p2[0], p2[1], dur=0.35, hold=0.15)
            lm.sleep(ACTION_DELAY)
            fr = lm.grab(rect)
            bgr = _grab_bgr(rect)
            nodes = mapnav.detect_nodes(fr, rect, bgr=bgr)
    edges = mapnav.build_graph(nodes, bgr=bgr, rect=rect)
    path, used_d = mapnav.best_path(nodes, edges, blocked=ctx.blocked_nodes)
    by_id = {n["id"]: n for n in nodes}
    nxt = by_id[path[1]] if path and len(path) >= 2 else None
    if nxt is None:
        st_n = next((n for n in nodes if n["kind"] == "start"), None)
        if st_n is not None:
            # ONLY pick nodes connected by an active edge from start or glowing reachable (NEVER click disconnected grey nodes!)
            def _not_blk(n):
                return (n["x"] // 30, n["y"] // 30) not in ctx.blocked_nodes
            conn = [by_id[v] for v in edges.get(st_n["id"], []) if _not_blk(by_id[v])]
            lit = [n for n in nodes if n.get("reachable") and _not_blk(n)]
            cands = conn or lit
            if cands:
                cands.sort(key=lambda n: (0 if n["kind"] == "question" else (2 if n["kind"] == "danger" else 1), n["y"]))
                nxt = cands[0]
    if nxt is None:
        ctx.map_zoomed = False
        ctx.map_panned = False
        ctx.logger.log(18, ctx.floor, st, f"no reachable node (detected={len(nodes)}), retry zoom")
        return False
    key = (nxt["x"] // 30, nxt["y"] // 30)
    ctx.click_counts[key] = ctx.click_counts.get(key, 0) + 1
    if ctx.click_counts[key] > 3:
        ctx.blocked_nodes.add(key)
        ctx.logger.log(18, ctx.floor, st, f"node {nxt['kind']} blocked after 3 clicks, re-plan", pt=(nxt["x"], nxt["y"]))
        return True
    q_cnt = sum(1 for i in (path or ()) if by_id[i]["kind"] == "question")
    tag = f"{nxt['tpl']} ({nxt['kind']}{', danger!' if used_d else ''})"
    ctx.logger.log(18, ctx.floor, st, f"plan len={len(path) if path else 0} q={q_cnt} -> {tag}", pt=(nxt["x"], nxt["y"]))
    return ctx.act_click(18, st, nxt["tpl"], (nxt["x"], nxt["y"]), delay=1.0, rect=rect)

def h_node_panel(ctx, fr, rect, step, st, name, pt, sc):
    ctx.map_zoomed = False
    ctx.map_panned = False
    ctx.click_counts.clear()
    ctx.blocked_nodes.clear()
    ctx.nodes += 1
    return ctx.act_click(19, st, "mirror/enter_node", pt, score=sc, delay=0.5, rect=rect)

def h_battle_prep(ctx, fr, rect, step, st, name, pt, sc):
    if not ctx.dry and not lm.find("selected_banner", 0.78, rect=rect, raw=True):
        s_ord = ctx.cfg.get("sinners") or lm.cfg.get("combat", {}).get("sinners", [])
        if s_ord:
            lm.deploy_sinners(s_ord, lambda m: ctx.logger.log(20, ctx.floor, st, m))
            lm.sleep(0.3)
    return ctx.act_click(20, st, "to_battle", pt, score=sc, delay=0.5, rect=rect)

BATTLE_EXIT_STATES = frozenset((
    "REWARD_CARD", "REWARD_GIFTS", "GIFT_CHOICE", "GIFT_GET",
    "DEFEAT", "SUMMARY", "MAP", "THEME_PACK",
))

def h_battle(ctx, fr, rect, step, st, name, pt, sc):
    if ctx.dry:
        ctx.logger.log(22, ctx.floor, st, "[DRY] combat_loop()")
        return True
    def _ex(fr_b, r):
        ns, *_ = classify(fr_b, "BATTLE", r)
        return ns if ns in BATTLE_EXIT_STATES else None
    res = lm.combat_loop(lambda m: ctx.logger.log(22, ctx.floor, st, m), exit_check=_ex)
    return bool(res) and res != "timeout"

# --- M5: S24-S40 Handlers (Event ? & Shop) ---
# CR-12: Shop auto-buy using OCR Cost & price reading (toggleable via shop_auto_buy, default False)
def shop_logic(ctx, fr, rect):
    if not ctx.cfg.get("shop_auto_buy", False):
        return False
    import re
    cost = 0
    for txt, _, _ in ocr.read_lines(fr, roi=(430, 110, 740, 210), min_conf=0.45):
        m = re.search(r"\d+", txt)
        if m:
            cost = max(cost, int(m.group(0)))
    max_buys = max(0, int(ctx.cfg.get("shop_max_buys", 2)))
    bought = 0
    items = []
    for txt, (bx, by), conf in ocr.read_lines(fr, roi=(540, 340, 1460, 620), min_conf=0.45):
        m = re.fullmatch(r"\D*(\d{2,3})\D*", txt.strip())
        if m:
            price = int(m.group(1))
            if 50 <= price <= max(cost, 999):
                items.append((price, bx, by))
    items.sort(key=lambda it: (it[0], it[1]))
    ctx.logger.log(36, ctx.floor, "SHOP", f"shop_logic cost={cost} candidates={len(items)} max_buys={max_buys}")
    for price, bx, by in items:
        if bought >= max_buys or (cost > 0 and price > cost):
            break
        pt = _b2s(bx, max(200, by - 45), rect)
        ctx.act_click(36, "SHOP", f"shop_buy_{price}", pt, delay=0.45, rect=rect)
        if not ctx.dry:
            confirm_once(ctx, 36, "SHOP", ["mirror/confirm_grace", "confirm", "mirror/confirm_gift"], roi=(640, 460, 1280, 760), thr=0.72, timeout=2.0, delay=0.45)
        cost = max(0, cost - price)
        bought += 1
    return bought > 0

# BOOKMARK: S24-risk (skip dialogue text cleanly)
def h_event_text(ctx, fr, rect, step, st, name, pt, sc):
    return ctx.act_click(step, st, name, pt, score=sc, delay=0.4, rect=rect)

CHOICE_PANEL_ROI = (815, 165, 1450, 680)

def _detect_choice_boxes(fr, x1=860, x2=1360, y1=160, y2=690):
    """Detect visible right-panel Choice card (y1, y2) intervals in BASE coords via solid cream borders."""
    cov = (fr[y1:y2, x1:x2] > 65).mean(axis=1)
    rows = np.where(cov >= 0.80)[0] + y1
    lines = []
    for r in rows:
        if lines and r - lines[-1][-1] <= 10:
            lines[-1].append(int(r))
        else:
            lines.append([int(r)])
    ys = [int(np.mean(g)) for g in lines]
    boxes = []
    i = 0
    while i + 1 < len(ys):
        a, b = ys[i], ys[i + 1]
        if 75 <= (b - a) <= 220 and float(fr[a + 8:b - 8, x1:x2].mean()) < 65:
            boxes.append((a, b))
            i += 2
            continue
        i += 1
    return boxes

def _snap_to_choice_center(by, boxes, default_cx=1115):
    """Snap a matched y inside the right-panel Choices list to the exact center of its enclosing Choice box."""
    for y1, y2 in boxes:
        if (y1 - 8) <= by <= (y2 + 8):
            return default_cx, (y1 + y2) // 2
    if boxes:
        best = min(boxes, key=lambda b: abs((b[0] + b[1]) / 2.0 - by))
        if abs((best[0] + best[1]) / 2.0 - by) <= 95:
            return default_cx, (best[0] + best[1]) // 2
    return default_cx, int(by)

# BOOKMARK: S26 (if no Proceed/to_gain, pick topmost choice -> jumps to S31)
def h_event_choice(ctx, fr, rect, step, st, name, pt, sc):
    import re
    ph = match_ms("mirror/proceed", fr, rect, (1150, 620, 1532, 814), 0.76)
    if ph:
        return ctx.act_click(27, st, "mirror/proceed", ph[0], score=ph[1], delay=0.45, rect=rect)
    oph = ocr.find_text(fr, "proceed", roi=(1150, 620, 1532, 814), rect=rect)
    if oph:
        return ctx.act_click(27, st, "ocr:proceed", oph[0], score=oph[1], delay=0.45, rect=rect)
    boxes = _detect_choice_boxes(fr)
    # 1) OCR search for "Pass to gain" / "gain ... E.G.O Gift" strictly inside right Choices panel
    ocr_hit = None
    for txt, (bx, by), conf in ocr.read_lines(fr, roi=CHOICE_PANEL_ROI, min_conf=0.40):
        norm = re.sub(r"\s+", "", txt.lower())
        if "passtogain" in norm or "togain" in norm:
            ocr_hit = (2, conf, by, txt)
            break
        if ("gain" in norm and "gift" in norm) and "lose" not in norm and "give" not in norm:
            if ocr_hit is None or conf > ocr_hit[1]:
                ocr_hit = (1, conf, by, txt)
    if ocr_hit is not None:
        cx, cy = _snap_to_choice_center(ocr_hit[2], boxes)
        return ctx.act_click(25, st, "ocr:to_gain", _b2s(cx, cy, rect), score=ocr_hit[1], delay=0.45, rect=rect)
    # 2) Strict template fallback inside right Choices panel (0.82 avoids 0.75 false positives below choices)
    gh = match_ms("mirror/to_gain", fr, rect, CHOICE_PANEL_ROI, 0.82)
    if gh:
        _, gby = _s2b(gh[0][0], gh[0][1], rect)
        cx, cy = _snap_to_choice_center(gby, boxes)
        return ctx.act_click(25, st, "mirror/to_gain", _b2s(cx, cy, rect), score=gh[1], delay=0.45, rect=rect)
    # 3) No Pass-to-gain option -> click dead-center of topmost detected Choice box (fallback y=245, inside Choice 1)
    top_y = (boxes[0][0] + boxes[0][1]) // 2 if boxes else 245
    return ctx.act_click(26, st, "choice_top", _b2s(1115, top_y, rect), delay=0.45, rect=rect)

def h_event_wait(ctx, fr, rect, step, st, name, pt, sc):
    if ctx.dry:
        ctx.logger.log(28, ctx.floor, st, "[DRY] tap_random to reveal 12 sinners")
        return True
    lm.tap_random(rect, (1, 2), (0.1, 0.2), lambda m: ctx.logger.log(28, ctx.floor, st, m), "Event check reveal tap")
    lm.sleep(0.5)
    return True

def h_event_check(ctx, fr, rect, step, st, name, pt, sc):
    # 1) Active red SKIP takes priority (e.g. Check Passed dialogue with SKIP lit)
    sk = match_ms("mirror/skip_red", fr, rect, (1150, 620, 1532, 814), 0.78)
    if sk and float(fr[700:770, 1260:1455].mean()) >= 75:
        return ctx.act_click(24, "EVENT_TEXT", "mirror/skip_red", sk[0], score=sk[1], delay=ACTION_DELAY, rect=rect)
    # 2) If Check Passed / Check Failed / Outcome result is already on screen (NOT the pre-pick "Who should do it? / Predicted ???" screen), advance narrative without re-clicking Sinner
    has_commence = bool(
        match_ms("mirror/commence", fr, rect, (1150, 620, 1532, 814), 0.74)
        or ocr.find_text(fr, "commence", roi=(1150, 620, 1532, 814), rect=rect)
    )
    is_picking = bool(
        ocr.find_text(fr, ("who should", "choose a character", "predicted"), roi=(660, 180, 1420, 520), rect=rect, min_conf=0.45)
    )
    if not has_commence and not is_picking and (
        ocr.find_text(fr, ("check passed", "check failed"), roi=(660, 420, 1240, 580), rect=rect, min_conf=0.45)
        or ocr.find_text(fr, "outcome", roi=(960, 320, 1320, 520), rect=rect, min_conf=0.45)
    ):
        ctx.logger.log(29, ctx.floor, st, "check result visible -> tap narrative to advance")
        return ctx.act_click(29, st, "event_advance", _b2s(420, 480, rect), delay=ACTION_DELAY, rect=rect)
    # 3) Genuine Sinner pick step: Very High -> High -> Normal -> first sinner
    pick, pick_lbl, pick_sc = None, "sinner_1", None
    for tpl_name in ("mirror/very_high", "mirror/high", "mirror/normal_odds"):
        hit = match_ms(tpl_name, fr, rect, (20, 660, 1120, 735), 0.74)
        if hit:
            pick = (hit[0][0], hit[0][1] + int(45 * rect[3] / lm.BASE[1]))
            pick_lbl, pick_sc = tpl_name, hit[1]
            break
    if pick is None:
        pick = _b2s(100, 745, rect)
    ctx.act_click(28, st, pick_lbl, pick, score=pick_sc, delay=ACTION_DELAY, rect=rect)
    fr2 = fr if ctx.dry else lm.grab(rect)
    ch = match_ms("mirror/commence", fr2, rect, (1150, 620, 1532, 814), 0.74)
    if not ch:
        och = ocr.find_text(fr2, "commence", roi=(1150, 620, 1532, 814), rect=rect)
        if och:
            return ctx.act_click(29, st, "ocr:commence", och[0], score=och[1], delay=ACTION_DELAY, rect=rect)
        ctx.logger.log(29, ctx.floor, st, "commence absent (check result/anim) -> tap narrative to advance")
        return ctx.act_click(29, st, "event_advance", _b2s(420, 480, rect), delay=ACTION_DELAY, rect=rect)
    return ctx.act_click(29, st, "mirror/commence", ch[0], score=ch[1], delay=ACTION_DELAY, rect=rect)

def h_shop(ctx, fr, rect, step, st, name, pt, sc):
    shop_logic(ctx, fr, rect)
    ctx.act_click(36, st, "mirror/leave_btn", pt, score=sc, delay=ACTION_DELAY, rect=rect)
    if not ctx.dry:
        if confirm_once(ctx, 37, st, ["mirror/confirm_grace", "confirm", "mirror/confirm_gift"], roi=(640, 460, 1280, 760), thr=0.72, timeout=2.0, delay=ACTION_DELAY):
            lm.sleep(ACTION_DELAY)
    return True

def h_shop_leave_confirm(ctx, fr, rect, step, st, name, pt, sc):
    return confirm_once(ctx, 37, st, ["mirror/confirm_grace", "confirm", "mirror/confirm_gift"], roi=(640, 460, 1280, 760), thr=0.72, frame=fr, rect=rect, delay=0.45)

# --- M6: S41-S52 Handlers (Rewards, Forfeit, Claim & Loop) ---
_ROMAN_1_TO_10 = {"I": 1, "II": 2, "III": 3, "IV": 4, "V": 5, "VI": 6, "VII": 7, "VIII": 8, "IX": 9, "X": 10}

def _roman_rank(patch):
    # Parse clean sans-serif Roman numerals (I..X = 1..10) inside dark circular badge, filtering ring-border noise
    _, bw = cv2.threshold(patch, 150, 255, cv2.THRESH_BINARY)
    n_cc, labels, stats, _ = cv2.connectedComponentsWithStats(bw)
    raw_glyphs = []
    for i in range(1, n_cc):
        x, y, w, h, area = stats[i]
        if area < 24 or h < 12 or w > 24 or area / float(max(1, w * h)) < 0.18:
            continue
        raw_glyphs.append((x, y, w, h, i))
    if not raw_glyphs:
        return 0
    max_h = max(g[3] for g in raw_glyphs)
    glyphs = sorted([g for g in raw_glyphs if g[3] >= max_h * 0.65], key=lambda g: g[0])
    if not glyphs:
        return 0
    syms = []
    for x, y, w, h, idx in glyphs:
        if w / float(h) < 0.38:
            syms.append("I")
        else:
            crop = (labels[y:y + h, x:x + w] == idx)
            q = max(2, h // 4)
            top_cols = np.where(crop[:q, :].any(axis=0))[0]
            bot_cols = np.where(crop[-q:, :].any(axis=0))[0]
            top_span = int(top_cols[-1] - top_cols[0] + 1) if top_cols.size else 1
            bot_span = int(bot_cols[-1] - bot_cols[0] + 1) if bot_cols.size else 1
            syms.append("V" if bot_span < top_span * 0.65 else "X")
    s_str = "".join(syms)
    if s_str in _ROMAN_1_TO_10:
        return _ROMAN_1_TO_10[s_str]
    # If ring-border artifact added an outer glyph (e.g. noisy 'XIV' -> 'IV'), strip one outer symbol and validate 1..10
    for cand in (s_str[1:], s_str[:-1]):
        if cand in _ROMAN_1_TO_10:
            return _ROMAN_1_TO_10[cand]
    return 1

def h_reward_card(ctx, fr, rect, step, st, name, pt, sc):
    # Guard against accidental "You have not selected a reward yet. Continue without choosing a reward?" popup
    if ocr.find_text(fr, ("not selected", "without choosing"), roi=(360, 260, 1180, 520), rect=rect, min_conf=0.45):
        ch = ocr.find_text(fr, "cancel", roi=(450, 470, 820, 590), rect=rect, min_conf=0.45)
        cpt = ch[0] if ch else _b2s(644, 527, rect)
        ctx.act_click(41, st, "popup_cancel", cpt, score=ch[1] if ch else None, delay=ACTION_DELAY, rect=rect)
        if not ctx.dry:
            lm.sleep(ACTION_DELAY)
        return True
    # Locate Roman numeral strokes strictly inside badge row (y in 232..276, above card icons & below card top border)
    y0, y1, x0, x1 = 232, 276, 220, 1310
    band = fr[y0:y1, x0:x1]
    _, bw = cv2.threshold(band, 150, 255, cv2.THRESH_BINARY)
    n_cc, _, stats, _ = cv2.connectedComponentsWithStats(bw)
    strokes = []
    for i in range(1, n_cc):
        x, y, w, h, area = stats[i]
        if 16 <= h <= 36 and 2 <= w <= 32 and area >= 30 and (y0 + y) <= 254:
            strokes.append((x0 + x, y0 + y, w, h))
    strokes.sort(key=lambda s: s[0])
    clusters = []
    for s in strokes:
        if clusters and s[0] - (clusters[-1][-1][0] + clusters[-1][-1][2]) <= 32:
            clusters[-1].append(s)
        else:
            clusters.append([s])
    cards = []
    for cl in clusters:
        bx1 = max(0, min(s[0] for s in cl) - 2)
        by1 = max(y0, min(s[1] for s in cl) - 2)
        bx2 = min(lm.BASE[0], max(s[0] + s[2] for s in cl) + 2)
        by2 = min(y1, max(s[1] + s[3] for s in cl) + 2)
        rank = _roman_rank(fr[by1:by2, bx1:bx2])
        if rank > 0:
            cards.append((rank, bx1, by1))
    if cards:
        # Highest Roman numeral; ties -> leftmost (smallest bx)
        best = max(cards, key=lambda c: (c[0], -c[1]))
        cx, cy = best[1] + 85, best[2] + 150
        ctx.logger.log(41, ctx.floor, st, f"pick reward card rank={best[0]} (of {len(cards)})", pt=_b2s(cx, cy, rect))
    else:
        cx, cy = 580, 400
    ctx.act_click(41, st, "reward_card", _b2s(cx, cy, rect), delay=ACTION_DELAY, rect=rect)
    ok = confirm_once(ctx, 41, st, ["mirror/confirm_reward", "confirm", "mirror/confirm_gift"], roi=(550, 520, 1250, 780), frame=fr if ctx.dry else None, rect=rect, timeout=4, delay=ACTION_DELAY)
    if ok and not ctx.dry:
        # Poll up to 3.0s until REWARD_CARD header disappears so slow CONNECTING never triggers a stale 2nd click onto REWARD_GIFTS
        t_end = lm.time.time() + 3.0
        while lm.time.time() < t_end and not lm.stop_ev.is_set():
            if not match_ms("mirror/reward_hdr", lm.grab(rect), rect, (180, 40, 1080, 210), 0.74):
                break
            lm.sleep(0.4)
        lm.sleep(ACTION_DELAY)
    return ok

def h_reward_gifts(ctx, fr, rect, step, st, name, pt, sc):
    # S42: aspect-calibrated multi-signal card detection (acquire_gift + mounting_trials + OCR) for 1/2/3/4 cards
    import re
    anchors = []
    for tpl_name, roi in (("mirror/acquire_gift", (80, 140, 1460, 290)), ("mirror/mounting_trials", (80, 440, 1480, 560))):
        pts = lm.find(tpl_name, 0.72, all=True, frame=fr, rect=rect, roi=roi) or []
        for sx, sy in pts:
            bx, _ = _s2b(sx, sy, rect)
            anchors.append(bx)
    if len(anchors) < 2:
        for txt, (bx, _), _ in ocr.read_lines(fr, roi=(80, 140, 1460, 560), min_conf=0.45):
            low = txt.lower()
            if "acquire" in low or "mounting" in low:
                anchors.append(bx)
    anchors.sort()
    # Deduplicate horizontal anchors belonging to the same card (card width ~310px in BASE)
    uniq = []
    for bx in anchors:
        if not uniq or bx - uniq[-1] > 140:
            uniq.append(bx)
        else:
            uniq[-1] = (uniq[-1] + bx) // 2
    if uniq:
        slots = [(max(0, bx - 210), min(lm.BASE[0], bx + 90), max(80, bx - 60)) for bx in uniq]
    else:
        slots = [(115, 425, 270), (445, 755, 600), (775, 1085, 930), (1105, 1415, 1260)]
    need = None
    for txt, _, _ in ocr.read_lines(fr, roi=GIFT_BTN_ROI, min_conf=0.45):
        m = re.search(r"[0-2]\s*/\s*([1-3])", txt)
        if m:
            need = int(m.group(1))
            break
    if need is None:
        need = 2 if len(slots) >= 4 else 1
    need = max(1, min(len(slots), need))
    scored = []
    for i, (x1, x2, cx) in enumerate(slots):
        roi = (x1, 520, x2, 680)
        if match_ms("mirror/maxhp_25", fr, rect, roi, 0.74):
            pen = 2.5
        elif match_ms("mirror/maxhp_5", fr, rect, roi, 0.74):
            pen = 5.0
        elif match_ms("mirror/maxhp_txt", fr, rect, roi, 0.74):
            pen = 10.0
        else:
            pen = 0.0
        owned = 1 if ocr.find_text(fr, "owned", roi=(max(0, x1 - 20), 140, x2, 235), rect=rect, min_conf=0.50) else 0
        scored.append((pen, owned, i, cx))
    scored.sort(key=lambda t: (t[0], t[1], t[2]))
    picks = scored[:need]
    ctx.logger.log(42, ctx.floor, st, f"pick {need} gifts least MaxHP: {[(p[2]+1, p[0]) for p in picks]}")
    for _, _, idx, cx in picks:
        ctx.act_click(42, st, f"reward_gift_{idx+1}", _b2s(cx, 380, rect), delay=ACTION_DELAY, rect=rect)
    sh = match_ms("mirror/gift_select", fr if ctx.dry else lm.grab(rect), rect, GIFT_BTN_ROI, 0.74)
    if not sh:
        ctx.logger.log(42, ctx.floor, st, f"gift_select not found (best={lm.last_score.get('mirror/gift_select')})")
        return False
    ok = ctx.act_click(42, st, "mirror/gift_select", sh[0], score=sh[1], delay=ACTION_DELAY, rect=rect)
    if ok and not ctx.dry:
        lm.sleep(ACTION_DELAY)
    return ok

def h_progress(ctx, fr, rect, step, st, name, pt, sc):
    fh = match_ms("mirror/forfeit", fr, rect, (260, 380, 1260, 740), 0.74)
    if fh:
        return ctx.act_click(47, st, "mirror/forfeit", fh[0], score=fh[1], delay=0.45, rect=rect)
    ofh = ocr.find_text(fr, "forfeit", roi=(260, 380, 1260, 740), rect=rect)
    if ofh:
        return ctx.act_click(47, st, "ocr:forfeit", ofh[0], score=ofh[1], delay=0.45, rect=rect)
    ctx.logger.log(47, ctx.floor, st, f"forfeit not found (best={lm.last_score.get('mirror/forfeit')})")
    return False

def h_quit_confirm(ctx, fr, rect, step, st, name, pt, sc):
    return confirm_once(ctx, 48, st, ["mirror/confirm_grace", "confirm", "mirror/confirm_gift"], roi=(640, 460, 1280, 760), thr=0.72, frame=fr, rect=rect, delay=0.5)

def h_defeat(ctx, fr, rect, step, st, name, pt, sc):
    return confirm_once(ctx, 48, st, ["confirm", "victory_confirm", "mirror/confirm_reward", "mirror/confirm_gift"], roi=(1120, 540, 1525, 780), frame=fr, rect=rect, delay=0.5)

def h_summary(ctx, fr, rect, step, st, name, pt, sc):
    ch = match_ms("mirror/claim_rewards", fr, rect, (1150, 580, 1520, 810), 0.74)
    if ch:
        return ctx.act_click(49, st, "mirror/claim_rewards", ch[0], score=ch[1], delay=0.5, rect=rect)
    och = ocr.find_text(fr, "claim", roi=(1100, 580, 1520, 810), rect=rect)
    if och:
        return ctx.act_click(49, st, "ocr:claim_rewards", och[0], score=och[1], delay=0.5, rect=rect)
    nh = match_ms("mirror/next", fr, rect, (960, 620, 1300, 800), 0.74)
    if nh:
        return ctx.act_click(49, st, "mirror/next", nh[0], score=nh[1], delay=0.4, rect=rect)
    return ctx.act_click(49, st, name, pt, score=sc, delay=0.4, rect=rect)

def h_claim_modal(ctx, fr, rect, step, st, name, pt, sc):
    # Q6: check green "-5" on Claim button (red/dim -> insufficient Enkephalin -> abort immediately)
    if not ctx.dry and not ctx.cfg.get("auto_charge_before_claim", False):
        bgr = _grab_bgr(rect)
        bx = int((pt[0] - rect[0]) * lm.BASE[0] / rect[2])
        by = int((pt[1] - rect[1]) * lm.BASE[1] / rect[3])
        patch = bgr[max(0, by - 25):min(lm.BASE[1], by + 25), max(0, bx + 40):min(lm.BASE[0], bx + 150)]
        if patch.size > 0:
            # Red channel dominating green channel means insufficient Enkephalin (-5 shown in red)
            r_mean, g_mean = float(patch[:, :, 2].mean()), float(patch[:, :, 1].mean())
            if r_mean > g_mean + 25:
                ctx.logger.log(50, ctx.floor, st, "Abort: insufficient Enkephalin for Claim -5 (Q6)")
                return False
    ctx.act_click(50, st, "mirror/claim_5", pt, score=sc, times=1, delay=0.5, rect=rect)
    if not ctx.dry:
        if confirm_once(ctx, 51, "CLAIM_CONFIRM", ["mirror/confirm_grace", "confirm", "mirror/confirm_gift"], roi=(640, 460, 1280, 760), thr=0.72, timeout=2.0, delay=0.5):
            ctx.claimed = True
    return True

def h_claim_confirm(ctx, fr, rect, step, st, name, pt, sc):
    ok = confirm_once(ctx, 51, st, ["mirror/confirm_grace", "confirm", "mirror/confirm_gift"], roi=(640, 460, 1280, 760), thr=0.72, frame=fr, rect=rect, delay=0.5)
    if ok:
        ctx.claimed = True
    return ok

def h_pass_levelup(ctx, fr, rect, step, st, name, pt, sc):
    return confirm_once(ctx, 51, st, ["confirm", "mirror/confirm_gift"], roi=(460, 540, 1100, 790), frame=fr, rect=rect, delay=0.5)

HANDLERS = {
    "MAIN": h_main,
    "DRIVE": h_drive,
    "DUNGEON_SELECT": h_dungeon_select,
    "ENTER_DIALOG": h_enter_dialog,
    "TEAM_SELECT": h_team_select,
    "CONFIRM_DIALOG": h_confirm_dialog,
    "GRACE": h_grace,
    "GRACE_CONFIRM": h_grace_confirm,
    "START_GIFT": h_start_gift,
    "GIFT_GET": h_gift_get,
    "GIFT_SEARCH": h_gift_search,
    "THEME_PACK": h_theme_pack,
    "GIFT_CHOICE": h_gift_choice,
    "LOADING": h_loading,
    "MAP": h_map,
    "NODE_PANEL": h_node_panel,
    "BATTLE_PREP": h_battle_prep,
    "BATTLE": h_battle,
    "EVENT_TEXT": h_event_text,
    "EVENT_CHOICE": h_event_choice,
    "EVENT_WAIT": h_event_wait,
    "EVENT_CHECK_PICK": h_event_check,
    "EVENT_CHECK": h_event_check,
    "SHOP": h_shop,
    "SHOP_LEAVE_CONFIRM": h_shop_leave_confirm,
    "REWARD_CARD": h_reward_card,
    "REWARD_GIFTS": h_reward_gifts,
    "PROGRESS": h_progress,
    "QUIT_CONFIRM": h_quit_confirm,
    "DEFEAT": h_defeat,
    "SUMMARY": h_summary,
    "CLAIM_MODAL": h_claim_modal,
    "CLAIM_CONFIRM": h_claim_confirm,
    "PASS_LEVELUP": h_pass_levelup,
}
