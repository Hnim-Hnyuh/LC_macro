import ctypes, os, time
import cv2, mss, numpy as np, pygetwindow as gw
from core.state import (
    ASSETS_DIR, BASE, U32, R, P, cfg, stop_ev, tls,
    tpl_cache, missing, last_score, last_scale, scale_cache, _hwnd,
)

# CR-4: Unified template registry {name: (default_thr, default_roi, default_bright, default_raw)}
TPL = {
    "drive": (0.72, None, 0, False),
    "energy_bar": (0.72, None, 0, False),
    "tab_lunacy": (0.72, None, 0, False),
    "tab_modules": (0.72, None, 0, False),
    "recharge_text": (0.72, None, 0, False),
    "daily_count_2": (0.83, None, 0, False),
    "btn_max": (0.72, None, 0, False),
    "confirm": (0.72, None, 0, False),
    "luxcavation": (0.72, None, 0, False),
    "exp_tab": (0.72, None, 0, False),
    "thread_tab": (0.72, None, 0, False),
    "skip_battle": (0.72, None, 0, False),
    "thread_skip_battle": (0.72, None, 35, False),
    "consecutive_battle": (0.72, None, 0, False),
    "btn_plus": (0.72, None, 0, False),
    "diff_lv60": (0.82, None, 0, False),
    "result_ok": (0.72, None, 0, False),
    "now_loading": (0.72, None, 0, False),
    "teams_hdr": (0.72, None, 0, True),
    "selected_banner": (0.80, None, 0, True),
    "to_battle": (0.78, None, 0, True),
    "battle_max": (0.72, None, 0, True),
    "battle_start": (0.75, None, 0, True),
    "win_rate": (0.74, None, 0, True),
    "victory": (0.78, None, 0, True),
    "victory_confirm": (0.72, None, 0, False),
}

def get_rect(focus=False):
    h = _hwnd[0]
    if not h or not U32.IsWindow(h) or focus:
        ws = gw.getWindowsWithTitle("LimbusCompany")
        if not ws:
            raise RuntimeError("LimbusCompany window not found")
        w = ws[0]
        if focus:
            if w.isMinimized:
                w.restore()
            try:
                w.activate()
            except Exception:
                pass
        h = _hwnd[0] = getattr(w, "_hWnd", 0)
        if not h:
            return w.left, w.top, w.width, w.height
    r, p = R(), P(0, 0)
    if U32.GetClientRect(h, ctypes.byref(r)) and U32.ClientToScreen(h, ctypes.byref(p)) and r.r > 0 and r.b > 0:
        return p.x, p.y, r.r, r.b
    _hwnd[0] = 0
    return get_rect(focus=True)

def grab_raw(rect):
    sct = getattr(tls, "sct", None) or setattr(tls, "sct", mss.mss()) or tls.sct
    im = np.asarray(sct.grab({"left": rect[0], "top": rect[1], "width": rect[2], "height": rect[3]}))
    return cv2.cvtColor(im, cv2.COLOR_BGRA2GRAY)

def grab(rect):
    return cv2.resize(grab_raw(rect), BASE)

def fb_pt(name, rect):
    fb = cfg["fallback"].get(name)
    return (rect[0] + int(fb[0] * rect[2]), rect[1] + int(fb[1] * rect[3])) if fb else None

def load_tpl(name, log=None):
    if name in tpl_cache:
        return tpl_cache[name]
    p = os.path.join(ASSETS_DIR, f"{name}.png")
    if not os.path.exists(p):
        if name not in missing:
            missing.add(name)
            if log:
                log(f"Missing: {p}")
        return None
    tpl_cache[name] = cv2.imread(p, cv2.IMREAD_GRAYSCALE)
    return tpl_cache[name]

screen_profile = {"rect": None, "w": BASE[0], "h": BASE[1], "aspect": BASE[0] / float(BASE[1]), "fx": 1.0, "fy": 1.0}

def scan_screen_profile(rect=None, log=None):
    """Scan player's game client aspect ratio vs BASE (1532x814) and calibrate template (fx, fy)."""
    r = rect or get_rect()
    w, h = max(1, int(r[2])), max(1, int(r[3]))
    base_ar = BASE[0] / float(BASE[1])
    rect_ar = w / float(h)
    if abs(rect_ar - base_ar) / base_ar < 0.02:
        fx, fy = 1.0, 1.0
    elif rect_ar < base_ar:
        fx, fy = 1.0, rect_ar / base_ar
    else:
        fx, fy = base_ar / rect_ar, 1.0
    changed = (screen_profile["w"] != w or screen_profile["h"] != h)
    screen_profile.update({"rect": tuple(r), "w": w, "h": h, "aspect": rect_ar, "fx": fx, "fy": fy})
    if changed:
        scale_cache.clear()
        if log:
            log(f"Screen profile: {w}x{h} (AR={rect_ar:.3f} vs BASE={base_ar:.3f}) -> scale=({fx:.3f},{fy:.3f})")
    return dict(screen_profile)

def _match_tpl(g, tpl, s=1.0, fx=1.0, fy=1.0):
    th, tw = tpl.shape[:2]
    sx, sy = s * fx, s * fy
    if abs(sx - 1.0) > 0.015 or abs(sy - 1.0) > 0.015:
        tw, th = max(4, int(round(tw * sx))), max(4, int(round(th * sy)))
        if th > g.shape[0] or tw > g.shape[1]:
            return None, -1.0, (0, 0), tw, th
        tpl = cv2.resize(tpl, (tw, th), interpolation=cv2.INTER_AREA if (sx < 1.0 or sy < 1.0) else cv2.INTER_LINEAR)
    elif th > g.shape[0] or tw > g.shape[1]:
        return None, -1.0, (0, 0), tw, th
    res = cv2.matchTemplate(g, tpl, cv2.TM_CCOEFF_NORMED)
    _, mv, _, ml = cv2.minMaxLoc(res)
    return res, float(mv), ml, tw, th

def find(name, thr=None, all=False, log=None, bright=None, frame=None, rect=None, raw=None, roi=None, scale=None):
    spec = TPL.get(name)
    if thr is None:
        thr = spec[0] if spec else 0.72
    if roi is None and spec:
        roi = spec[1]
    if bright is None:
        bright = spec[2] if spec else 0
    if raw is None:
        raw = spec[3] if (spec and frame is None) else False
    rect = rect or get_rect()
    tpl = load_tpl(name, log)
    if tpl is None:
        pt = fb_pt(name, rect)
        return ([pt] if all else pt) if pt else None
    g = (grab_raw(rect) if raw else grab(rect)) if frame is None else frame
    ox, oy = 0, 0
    if roi:
        ox, oy, rx2, ry2 = max(0, roi[0]), max(0, roi[1]), min(g.shape[1], roi[2]), min(g.shape[0], roi[3])
        g = g[oy:ry2, ox:rx2]
    prof = scan_screen_profile(rect) if not raw else {"fx": 1.0, "fy": 1.0}
    pfx, pfy = (1.0, 1.0) if raw else (prof["fx"], prof["fy"])
    ckey = (name, rect[2], rect[3]) if raw else (name, rect[2], rect[3], BASE[0], BASE[1])
    cached = scale_cache.get(ckey)
    if scale is not None:
        s0, fx0, fy0 = float(scale), pfx, pfy
    elif isinstance(cached, tuple) and len(cached) == 3:
        s0, fx0, fy0 = cached
    elif cached is not None:
        s0, fx0, fy0 = float(cached), pfx, pfy
    else:
        s0 = scale_cache.get(("_raw", rect[2], rect[3]), 1.0) if raw else 1.0
        fx0, fy0 = pfx, pfy
    res, mv, ml, tw, th = _match_tpl(g, tpl, s0, fx0, fy0)
    best_s, best_fx, best_fy = s0, fx0, fy0
    ar_diff = (abs(pfx - 1.0) > 0.02 or abs(pfy - 1.0) > 0.02)
    if scale is None and (mv < thr or (all and ar_diff and mv < 0.85)):
        if raw:
            est = rect[3] / 860.0
            cands = [(s, 1.0, 1.0) for s in (est, rect[3] / BASE[1], 1.0, est * 0.94, est * 1.06, est * 0.88, est * 1.12, 0.75, 0.85, 0.92, 1.08, 1.18, 1.28, 1.40)]
        elif mv >= 0.45 or ar_diff:
            cands = []
            if ar_diff:
                cands.extend([(1.0, pfx, pfy), (1.0, 1.0, 1.0), (0.93, pfx, pfy), (1.07, pfx, pfy), (0.96, pfx, pfy), (1.04, pfx, pfy)])
            cands.extend([(1.0, 1.0, 1.0), (0.93, 1.0, 1.0), (1.07, 1.0, 1.0), (0.96, 1.0, 1.0), (1.04, 1.0, 1.0)])
        else:
            cands = []
        tried = [(s0, fx0, fy0)]
        for s, fx, fy in cands:
            if not (0.45 <= s <= 2.2) or any(abs(s - ts) < 0.02 and abs(fx - tfx) < 0.02 and abs(fy - tfy) < 0.02 for ts, tfx, tfy in tried):
                continue
            tried.append((s, fx, fy))
            r2, v2, l2, w2, h2 = _match_tpl(g, tpl, s, fx, fy)
            if v2 > mv:
                res, mv, ml, tw, th, best_s, best_fx, best_fy = r2, v2, l2, w2, h2, s, fx, fy
            if mv >= thr and not (all and ar_diff and mv < 0.85):
                break
        if mv >= thr:
            scale_cache[ckey] = (best_s, best_fx, best_fy)
            if raw:
                scale_cache[("_raw", rect[2], rect[3])] = best_s
    if res is None:
        return None
    last_score[name], last_scale[name] = round(float(mv), 3), best_s
    to_scr = (lambda x, y: (rect[0] + int(x + ox), rect[1] + int(y + oy))) if raw else (lambda x, y: (rect[0] + int((x + ox) * rect[2] / BASE[0]), rect[1] + int((y + oy) * rect[3] / BASE[1])))
    if not all and not bright:
        return to_scr(ml[0] + tw / 2, ml[1] + th / 2) if mv >= thr else None
    dil = cv2.dilate(res, np.ones((max(3, th // 2), max(3, tw // 2)), np.uint8))
    ys, xs = np.where((res >= thr) & (res == dil))
    if not len(xs):
        return None
    pts = [(int(x), int(y), float(g[y:y + th, x:x + tw].mean()) if bright else float(res[y, x])) for y, x in zip(ys, xs)]
    if bright:
        best = max(pts, key=lambda c: c[2])
        return to_scr(best[0] + tw / 2, best[1] + th / 2) if best[2] >= bright else None
    return [to_scr(x + tw / 2, y + th / 2) for x, y, _ in sorted(pts, key=lambda c: c[2], reverse=True)]

def wait_find(name, timeout=8, thr=None, all=False, log=None, bright=None, raw=None, roi=None):
    end = time.time() + timeout
    while time.time() < end:
        if stop_ev.is_set():
            raise InterruptedError("Stopped")
        r = find(name, thr, all, log, bright, raw=raw, roi=roi)
        if r:
            return r
        if stop_ev.wait(0.3):
            raise InterruptedError("Stopped")
    return None

def req(val, name, ctx, log):
    if not val:
        log(f"Abort {ctx}: {name} not found (best={last_score.get(name)})")
    return val
