import cv2
import limbus_macro as lm
from mirror import ocr

# (state, step, [templates], roi_in_1532x814_or_None, thr)
SCREENS = [
    ("DEFEAT", 48, ["mirror/defeat"], (760, 40, 1480, 320), 0.78),
    ("QUIT_CONFIRM", 48, ["mirror/quit_hdr"], (300, 160, 1230, 560), 0.78),
    ("PROGRESS", 47, ["mirror/progress_hdr"], (280, 80, 1250, 320), 0.72),
    ("CLAIM_CONFIRM", 51, ["mirror/claim_hdr"], (300, 180, 1230, 520), 0.78),
    ("PASS_LEVELUP", 51, ["mirror/pass_levelup"], (300, 40, 1230, 260), 0.78),
    ("CLAIM_MODAL", 50, ["mirror/claim_5"], (860, 540, 1490, 790), 0.78),
    ("SUMMARY", 49, ["mirror/claim_rewards", "mirror/next"], (760, 580, 1520, 810), 0.76),
    ("GIFT_GET", 8, ["mirror/confirm_gift"], (420, 560, 1110, 800), 0.78),
    ("BATTLE", 22, ["mirror/battle_max", "battle_max", "win_rate", "mirror/battle_pause"], (1080, 0, 1532, 720), 0.74),
    ("GRACE_CONFIRM", 6, ["mirror/grace_confirm_hdr"], (260, 70, 1260, 220), 0.80),
    ("ENTER_DIALOG", 3, ["mirror/enter_btn"], (640, 440, 1260, 760), 0.74),
    ("SHOP_LEAVE_CONFIRM", 37, ["mirror/leave_confirm_hdr"], (300, 200, 1230, 520), 0.78),
    ("LOADING", 21, ["now_loading"], (1200, 680, 1532, 814), 0.72),
    ("BATTLE_PREP", 20, ["to_battle"], (1180, 580, 1532, 814), 0.76),
    ("REWARD_CARD", 41, ["mirror/reward_hdr"], (180, 40, 1080, 210), 0.76),
    ("REWARD_GIFTS", 42, ["mirror/mounting_trials", "mirror/maxhp_5", "mirror/maxhp_25"], (80, 460, 1500, 700), 0.76),
    ("GIFT_CHOICE", 14, ["mirror/acquire_gift"], (240, 140, 1300, 260), 0.76),
    ("THEME_PACK", 11, ["mirror/theme_hdr_f1", "mirror/theme_hdr_f2", "mirror/theme_hdr_f3", "mirror/theme_hdr_f4"], (460, 80, 1080, 220), 0.76),
    ("CONFIRM_DIALOG", 4, ["mirror/confirm_grace", "confirm", "mirror/confirm_gift"], (680, 480, 1240, 740), 0.72),
    ("GIFT_SEARCH", 9, ["mirror/gift_search_hdr"], (120, 0, 520, 110), 0.76),
    ("START_GIFT", 7, ["mirror/start_gift_hdr", "mirror/kw_pierce"], (120, 120, 1320, 740), 0.76),
    ("GRACE", 5, ["mirror/grace_hdr"], (60, 0, 720, 140), 0.74),
    ("TEAM_SELECT", 4, ["mirror/confirm_team"], (1180, 560, 1532, 814), 0.74),
    ("EVENT_CHECK", 28, ["mirror/commence"], (1150, 620, 1532, 814), 0.78),
    ("EVENT_TEXT", 24, ["mirror/continue", "mirror/skip_red"], (1150, 620, 1532, 814), 0.78),
    ("EVENT_CHOICE", 25, ["mirror/proceed", "mirror/to_gain", "mirror/choices_hdr"], (600, 100, 1520, 810), 0.84),
    ("EVENT_CHECK_PICK", 28, ["mirror/very_high", "mirror/high", "mirror/normal_odds"], (20, 660, 1120, 735), 0.74),
    ("EVENT_WAIT", 28, ["mirror/skip_red"], (1150, 620, 1532, 814), 0.65),
    ("SHOP", 36, ["mirror/leave_btn"], (1160, 640, 1532, 814), 0.78),
    ("NODE_PANEL", 19, ["mirror/enter_node"], (1160, 540, 1532, 780), 0.78),
    ("MAP", 16, ["mirror/map_hdr", "mirror/node_start", "mirror/node_boss", "mirror/node_sword"], (0, 80, 1532, 680), 0.72),
    ("DUNGEON_SELECT", 2, ["mirror/dungeon08"], (220, 0, 1320, 260), 0.78),
    ("DRIVE", 1, ["mirror/tile"], (320, 140, 780, 440), 0.72),
    ("MAIN", 1, ["mirror/main_window", "drive"], (900, 640, 1532, 814), 0.75),
]

SCREEN_MAP = {s[0]: s for s in SCREENS}

TRANSITIONS = {
    "MAIN": ["DRIVE", "DUNGEON_SELECT"],
    "DRIVE": ["DUNGEON_SELECT", "ENTER_DIALOG"],
    "DUNGEON_SELECT": ["ENTER_DIALOG", "TEAM_SELECT"],
    "ENTER_DIALOG": ["TEAM_SELECT", "LOADING"],
    "TEAM_SELECT": ["CONFIRM_DIALOG", "GRACE", "LOADING"],
    "CONFIRM_DIALOG": ["GRACE", "LOADING", "MAP"],
    "GRACE": ["GRACE_CONFIRM", "START_GIFT"],
    "GRACE_CONFIRM": ["START_GIFT", "LOADING"],
    "START_GIFT": ["GIFT_GET", "GIFT_SEARCH"],
    "GIFT_GET": ["GIFT_SEARCH", "THEME_PACK", "MAP"],
    "GIFT_SEARCH": ["GIFT_GET", "THEME_PACK", "LOADING"],
    "THEME_PACK": ["GIFT_CHOICE", "GIFT_GET", "REWARD_GIFTS", "MAP", "PROGRESS", "LOADING"],
    "GIFT_CHOICE": ["GIFT_GET", "MAP", "LOADING"],
    "MAP": ["NODE_PANEL", "MAP", "LOADING"],
    "NODE_PANEL": ["BATTLE_PREP", "EVENT_TEXT", "EVENT_CHOICE", "SHOP", "LOADING"],
    "BATTLE_PREP": ["LOADING", "BATTLE"],
    "LOADING": ["BATTLE", "MAP", "THEME_PACK", "MAIN", "REWARD_CARD", "DEFEAT"],
    "BATTLE": ["REWARD_CARD", "DEFEAT", "LOADING", "MAP"],
    "EVENT_TEXT": ["EVENT_CHOICE", "EVENT_CHECK", "GIFT_GET", "MAP"],
    "EVENT_CHOICE": ["EVENT_TEXT", "EVENT_WAIT", "EVENT_CHECK", "EVENT_CHECK_PICK", "GIFT_GET", "MAP"],
    "EVENT_WAIT": ["EVENT_CHECK_PICK", "EVENT_CHECK", "EVENT_TEXT", "EVENT_CHOICE"],
    "EVENT_CHECK_PICK": ["EVENT_CHECK", "EVENT_TEXT", "GIFT_GET", "MAP"],
    "EVENT_CHECK": ["EVENT_TEXT", "GIFT_GET", "MAP"],
    "SHOP": ["SHOP_LEAVE_CONFIRM", "MAP"],
    "SHOP_LEAVE_CONFIRM": ["MAP", "LOADING"],
    "REWARD_CARD": ["REWARD_GIFTS", "GIFT_GET", "THEME_PACK", "MAP"],
    "REWARD_GIFTS": ["GIFT_GET", "THEME_PACK", "MAP"],
    "PROGRESS": ["QUIT_CONFIRM"],
    "QUIT_CONFIRM": ["DEFEAT", "LOADING"],
    "DEFEAT": ["SUMMARY", "LOADING"],
    "SUMMARY": ["CLAIM_MODAL", "SUMMARY"],
    "CLAIM_MODAL": ["CLAIM_CONFIRM"],
    "CLAIM_CONFIRM": ["PASS_LEVELUP", "MAIN", "LOADING"],
    "PASS_LEVELUP": ["MAIN", "LOADING"],
}

def match_ms(name, frame, rect, roi, thr):
    tpl = lm.load_tpl(name)
    if tpl is None:
        return None
    pt = lm.find(name, thr=thr, frame=frame, rect=rect, roi=roi)
    sc = lm.last_score.get(name, 0.0)
    if pt:
        return pt, sc
    # Multi-scale fallback (+/-7%) when docx crop scale differs slightly from live 1532x814 frame
    if sc < 0.50:
        return None
    ox, oy = (max(0, roi[0]), max(0, roi[1])) if roi else (0, 0)
    g = frame[oy:min(frame.shape[0], roi[3]), ox:min(frame.shape[1], roi[2])] if roi else frame
    prof = lm.scan_screen_profile(rect)
    pfx, pfy = prof["fx"], prof["fy"]
    ar_diff = (abs(pfx - 1.0) > 0.02 or abs(pfy - 1.0) > 0.02)
    tries = [(s, pfx, pfy) for s in (1.0, 0.93, 1.07)] if ar_diff else []
    tries.extend([(0.93, 1.0, 1.0), (1.07, 1.0, 1.0)])
    for s, fx, fy in tries:
        th, tw = int(tpl.shape[0] * fy * s), int(tpl.shape[1] * fx * s)
        if th < 8 or tw < 8 or th > g.shape[0] or tw > g.shape[1]:
            continue
        _, mv, _, ml = cv2.minMaxLoc(cv2.matchTemplate(g, cv2.resize(tpl, (tw, th)), cv2.TM_CCOEFF_NORMED))
        if mv >= thr:
            lm.last_score[name] = round(float(mv), 3)
            bx, by = ml[0] + ox + tw / 2, ml[1] + oy + th / 2
            return (rect[0] + int(bx * rect[2] / lm.BASE[0]), rect[1] + int(by * rect[3] / lm.BASE[1])), float(mv)
    return None

def _match_entry(entry, frame, rect):
    state, step, tpls, roi, thr = entry
    for name in tpls:
        hit = match_ms(name, frame, rect, roi, thr)
        if hit:
            # Separate active red SKIP (EVENT_TEXT) from disabled grey SKIP (EVENT_WAIT)
            if state == "EVENT_TEXT" and name == "mirror/skip_red" and float(frame[700:770, 1260:1455].mean()) < 75:
                continue
            return state, step, name, hit[0], hit[1]
    return None

def _refine_hit(hit, frame, rect):
    """P0/P1 guard: prefer foreground modal (CONFIRM / CLAIM_MODAL / PROGRESS) over background screen via OCR."""
    st = hit[0]
    if st in ("TEAM_SELECT", "SHOP", "GRACE", "GIFT_SEARCH", "PROGRESS", "CLAIM_MODAL", "SUMMARY"):
        oh = ocr.find_text(frame, "confirm", roi=(680, 460, 1220, 740), rect=rect)
        if oh:
            return ("CLAIM_CONFIRM", 51, "ocr:confirm", oh[0], oh[1]) if st in ("CLAIM_MODAL", "SUMMARY") else ("CONFIRM_DIALOG", hit[1], "ocr:confirm", oh[0], oh[1])
    if st == "SUMMARY":
        och = ocr.find_text(frame, "claim", roi=(860, 540, 1220, 690), rect=rect)
        if och:
            return "CLAIM_MODAL", 50, "ocr:claim_5", och[0], och[1]
    elif st == "THEME_PACK":
        ofh = ocr.find_text(frame, "forfeit", roi=(420, 420, 820, 620), rect=rect)
        if ofh:
            return "PROGRESS", 47, "ocr:forfeit", ofh[0], ofh[1]
    elif st == "MAP":
        rh = match_ms("mirror/reward_hdr", frame, rect, (180, 40, 1080, 210), 0.74)
        if rh:
            return "REWARD_CARD", 41, "mirror/reward_hdr", rh[0], rh[1]
        mh = match_ms("mirror/mounting_trials", frame, rect, (80, 460, 1500, 700), 0.74)
        if mh:
            return "REWARD_GIFTS", 42, "mirror/mounting_trials", mh[0], mh[1]
    return hit

def classify(frame, last_state=None, rect=None):
    rect = rect or (0, 0, lm.BASE[0], lm.BASE[1])
    checked = set()
    for st in TRANSITIONS.get(last_state, ()):
        if st in SCREEN_MAP:
            checked.add(st)
            hit = _match_entry(SCREEN_MAP[st], frame, rect)
            if hit:
                return _refine_hit(hit, frame, rect)
    for entry in SCREENS:
        if entry[0] in checked:
            continue
        hit = _match_entry(entry, frame, rect)
        if hit:
            return _refine_hit(hit, frame, rect)
    return "UNKNOWN", 0, None, None, 0.0

def read_floor(frame, rect=None):
    # Match only the digit slice (" 1 ".." 4 ") of theme_hdr_f1..f4 so shared text doesn't drown out the floor number
    g = frame[80:220, 660:900]
    best_f, best_sc = None, 0.72
    for f in (1, 2, 3, 4):
        tpl = lm.load_tpl(f"mirror/theme_hdr_f{f}")
        if tpl is None:
            continue
        w = tpl.shape[1]
        sub = tpl[:, int(w * 0.48):int(w * 0.60)]
        for s in (1.0, 0.93, 1.07):
            sh, sw = int(sub.shape[0] * s), int(sub.shape[1] * s)
            if sh < 8 or sw < 8 or sh > g.shape[0] or sw > g.shape[1]:
                continue
            t = sub if s == 1.0 else cv2.resize(sub, (sw, sh))
            mv = float(cv2.minMaxLoc(cv2.matchTemplate(g, t, cv2.TM_CCOEFF_NORMED))[1])
            if mv > best_sc:
                best_f, best_sc = f, mv
    return best_f
