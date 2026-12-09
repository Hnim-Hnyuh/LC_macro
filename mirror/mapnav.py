import cv2, numpy as np
import limbus_macro as lm

NODE_TPLS = [
    ("start", "mirror/node_start", 0.50, False),
    ("boss", "mirror/node_boss", 0.65, False),
    ("boss", "mirror/node_boss_r", 0.65, False),
    ("boss", "mirror/node_boss_shield", 0.78, False),
    ("shop", "mirror/node_shop", 0.56, False),
    ("shop", "mirror/node_shop_r", 0.56, False),
    ("question", "mirror/node_question", 0.68, True),
    ("danger", "mirror/node_danger_a", 0.72, True),
    ("danger", "mirror/node_danger_b", 0.72, True),
    ("danger", "mirror/node_danger_c", 0.72, True),
    ("battle", "mirror/node_sword", 0.60, True),
    ("battle", "mirror/node_sword_h", 0.72, True),
]

def _is_glowing(hsv, cx, cy):
    h, w = hsv.shape[:2]
    p = hsv[max(0, cy - 28):min(h, cy + 28), max(0, cx - 32):min(w, cx + 32)]
    if p.size == 0:
        return False
    cyan = (p[:, :, 0] >= 85) & (p[:, :, 0] <= 108) & (p[:, :, 1] >= 110) & (p[:, :, 2] >= 155)
    warm = ((p[:, :, 0] <= 24) | (p[:, :, 0] >= 166)) & (p[:, :, 1] >= 120) & (p[:, :, 2] >= 120)
    return int(np.count_nonzero(cyan | warm)) >= 40

def detect_nodes(frame, rect=None, bgr=None):
    rect = rect or (0, 0, lm.BASE[0], lm.BASE[1])
    roi = (0, 145, lm.BASE[0], 650)
    nodes = []
    for kind, tpl, thr, multi in NODE_TPLS:
        if lm.load_tpl(tpl) is None:
            continue
        if not multi and any(n["kind"] == kind for n in nodes):
            continue
        if multi:
            pts = lm.find(tpl, thr=thr, all=True, frame=frame, rect=rect, roi=roi) or []
        else:
            p = lm.find(tpl, thr=thr, all=False, frame=frame, rect=rect, roi=roi)
            pts = [p] if p else []
        for x, y in pts:
            if not any(abs(x - n["x"]) < 36 and abs(y - n["y"]) < 36 for n in nodes):
                nodes.append({"id": len(nodes), "kind": kind, "tpl": tpl, "x": x, "y": y, "reachable": False})
    # Detect ALL battle & special/danger nodes via bright Cost coin + E.G.O Gift box pair above each hexagon
    # (Regular battle = Coin only; Focused/Risky/Elite danger = Gift Box left of Coin)
    sx, sy = rect[2] / lm.BASE[0], rect[3] / lm.BASE[1]
    coins = lm.find("mirror/node_coin", thr=0.72, all=True, frame=frame, rect=rect, roi=roi) or []
    gboxes = lm.find("mirror/node_gift_box", thr=0.70, all=True, frame=frame, rect=rect, roi=roi) or []
    for cx, cy in coins:
        has_gift = any(-48 * sx <= (gx - cx) <= -22 * sx and abs(gy - cy) <= 14 * sy for gx, gy in gboxes)
        nx = cx - int(14 * sx) if has_gift else cx
        ny = cy + int(30 * sy)
        kind = "danger" if has_gift else "battle"
        existing = next((n for n in nodes if abs(nx - n["x"]) < 42 * sx and abs(ny - n["y"]) < 42 * sy), None)
        if existing is not None:
            if has_gift and existing["kind"] == "battle":
                existing["kind"] = "danger"
                existing["tpl"] = "mirror/node_danger_a"
        else:
            nodes.append({"id": len(nodes), "kind": kind, "tpl": "mirror/node_danger_a" if has_gift else "mirror/node_sword", "x": nx, "y": ny, "reachable": False})
    # Fallback: if no boss detected yet, promote rightmost GiftBox+Coin node with bright-red boss icon underneath
    if bgr is not None and not any(n["kind"] == "boss" for n in nodes):
        hsv_b = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
        dangers = [n for n in nodes if n["kind"] == "danger"]
        if dangers:
            rmost = max(nodes, key=lambda n: n["x"])
            if rmost["kind"] == "danger":
                bx = int((rmost["x"] - rect[0]) * lm.BASE[0] / rect[2])
                by = int((rmost["y"] - rect[1]) * lm.BASE[1] / rect[3])
                p = hsv_b[max(0, by - 30):min(lm.BASE[1], by + 35), max(0, bx - 36):min(lm.BASE[0], bx + 36)]
                if p.size > 0:
                    red_px = int(np.count_nonzero(((p[:, :, 0] <= 10) | (p[:, :, 0] >= 170)) & (p[:, :, 1] >= 140) & (p[:, :, 2] >= 110)))
                    if red_px >= 120:
                        rmost["kind"] = "boss"
                        rmost["tpl"] = "mirror/node_boss_shield"
    # Detect glowing cyan (Normal) or bright orange/red (Hard) reachable hexagons right of the train
    st = next((n for n in nodes if n["kind"] == "start"), None)
    if bgr is not None and st is not None:
        hsv_full = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
        sx_b = (st["x"] - rect[0]) * lm.BASE[0] / rect[2]
        for n in nodes:
            if n["kind"] != "start":
                nx_b = int((n["x"] - rect[0]) * lm.BASE[0] / rect[2])
                ny_b = int((n["y"] - rect[1]) * lm.BASE[1] / rect[3])
                if sx_b + 70 <= nx_b <= sx_b + 250 and _is_glowing(hsv_full, nx_b, ny_b):
                    n["reachable"] = True
        hsv = hsv_full[80:680, :]
        cyan = (hsv[:, :, 0] >= 85) & (hsv[:, :, 0] <= 108) & (hsv[:, :, 1] >= 110) & (hsv[:, :, 2] >= 155)
        warm = ((hsv[:, :, 0] <= 24) | (hsv[:, :, 0] >= 166)) & (hsv[:, :, 1] >= 120) & (hsv[:, :, 2] >= 120)
        mask = (cyan | warm).astype(np.uint8) * 255
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((15, 15), np.uint8))
        n_lbl, _, stats, cents = cv2.connectedComponentsWithStats(mask)
        for i in range(1, n_lbl):
            if stats[i, cv2.CC_STAT_AREA] < 180:
                continue
            cx, cy = float(cents[i][0]), float(cents[i][1]) + 80.0
            if sx_b + 115 <= cx <= sx_b + 240:
                x = rect[0] + int(cx * rect[2] / lm.BASE[0])
                y = rect[1] + int(cy * rect[3] / lm.BASE[1])
                if not any(abs(x - n["x"]) < 45 and abs(y - n["y"]) < 45 for n in nodes):
                    # All danger nodes are already detected via templates + GiftBox/Coin pair; glowing fallback defaults to battle
                    nodes.append({"id": len(nodes), "kind": "battle", "tpl": "mirror/node_sword", "x": x, "y": y, "reachable": True})
    return nodes

def cluster_columns(nodes, col_tol=65, rect=None):
    tol = col_tol * (rect[2] / lm.BASE[0]) if rect else col_tol
    cols = []
    for n in sorted(nodes, key=lambda d: d["x"]):
        if not cols or abs(n["x"] - cols[-1][0]["x"]) > tol:
            cols.append([n])
        else:
            cols[-1].append(n)
    for ci, col in enumerate(cols):
        col.sort(key=lambda d: d["y"])
        for n in col:
            n["col"] = ci
    return cols

def _is_edge_bgr(hsv, p1, p2, samples=14, ratio=0.55):
    h, w = hsv.shape[:2]
    dx, dy = p2[0] - p1[0], p2[1] - p1[1]
    length = max(1.0, float(np.hypot(dx, dy)))
    nx, ny = -dy / length, dx / length
    hits = 0
    for i in range(samples):
        t = 0.25 + 0.50 * i / max(1, samples - 1)
        x = min(w - 1, max(0, int(p1[0] + dx * t)))
        y = min(h - 1, max(0, int(p1[1] + dy * t)))
        p = hsv[max(0, y - 3):min(h, y + 4), max(0, x - 3):min(w, x + 4)]
        bg_vals = []
        for sgn in (-12, 12):
            bx = min(w - 1, max(0, int(x + nx * sgn)))
            by = min(h - 1, max(0, int(y + ny * sgn)))
            bg_vals.append(float(hsv[by, bx, 2]))
        bg_v = min(bg_vals) if bg_vals else 0.0
        cyan = (p[:, :, 0] >= 80) & (p[:, :, 0] <= 125) & (p[:, :, 1] >= 45) & (p[:, :, 2] >= 45)
        red = ((p[:, :, 0] <= 18) | (p[:, :, 0] >= 165)) & (p[:, :, 1] >= 100) & (p[:, :, 2] >= 75)
        m = cyan | red
        if np.any(m) and float(p[:, :, 2][m].max()) - bg_v >= 22.0:
            hits += 1
    return hits / samples >= ratio

def build_graph(nodes, bgr=None, rect=None):
    rect = rect or (0, 0, lm.BASE[0], lm.BASE[1])
    cols = cluster_columns(nodes, rect=rect)
    edges = {n["id"]: [] for n in nodes}
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV) if bgr is not None else None
    sx = (bgr.shape[1] / rect[2]) if bgr is not None else 1.0
    sy = (bgr.shape[0] / rect[3]) if bgr is not None else 1.0
    for ci in range(len(cols) - 1):
        for a in cols[ci]:
            for b in cols[ci + 1]:
                if hsv is None:
                    edges[a["id"]].append(b["id"])
                else:
                    # Train icon sits ~20px above hexagon center
                    ay_off = 20.0 if a["kind"] == "start" else 0.0
                    by_off = 20.0 if b["kind"] == "start" else 0.0
                    p1 = ((a["x"] - rect[0]) * sx, (a["y"] - rect[1]) * sy + ay_off)
                    p2 = ((b["x"] - rect[0]) * sx, (b["y"] - rect[1]) * sy + by_off)
                    if _is_edge_bgr(hsv, p1, p2):
                        edges[a["id"]].append(b["id"])
    return edges

def best_path(nodes, edges, blocked=()):
    by_id = {n["id"]: n for n in nodes}
    starts = [n["id"] for n in nodes if n["kind"] == "start"]
    bosses = {n["id"] for n in nodes if n["kind"] == "boss"}
    if not starts or not bosses:
        return None, False
    blocked_set = set(blocked)

    def is_blocked(nv):
        return nv["id"] in blocked_set or (nv["x"] // 30, nv["y"] // 30) in blocked_set

    memo = {}
    def dp(u):
        if u in memo:
            return memo[u]
        if u in bosses:
            memo[u] = ((0, 0, 0, 0), [u])
            return memo[u]
        best = None
        for v in edges.get(u, []):
            nv = by_id[v]
            if is_blocked(nv):
                continue
            sub = dp(v)
            if sub is None:
                continue
            sc, path = sub
            # Priority: most "?" -> fewest dangers -> fewest battles -> topmost next node
            cand = (
                sc[0] + (1 if nv["kind"] == "question" else 0),
                sc[1] - (1 if nv["kind"] == "danger" else 0),
                sc[2] - (1 if nv["kind"] in ("battle", "danger") else 0),
                -nv["y"],
            )
            if best is None or cand > best[0]:
                best = (cand, [u] + path)
        memo[u] = best
        return best

    res = dp(starts[0])
    if not res:
        return None, False
    path = res[1]
    used_danger = any(by_id[i]["kind"] == "danger" for i in path[1:])
    return path, used_danger
