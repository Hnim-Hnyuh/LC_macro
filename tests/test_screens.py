import os, re, sys, unittest
import cv2, numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import limbus_macro as lm
from mirror.cfg import DEF_MCFG, MirrorLogger, load_mcfg
from mirror.handlers import HANDLERS, RunCtx
from mirror.mapnav import best_path
from mirror.screens import SCREEN_MAP, classify

def _canvas_with(tpl_name, x, y):
    fr = np.zeros((lm.BASE[1], lm.BASE[0]), dtype=np.uint8)
    tpl = lm.load_tpl(tpl_name)
    if tpl is None:
        return None
    th, tw = tpl.shape[:2]
    fr[y:y + th, x:x + tw] = tpl
    return fr

class TestMirrorM1(unittest.TestCase):
    def test_classify_blank_unknown(self):
        fr = np.zeros((lm.BASE[1], lm.BASE[0]), dtype=np.uint8)
        st, step, name, pt, sc = classify(fr)
        self.assertEqual(st, "UNKNOWN")
        self.assertIsNone(pt)

    def test_classify_existing_templates(self):
        cases = [
            ("LOADING", "now_loading", 1250, 720),
            ("BATTLE", "battle_max", 1220, 30),
            ("BATTLE_PREP", "to_battle", 1220, 650),
            ("MAIN", "drive", 1100, 680),
        ]
        for expected_st, tpl, x, y in cases:
            fr = _canvas_with(tpl, x, y)
            if fr is None:
                continue
            st, step, name, pt, sc = classify(fr)
            self.assertEqual(st, expected_st, f"Failed for {tpl}: got {st}")
            self.assertGreaterEqual(sc, 0.90)
            self.assertIsNotNone(pt)

    def test_logger_format(self):
        buf = []
        lg = MirrorLogger(gui_log=buf.append, save_debug_png=False)
        line = lg.log(16, 1, "MAP", "click node", score=0.93, pt=(500, 400))
        self.assertRegex(line, r"^\[\d{2}:\d{2}:\d{2}\]\[S16\]\[F1\]\[MAP\] click node \| score=0\.93 pt=\(500,400\)$")
        self.assertEqual(len(buf), 1)

    def test_mapnav_dp_and_tiebreak(self):
        # Priority: most "?" -> fewest dangers -> fewest battles -> topmost next node
        # 0(start) -> 1(battle) -> 3(?) -> 5(boss): 1 ?, 0 danger, 1 battle
        # 0(start) -> 2(?) -> 4(?) -> 5(boss): 2 ?, 0 danger, 0 battles
        # 0(start) -> 6(danger) -> 7(?) -> 8(?) -> 9(?) -> 5(boss): 3 ?, 1 danger -> WINS on most "?"!
        nodes = [
            {"id": 0, "kind": "start", "x": 100, "y": 400},
            {"id": 1, "kind": "battle", "x": 300, "y": 200},
            {"id": 2, "kind": "question", "x": 300, "y": 400},
            {"id": 3, "kind": "question", "x": 500, "y": 200},
            {"id": 4, "kind": "question", "x": 500, "y": 400},
            {"id": 5, "kind": "boss", "x": 900, "y": 400},
            {"id": 6, "kind": "danger", "x": 300, "y": 600},
            {"id": 7, "kind": "question", "x": 500, "y": 600},
            {"id": 8, "kind": "question", "x": 650, "y": 600},
            {"id": 9, "kind": "question", "x": 780, "y": 600},
        ]
        edges = {0: [1, 2, 6], 1: [3], 2: [4], 3: [5], 4: [5], 6: [7], 7: [8], 8: [9], 9: [5], 5: []}
        path, used_danger = best_path(nodes, edges)
        self.assertEqual(path, [0, 6, 7, 8, 9, 5])
        self.assertTrue(used_danger)

        # Block node 6 by coordinate key (300//30, 600//30) -> must pick [0, 2, 4, 5] (2 ?, 0 danger)
        path2, used_danger2 = best_path(nodes, edges, blocked={(300 // 30, 600 // 30)})
        self.assertEqual(path2, [0, 2, 4, 5])
        self.assertFalse(used_danger2)

        # Tie on "?" count -> fewest dangers -> fewest battles wins
        n_tie = [
            {"id": 0, "kind": "start", "x": 100, "y": 300},
            {"id": 1, "kind": "battle", "x": 300, "y": 200},
            {"id": 2, "kind": "shop", "x": 300, "y": 400},
            {"id": 3, "kind": "question", "x": 500, "y": 200},
            {"id": 4, "kind": "question", "x": 500, "y": 400},
            {"id": 5, "kind": "boss", "x": 700, "y": 300},
        ]
        e_tie = {0: [1, 2], 1: [3], 2: [4], 3: [5], 4: [5], 5: []}
        p_tie, _ = best_path(n_tie, e_tie)
        self.assertEqual(p_tie, [0, 2, 4, 5])

        # Tie on (questions, dangers, battles) -> topmost next node (smallest y) wins!
        n_top = [
            {"id": 0, "kind": "start", "x": 100, "y": 300},
            {"id": 1, "kind": "question", "x": 300, "y": 500},
            {"id": 2, "kind": "question", "x": 300, "y": 150},
            {"id": 3, "kind": "boss", "x": 500, "y": 300},
        ]
        e_top = {0: [1, 2], 1: [3], 2: [3], 3: []}
        p_top, _ = best_path(n_top, e_top)
        self.assertEqual(p_top, [0, 2, 3], "Topmost node (y=150) must win tie-break over y=500")

    def test_mcfg_defaults(self):
        c = load_mcfg()
        self.assertEqual(len(c["graces"]), 10)
        self.assertTrue(all(isinstance(g, bool) for g in c["graces"]))
        self.assertEqual(c["floors"][1]["mode"], "keep")
        self.assertFalse(c["auto_charge_before_claim"])

    def test_m2_s1_to_s6_dry_run(self):
        import copy, threading
        c = copy.deepcopy(DEF_MCFG)
        c["dry_run"] = True
        c["team_id"] = 10
        c["graces"] = [True, False, True] + [False] * 7
        c["enhance_all"] = {"plus": True, "plus2": True}
        logs = []
        ctx = RunCtx(c, MirrorLogger(gui_log=logs.append, save_debug_png=False), threading.Event())
        rect = (0, 0, lm.BASE[0], lm.BASE[1])
        fr = np.zeros((lm.BASE[1], lm.BASE[0]), dtype=np.uint8)

        # S1 MAIN -> DRIVE, S2 DUNGEON_SELECT, S3 ENTER_DIALOG, S4 TEAM_SELECT
        self.assertTrue(HANDLERS["MAIN"](ctx, fr, rect, 1, "MAIN", "drive", (1100, 740), 0.95))
        self.assertTrue(HANDLERS["DRIVE"](ctx, fr, rect, 1, "DRIVE", "mirror/tile", (520, 260), 0.95))
        self.assertTrue(HANDLERS["DUNGEON_SELECT"](ctx, fr, rect, 2, "DUNGEON_SELECT", "mirror/dungeon08", (760, 120), 0.95))
        self.assertTrue(HANDLERS["ENTER_DIALOG"](ctx, fr, rect, 3, "ENTER_DIALOG", "mirror/enter_btn", (960, 620), 0.95))
        self.assertTrue(HANDLERS["TEAM_SELECT"](ctx, fr, rect, 4, "TEAM_SELECT", "mirror/confirm_team", (1350, 720), 0.95))
        self.assertTrue(any("[DRY] select_team(10)" in l for l in logs))

        # S5 GRACE with Enhance All + (enabled) and ++ (dimmed/disabled) + ticked G1, G3
        plus_tpl = np.full((22, 50), 200, dtype=np.uint8)
        plus_tpl[4:18, 20:30] = 40
        plus2_tpl = np.full((22, 50), 200, dtype=np.uint8)
        plus2_tpl[4:18, 12:22] = 40
        plus2_tpl[4:18, 28:38] = 40
        ent_tpl = np.full((50, 110), 180, dtype=np.uint8)
        ent_tpl[10:40, 20:90] = 60
        lm.tpl_cache["mirror/plus"] = plus_tpl
        lm.tpl_cache["mirror/plus2"] = plus2_tpl
        lm.tpl_cache["mirror/grace_enter"] = ent_tpl
        try:
            gfr = np.zeros((lm.BASE[1], lm.BASE[0]), dtype=np.uint8)
            # Place enabled + and dimmed ++ inside Enhance All ROI (1350..1532, 540..720)
            gfr[615:637, 1410:1460] = plus_tpl
            gfr[660:682, 1410:1460] = (plus2_tpl * 0.15).astype(np.uint8)
            gfr[720:770, 1360:1470] = ent_tpl
            logs.clear()
            self.assertTrue(HANDLERS["GRACE"](ctx, gfr, rect, 5, "GRACE", "mirror/grace_hdr", (200, 40), 0.95))
            self.assertTrue(any("click EnhanceAll+" in l for l in logs))
            self.assertTrue(any("EnhanceAll++ disabled/missing, skip" in l for l in logs))
            self.assertTrue(any("click Grace1" in l for l in logs))
            self.assertTrue(any("click Grace3" in l for l in logs))
            self.assertTrue(any("click mirror/grace_enter" in l for l in logs))
        finally:
            for k in ("mirror/plus", "mirror/plus2", "mirror/grace_enter"):
                lm.tpl_cache.pop(k, None)

        # S6 GRACE_CONFIRM using existing confirm.png
        cfr = _canvas_with("confirm", 820, 640)
        if cfr is not None:
            logs.clear()
            self.assertTrue(HANDLERS["GRACE_CONFIRM"](ctx, cfr, rect, 6, "GRACE_CONFIRM", "mirror/grace_confirm_hdr", (600, 60), 0.95))
            self.assertTrue(any("confirm" in l and "click " in l for l in logs))

    def test_m3_s7_to_s15_dry_run(self):
        import copy, threading
        src = r"C:\Users\minht.DESKTOP-7EBFRE0\.gemini\antigravity\brain\6ee73c2f-2878-461a-8c7e-edbb885a739c\scratch\docx_media"
        if not os.path.exists(src):
            return
        c = copy.deepcopy(DEF_MCFG)
        c["dry_run"] = True
        logs = []
        ctx = RunCtx(c, MirrorLogger(gui_log=logs.append, save_debug_png=False), threading.Event())
        rect = (0, 0, lm.BASE[0], lm.BASE[1])

        def load(fn):
            return cv2.resize(cv2.imread(os.path.join(src, fn), 0), lm.BASE)

        # S7 START_GIFT (d0_image9)
        fr9 = load("d0_image9.png")
        st, step, name, pt, sc = classify(fr9)
        self.assertEqual(st, "START_GIFT")
        self.assertTrue(HANDLERS[st](ctx, fr9, rect, step, st, name, pt, sc))
        self.assertTrue(any("click mirror/kw_pierce" in l for l in logs))
        self.assertTrue(any("click mirror/gift_select" in l for l in logs))

        # S9 GIFT_SEARCH (d1_image11)
        logs.clear()
        fr11 = load("d1_image11.png")
        st, step, name, pt, sc = classify(fr11)
        self.assertEqual(st, "GIFT_SEARCH")
        self.assertTrue(HANDLERS[st](ctx, fr11, rect, step, st, name, pt, sc))
        self.assertTrue(any("click mirror/gift_refuse" in l for l in logs))

        # S11 THEME_PACK Floor 1 HARD -> must toggle to normal (d1_image12)
        logs.clear()
        fr12 = load("d1_image12.png")
        st, step, name, pt, sc = classify(fr12)
        self.assertEqual(st, "THEME_PACK")
        self.assertTrue(HANDLERS[st](ctx, fr12, rect, step, st, name, pt, sc))
        self.assertTrue(any("click toggle_to_normal" in l for l in logs))

        # S12 THEME_PACK Floor 1 NORMAL with Flat-broke Gamblers -> drag pack (d1_image15)
        logs.clear()
        fr15 = load("d1_image15.png")
        st, step, name, pt, sc = classify(fr15)
        self.assertEqual(st, "THEME_PACK")
        self.assertTrue(HANDLERS[st](ctx, fr15, rect, step, st, name, pt, sc))
        self.assertTrue(any("drag pack pack_flatbroke down" in l for l in logs))

        # S14 GIFT_CHOICE (d1_image16)
        logs.clear()
        fr16 = load("d1_image16.png")
        st, step, name, pt, sc = classify(fr16)
        self.assertEqual(st, "GIFT_CHOICE")
        self.assertTrue(HANDLERS[st](ctx, fr16, rect, step, st, name, pt, sc))
        self.assertTrue(any("click leftmost_gift" in l for l in logs))
        self.assertTrue(any("click mirror/gift_select" in l for l in logs))

        # S45 THEME_PACK Floor 3 HARD with Hatred and Despair (d7_image49)
        logs.clear()
        fr49 = load("d7_image49.png")
        st, step, name, pt, sc = classify(fr49)
        self.assertEqual(st, "THEME_PACK")
        self.assertTrue(HANDLERS[st](ctx, fr49, rect, step, st, name, pt, sc))
        self.assertEqual(ctx.floor, 3)
        self.assertTrue(any("drag pack pack_hatred down" in l for l in logs))

        # S46 THEME_PACK Floor 4 -> press Esc for Forfeit (d7_image51)
        logs.clear()
        fr51 = load("d7_image51.png")
        st, step, name, pt, sc = classify(fr51)
        self.assertEqual(st, "THEME_PACK")
        self.assertTrue(HANDLERS[st](ctx, fr51, rect, step, st, name, pt, sc))
        self.assertEqual(ctx.floor, 4)
        self.assertTrue(any("press Esc for Forfeit" in l for l in logs))

    def test_m4_s16_to_s23_dry_run(self):
        import copy, threading
        src = r"C:\Users\minht.DESKTOP-7EBFRE0\.gemini\antigravity\brain\6ee73c2f-2878-461a-8c7e-edbb885a739c\scratch\docx_media"
        if not os.path.exists(src):
            return
        c = copy.deepcopy(DEF_MCFG)
        c["dry_run"] = True
        logs = []
        ctx = RunCtx(c, MirrorLogger(gui_log=logs.append, save_debug_png=False), threading.Event())
        rect = (0, 0, lm.BASE[0], lm.BASE[1])

        def load(fn, color=False):
            im = cv2.imread(os.path.join(src, fn), cv2.IMREAD_COLOR if color else cv2.IMREAD_GRAYSCALE)
            return cv2.resize(im, lm.BASE)

        # S16 MAP before zoom (d2_image18)
        st, *_ = classify(load("d2_image18.png"))
        self.assertEqual(st, "MAP")

        # S17-S18 MAP after zoom (d2_image19) -> zoom out x2 + DAG DP path + click first hop
        bgr19 = load("d2_image19.png", color=True)
        fr19 = cv2.cvtColor(bgr19, cv2.COLOR_BGR2GRAY)
        ctx.dry_bgr = bgr19
        st, step, name, pt, sc = classify(fr19)
        self.assertEqual(st, "MAP")
        self.assertTrue(HANDLERS[st](ctx, fr19, rect, step, st, name, pt, sc))
        self.assertTrue(ctx.map_zoomed)
        self.assertTrue(any("zoom out x4" in l for l in logs))
        self.assertTrue(any("plan len=7 q=2" in l for l in logs))
        self.assertTrue(any("click mirror/node_sword" in l for l in logs))

        # S19 NODE_PANEL (d2_image21) -> click Enter + reset map_zoomed
        logs.clear()
        fr21 = load("d2_image21.png")
        st, step, name, pt, sc = classify(fr21)
        self.assertEqual(st, "NODE_PANEL")
        self.assertTrue(HANDLERS[st](ctx, fr21, rect, step, st, name, pt, sc))
        self.assertFalse(ctx.map_zoomed)
        self.assertEqual(ctx.nodes, 1)
        self.assertTrue(any("click mirror/enter_node" in l for l in logs))

        # S20 BATTLE_PREP (d2_image22) -> click to_battle
        logs.clear()
        fr22 = load("d2_image22.png")
        st, step, name, pt, sc = classify(fr22)
        self.assertEqual(st, "BATTLE_PREP")
        self.assertTrue(HANDLERS[st](ctx, fr22, rect, step, st, name, pt, sc))
        self.assertTrue(any("click to_battle" in l for l in logs))

        # S22 BATTLE (synthetic battle_max) -> dry combat_loop
        logs.clear()
        fr_b = np.zeros((lm.BASE[1], lm.BASE[0]), dtype=np.uint8)
        tpl = lm.load_tpl("battle_max")
        if tpl is not None:
            th, tw = tpl.shape[:2]
            fr_b[40:40 + th, 1220:1220 + tw] = tpl
            st, step, name, pt, sc = classify(fr_b)
            self.assertEqual(st, "BATTLE")
            self.assertTrue(HANDLERS[st](ctx, fr_b, rect, step, st, name, pt, sc))
            self.assertTrue(any("[DRY] combat_loop()" in l for l in logs))

    def test_m5_s24_to_s40_dry_run(self):
        import copy, threading
        src = r"C:\Users\minht.DESKTOP-7EBFRE0\.gemini\antigravity\brain\6ee73c2f-2878-461a-8c7e-edbb885a739c\scratch\docx_media"
        if not os.path.exists(src):
            return
        c = copy.deepcopy(DEF_MCFG)
        c["dry_run"] = True
        logs = []
        ctx = RunCtx(c, MirrorLogger(gui_log=logs.append, save_debug_png=False), threading.Event())
        rect = (0, 0, lm.BASE[0], lm.BASE[1])
        ld = lambda fn: cv2.resize(cv2.imread(os.path.join(src, fn), 0), lm.BASE)

        # S24 EVENT_TEXT red SKIP (d5_image24)
        fr24 = ld("d5_image24.png")
        st, step, name, pt, sc = classify(fr24)
        self.assertEqual(st, "EVENT_TEXT")
        self.assertTrue(HANDLERS[st](ctx, fr24, rect, step, st, name, pt, sc))
        self.assertTrue(any("click mirror/skip_red" in l for l in logs))

        # S27 EVENT_CHOICE Proceed (d5_image27)
        logs.clear()
        fr27 = ld("d5_image27.png")
        st, step, name, pt, sc = classify(fr27)
        self.assertEqual(st, "EVENT_CHOICE")
        self.assertTrue(HANDLERS[st](ctx, fr27, rect, step, st, name, pt, sc))
        self.assertTrue(any("click mirror/proceed" in l for l in logs))

        # S28 disabled grey SKIP -> EVENT_WAIT tap_random to reveal 12 sinners (d5_image28)
        logs.clear()
        fr28 = ld("d5_image28.png")
        st, step, name, pt, sc = classify(fr28)
        self.assertEqual(st, "EVENT_WAIT")
        self.assertTrue(HANDLERS[st](ctx, fr28, rect, step, st, name, pt, sc))
        self.assertTrue(any("tap_random to reveal 12 sinners" in l for l in logs))

        # S28-S29 EVENT_CHECK Very High -> Commence (d5_image31)
        logs.clear()
        fr31 = ld("d5_image31.png")
        st, step, name, pt, sc = classify(fr31)
        self.assertEqual(st, "EVENT_CHECK")
        self.assertTrue(HANDLERS[st](ctx, fr31, rect, step, st, name, pt, sc))
        self.assertTrue(any("click mirror/very_high" in l for l in logs))
        self.assertTrue(any("click mirror/commence" in l for l in logs))

        # S30 EVENT_TEXT post-check SKIP (d6_image32) & S31 Continue (d6_image33)
        logs.clear()
        fr32 = ld("d6_image32.png")
        st, step, name, pt, sc = classify(fr32)
        self.assertEqual(st, "EVENT_TEXT")
        self.assertTrue(HANDLERS[st](ctx, fr32, rect, step, st, name, pt, sc))
        self.assertTrue(any("click mirror/skip_red" in l for l in logs))

        logs.clear()
        fr33 = ld("d6_image33.png")
        st, step, name, pt, sc = classify(fr33)
        self.assertEqual(st, "EVENT_TEXT")
        self.assertTrue(HANDLERS[st](ctx, fr33, rect, step, st, name, pt, sc))
        self.assertTrue(any("click mirror/continue" in l for l in logs))

        # S36 SHOP Leave (d6_image36)
        logs.clear()
        fr36 = ld("d6_image36.png")
        st, step, name, pt, sc = classify(fr36)
        self.assertEqual(st, "SHOP")
        self.assertTrue(HANDLERS[st](ctx, fr36, rect, step, st, name, pt, sc))
        self.assertTrue(any("click mirror/leave_btn" in l for l in logs))

    def test_m6_s41_to_s52_dry_run(self):
        import copy, threading
        src = r"C:\Users\minht.DESKTOP-7EBFRE0\.gemini\antigravity\brain\6ee73c2f-2878-461a-8c7e-edbb885a739c\scratch\docx_media"
        if not os.path.exists(src):
            return
        c = copy.deepcopy(DEF_MCFG)
        c["dry_run"] = True
        logs = []
        ctx = RunCtx(c, MirrorLogger(gui_log=logs.append, save_debug_png=False), threading.Event())
        rect = (0, 0, lm.BASE[0], lm.BASE[1])
        ld = lambda fn: cv2.resize(cv2.imread(os.path.join(src, fn), 0), lm.BASE)

        # S41 REWARD_CARD on live capture (III vs II -> must pick rank 3 leftmost)
        dbg_rc = os.path.join(lm.DIR, "debug", "20261127_235108_UNKNOWN.png")
        if os.path.exists(dbg_rc):
            fr_rc = cv2.imread(dbg_rc, 0)
            st, step, name, pt, sc = classify(fr_rc)
            self.assertEqual(st, "REWARD_CARD")
            self.assertTrue(HANDLERS[st](ctx, fr_rc, rect, step, st, name, pt, sc))
            self.assertTrue(any("click reward_card" in l for l in logs))

        # S42 REWARD_GIFTS (d7_image43: card 1=+5%, card 2=0, card 3=+2.5%, card 4=0 -> must pick #2 and #4)
        logs.clear()
        fr43 = ld("d7_image43.png")
        st, step, name, pt, sc = classify(fr43)
        self.assertEqual(st, "REWARD_GIFTS")
        self.assertTrue(HANDLERS[st](ctx, fr43, rect, step, st, name, pt, sc))
        self.assertTrue(any("click reward_gift_2" in l for l in logs))
        self.assertTrue(any("click reward_gift_4" in l for l in logs))
        self.assertTrue(any("click mirror/gift_select" in l for l in logs))

        # S48 DEFEAT (d8_image54)
        logs.clear()
        fr54 = ld("d8_image54.png")
        st, step, name, pt, sc = classify(fr54)
        self.assertEqual(st, "DEFEAT")
        self.assertTrue(HANDLERS[st](ctx, fr54, rect, step, st, name, pt, sc))
        self.assertTrue(any("confirm" in l and "click " in l for l in logs))

        # S49 SUMMARY -> Claim Rewards (d8_image55)
        logs.clear()
        fr55 = ld("d8_image55.png")
        st, step, name, pt, sc = classify(fr55)
        self.assertEqual(st, "SUMMARY")
        self.assertTrue(HANDLERS[st](ctx, fr55, rect, step, st, name, pt, sc))
        self.assertTrue(any("click mirror/claim_rewards" in l for l in logs))

    def test_should_refresh_theme_pack_when_refresh_available_and_pack_missing(self):
        import copy, threading
        src = r"C:\Users\minht.DESKTOP-7EBFRE0\.gemini\antigravity\brain\6ee73c2f-2878-461a-8c7e-edbb885a739c\scratch\docx_media"
        if not os.path.exists(src):
            return
        rect = (0, 0, lm.BASE[0], lm.BASE[1])
        ld = lambda fn: cv2.resize(cv2.imread(os.path.join(src, fn), 0), lm.BASE)

        # Case 1: Refresh 3/3 is bright/enabled on d1_image12 and pack_flatbroke is missing -> must click refresh_1
        c = copy.deepcopy(DEF_MCFG)
        c["dry_run"] = True
        c["floors"][0] = {"pack": "pack_flatbroke", "mode": "keep"}
        logs = []
        ctx = RunCtx(c, MirrorLogger(gui_log=logs.append, save_debug_png=False), threading.Event())
        fr12 = ld("d1_image12.png")
        st, step, name, pt, sc = classify(fr12)
        self.assertEqual(st, "THEME_PACK")
        self.assertTrue(HANDLERS[st](ctx, fr12, rect, step, st, name, pt, sc))
        self.assertTrue(any("click refresh_1" in l for l in logs), f"Expected refresh_1, got: {logs}")
        self.assertFalse(any("drag leftmost" in l for l in logs), f"Should not fallback to leftmost: {logs}")

        # Case 2: Refresh 0/3 is dimmed on d1_image15 and pack_hatred is missing -> must NOT refresh, drag leftmost
        c2 = copy.deepcopy(DEF_MCFG)
        c2["dry_run"] = True
        c2["floors"][0] = {"pack": "pack_hatred", "mode": "keep"}
        logs2 = []
        ctx2 = RunCtx(c2, MirrorLogger(gui_log=logs2.append, save_debug_png=False), threading.Event())
        fr15 = ld("d1_image15.png")
        st, step, name, pt, sc = classify(fr15)
        self.assertEqual(st, "THEME_PACK")
        self.assertTrue(HANDLERS[st](ctx2, fr15, rect, step, st, name, pt, sc))
        self.assertTrue(any("drag leftmost" in l for l in logs2), f"Expected drag leftmost on 0/3, got: {logs2}")
        self.assertFalse(any("click refresh_" in l for l in logs2), f"Should not refresh on 0/3: {logs2}")

    def test_should_advance_event_check_result_when_commence_absent(self):
        import copy, threading
        dbg_ev = os.path.join(lm.DIR, "debug", "20261128_013804_EVENT_CHECK_PICK.png")
        if not os.path.exists(dbg_ev):
            return
        c = copy.deepcopy(DEF_MCFG)
        c["dry_run"] = True
        logs = []
        ctx = RunCtx(c, MirrorLogger(gui_log=logs.append, save_debug_png=False), threading.Event())
        rect = (0, 0, lm.BASE[0], lm.BASE[1])
        fr_ev = cv2.imread(dbg_ev, 0)
        st, step, name, pt, sc = classify(fr_ev)
        self.assertNotEqual(st, "UNKNOWN")
        ok = HANDLERS[st](ctx, fr_ev, rect, step, st, name, pt, sc)
        self.assertTrue(ok, f"Expected handler to advance Check Passed screen, got False; logs={logs}")
        self.assertFalse(any("commence not found" in l for l in logs), f"Should not fail on commence: {logs}")

    def test_should_rank_roman_numerals_accurately_and_prefer_tier_4_over_tier_2(self):
        import copy, threading
        from mirror.handlers import _roman_rank

        def draw_roman(text):
            patch = np.zeros((44, 60), dtype=np.uint8)
            x = 8
            for ch in text:
                if ch == "I":
                    cv2.rectangle(patch, (x, 8), (x + 3, 34), 220, -1)
                    x += 9
                elif ch == "V":
                    pts = np.array([[x, 8], [x + 4, 8], [x + 9, 28], [x + 14, 8], [x + 18, 8], [x + 11, 34], [x + 7, 34]])
                    cv2.fillPoly(patch, [pts], 220)
                    x += 22
                elif ch == "X":
                    cv2.line(patch, (x + 2, 9), (x + 15, 33), 220, 3)
                    cv2.line(patch, (x + 15, 9), (x + 2, 33), 220, 3)
                    x += 20
            return patch

        for sym, expected in [("I", 1), ("II", 2), ("III", 3), ("IV", 4), ("V", 5), ("VI", 6), ("VII", 7), ("VIII", 8), ("IX", 9), ("X", 10)]:
            self.assertEqual(_roman_rank(draw_roman(sym)), expected, f"Wrong rank for {sym}")

        dbg_rc = os.path.join(lm.DIR, "debug", "20261127_235108_UNKNOWN.png")
        if os.path.exists(dbg_rc):
            c = copy.deepcopy(DEF_MCFG)
            c["dry_run"] = True
            logs = []
            ctx = RunCtx(c, MirrorLogger(gui_log=logs.append, save_debug_png=False), threading.Event())
            rect = (0, 0, lm.BASE[0], lm.BASE[1])
            fr_rc = cv2.imread(dbg_rc, 0)
            st, step, name, pt, sc = classify(fr_rc)
            self.assertEqual(st, "REWARD_CARD")
            self.assertTrue(HANDLERS[st](ctx, fr_rc, rect, step, st, name, pt, sc))
            self.assertTrue(any("rank=3 (of 2)" in l for l in logs), f"Expected rank=3 (of 2) on III vs II, got: {logs}")

            # Swap Card 1 badge to II and Card 2 badge to IV -> must pick Card 2 (rank=4, x > 800)
            fr_swapped = fr_rc.copy()
            # Clear inside both dark circles (centers ~(586,257) and ~(829,257))
            cv2.circle(fr_swapped, (586, 257), 20, 20, -1)
            cv2.circle(fr_swapped, (829, 257), 20, 20, -1)
            # Draw II in Card 1, IV in Card 2
            cv2.rectangle(fr_swapped, (579, 244), (583, 270), 210, -1)
            cv2.rectangle(fr_swapped, (589, 244), (593, 270), 210, -1)
            cv2.rectangle(fr_swapped, (815, 244), (819, 270), 210, -1)
            v_pts = np.array([[824, 244], [828, 244], [833, 264], [838, 244], [842, 244], [835, 270], [831, 270]])
            cv2.fillPoly(fr_swapped, [v_pts], 210)
            logs.clear()
            self.assertTrue(HANDLERS[st](ctx, fr_swapped, rect, step, st, name, pt, sc))
            self.assertTrue(any("rank=4 (of 2)" in l for l in logs), f"Expected rank=4 (of 2) on II vs IV, got: {logs}")
            card_log = next((l for l in logs if "click reward_card" in l), "")
            m = re.search(r"pt=\((\d+),", card_log)
            self.assertIsNotNone(m)
            self.assertGreater(int(m.group(1)), 800, f"Expected click on Card 2 (IV), got: {card_log}")

    def test_should_match_diff_lv60_at_0_88_and_reject_lv50(self):
        tpl = lm.load_tpl("diff_lv60")
        self.assertIsNotNone(tpl)
        th, tw = tpl.shape[:2]
        rect = (0, 0, lm.BASE[0], lm.BASE[1])

        # Blurred/slightly-scaled Lv60 (mimics 0.885 match on resized window) -> must match
        fr_ok = np.zeros((lm.BASE[1], lm.BASE[0]), dtype=np.uint8)
        blur_lv60 = cv2.GaussianBlur(tpl, (5, 5), 1.2)
        fr_ok[300:300 + th, 600:600 + tw] = blur_lv60
        pt = lm.find_diff_lv60(frame=fr_ok, rect=rect)
        self.assertIsNotNone(pt, "Expected blurred Lv60 (~0.88) to be accepted")

        # Fake Lv50 (same Lv and 0, flipped/altered '6' digit region) -> must be rejected
        fr_bad = np.zeros((lm.BASE[1], lm.BASE[0]), dtype=np.uint8)
        fake_lv50 = tpl.copy()
        d1, d2 = int(tw * 0.44), int(tw * 0.72)
        fake_lv50[:, d1:d2] = cv2.flip(fake_lv50[:, d1:d2], 1)  # mirror '6' so it is not '6'
        fr_bad[300:300 + th, 600:600 + tw] = fake_lv50
        pt_bad = lm.find_diff_lv60(frame=fr_bad, rect=rect)
        self.assertIsNone(pt_bad, "Expected non-6 digit (e.g. Lv50) to be rejected")

    def test_should_compute_team_slot_geometry_from_rect_height_with_overlap_drag(self):
        # At 1532x814 (20261202_000127_TEAM_SELECT.png), real slot height is ~39.8px (6 visible slots)
        y0, sh, y_min, y_max, step_slots = lm._team_list_geom(325, 814)
        self.assertAlmostEqual(sh, 39.8, delta=2.0)
        self.assertLessEqual(step_slots, 3.5, "Drag step must be <= 3.5 slots to guarantee overlap across 6 visible slots")
        self.assertGreater(y_max, y_min)

        # Verify lm_39 (BURN) is detected cleanly on the real TEAM_SELECT debug capture
        dbg_ts = os.path.join(lm.DIR, "debug", "20261202_000127_TEAM_SELECT.png")
        if os.path.exists(dbg_ts):
            fr = cv2.imread(dbg_ts, 0)
            roi = (0, 0, int(1532 * 0.22), 814)
            pt39 = lm.find("teams/lm_39", 0.78, frame=fr, rect=(0, 0, 1532, 814), raw=True, roi=roi)
            self.assertIsNotNone(pt39, f"Expected teams/lm_39 detected on TEAM_SELECT, best={lm.last_score.get('teams/lm_39')}")

    def test_should_detect_and_click_low_level_confirm_popup(self):
        import copy, threading
        popup_path = r"C:\Users\minht.DESKTOP-7EBFRE0\.gemini\antigravity\brain\98b3cc9c-a341-454b-aabc-d27b7bc2b1f6\.user_uploaded\media_1796145197160_bafd85d6.jpg"
        if not os.path.exists(popup_path):
            return
        im = cv2.imread(popup_path, 0)
        fr = cv2.resize(im[22:503, 10:836], lm.BASE)
        st, step, name, pt, sc = classify(fr, last_state="TEAM_SELECT")
        self.assertEqual(st, "CONFIRM_DIALOG", f"Expected CONFIRM_DIALOG over TEAM_SELECT, got {st}")
        self.assertIsNotNone(pt)
        self.assertTrue(820 <= pt[0] <= 1030 and 510 <= pt[1] <= 610, f"Confirm pt out of button box: {pt}")

        c = copy.deepcopy(DEF_MCFG)
        c["dry_run"] = True
        logs = []
        ctx = RunCtx(c, MirrorLogger(gui_log=logs.append, save_debug_png=False), threading.Event())
        self.assertTrue(HANDLERS[st](ctx, fr, (0, 0, lm.BASE[0], lm.BASE[1]), step, st, name, pt, sc))
        self.assertTrue(any("click " in l for l in logs))

    def test_should_read_ui_text_with_lightweight_ocr_module(self):
        from mirror import ocr
        src = r"C:\Users\minht.DESKTOP-7EBFRE0\.gemini\antigravity\brain\6ee73c2f-2878-461a-8c7e-edbb885a739c\scratch\docx_media"
        rect = (0, 0, lm.BASE[0], lm.BASE[1])
        self.assertTrue(ocr.is_available(), "Expected rapidocr_onnxruntime to be available")

        if os.path.exists(src):
            ld = lambda fn: cv2.resize(cv2.imread(os.path.join(src, fn), 0), lm.BASE)
            # Refresh counter OCR: 3/3 vs 0/3
            self.assertEqual(ocr.read_refresh_count(ld("d1_image12.png")), 3)
            self.assertEqual(ocr.read_refresh_count(ld("d1_image15.png")), 0)
            # Action button OCR: Commence & Proceed
            c_hit = ocr.find_text(ld("d5_image31.png"), "commence", roi=(1150, 620, 1532, 814), rect=rect)
            self.assertIsNotNone(c_hit, "Expected OCR to find 'Commence'")
            p_hit = ocr.find_text(ld("d5_image27.png"), "proceed", roi=(1150, 620, 1532, 814), rect=rect)
            self.assertIsNotNone(p_hit, "Expected OCR to find 'Proceed'")

    def test_should_not_false_match_nagel_und_hammer_as_flatbroke_and_find_pack_via_ocr(self):
        from mirror.handlers import _find_theme_pack
        nagel_path = r"C:\Users\minht.DESKTOP-7EBFRE0\.gemini\antigravity\brain\98b3cc9c-a341-454b-aabc-d27b7bc2b1f6\.user_uploaded\media_1796146026528_0ed7e3c9.png"
        src = r"C:\Users\minht.DESKTOP-7EBFRE0\.gemini\antigravity\brain\6ee73c2f-2878-461a-8c7e-edbb885a739c\scratch\docx_media"
        rect = (0, 0, lm.BASE[0], lm.BASE[1])
        if os.path.exists(nagel_path):
            # Place Nagel und Hammer pack inside PACK_ROW_ROI -> must NOT match pack_flatbroke
            fr = np.zeros((lm.BASE[1], lm.BASE[0]), dtype=np.uint8)
            pk = cv2.imread(nagel_path, 0)
            ph, pw = pk.shape[:2]
            fr[220:220 + ph, 400:400 + pw] = pk
            self.assertIsNone(_find_theme_pack("pack_flatbroke", fr, rect), "Nagel und Hammer must not match pack_flatbroke")
        if os.path.exists(src):
            fr15 = cv2.resize(cv2.imread(os.path.join(src, "d1_image15.png"), 0), lm.BASE)
            self.assertIsNotNone(_find_theme_pack("pack_flatbroke", fr15, rect), "Expected pack_flatbroke found on d1_image15")

    def test_should_enter_combat_loop_when_win_rate_visible_even_if_battle_max_hidden(self):
        dbg_b = os.path.join(lm.DIR, "debug", "20261128_002832_GRACE_CONFIRM.png")
        if not os.path.exists(dbg_b):
            return
        fr = cv2.imread(dbg_b, 0)
        rect = (0, 0, lm.BASE[0], lm.BASE[1])
        self.assertTrue(lm._battle_entered(fr, fr, rect), "Expected combat_loop entry to accept visible win_rate when battle_max is hidden")

    def test_should_detect_confirm_popup_over_shop_leave_button(self):
        shop_popup = r"C:\Users\minht.DESKTOP-7EBFRE0\.gemini\antigravity\brain\98b3cc9c-a341-454b-aabc-d27b7bc2b1f6\.user_uploaded\media_1796146735484_1ab23d82.jpg"
        if not os.path.exists(shop_popup):
            return
        im = cv2.imread(shop_popup, 0)
        fr = cv2.resize(im[22:503, 10:836], lm.BASE)
        st, step, name, pt, sc = classify(fr, last_state="SHOP")
        self.assertIn(st, ("SHOP_LEAVE_CONFIRM", "CONFIRM_DIALOG"), f"Expected leave confirm popup, got {st}")
        self.assertIsNotNone(pt)

    def test_should_classify_mid_battle_animation_as_battle_and_ignore_event_choice_exit(self):
        from mirror.handlers import BATTLE_EXIT_STATES
        self.assertNotIn("EVENT_CHOICE", BATTLE_EXIT_STATES)
        for s in ("REWARD_CARD", "REWARD_GIFTS", "GIFT_CHOICE", "DEFEAT", "MAP"):
            self.assertIn(s, BATTLE_EXIT_STATES)
        dbg_anim = os.path.join(lm.DIR, "debug", "20261202_005731_UNKNOWN.png")
        if os.path.exists(dbg_anim):
            fr = cv2.imread(dbg_anim, 0)
            st, *_ = classify(fr)
            self.assertEqual(st, "BATTLE", f"Expected mid-battle animation to classify as BATTLE, got {st}")
            self.assertTrue(lm._battle_entered(fr, fr, (0, 0, lm.BASE[0], lm.BASE[1])))

    def test_should_click_gear_menu_on_floor_4_and_handle_forfeit_summary_with_ocr(self):
        import copy, threading
        img2 = r"C:\Users\minht.DESKTOP-7EBFRE0\.gemini\antigravity\brain\98b3cc9c-a341-454b-aabc-d27b7bc2b1f6\.user_uploaded\media_1796148199291_46aa74c2.jpg"
        img4 = r"C:\Users\minht.DESKTOP-7EBFRE0\.gemini\antigravity\brain\98b3cc9c-a341-454b-aabc-d27b7bc2b1f6\.user_uploaded\media_1796148259522_328b2530.jpg"
        rect = (0, 0, lm.BASE[0], lm.BASE[1])
        c = copy.deepcopy(DEF_MCFG)
        c["dry_run"] = True

        # Floor 4 THEME_PACK must click gear_menu (not rely solely on Esc key)
        src = r"C:\Users\minht.DESKTOP-7EBFRE0\.gemini\antigravity\brain\6ee73c2f-2878-461a-8c7e-edbb885a739c\scratch\docx_media"
        if os.path.exists(src):
            logs = []
            ctx = RunCtx(c, MirrorLogger(gui_log=logs.append, save_debug_png=False), threading.Event())
            fr51 = cv2.resize(cv2.imread(os.path.join(src, "d7_image51.png"), 0), lm.BASE)
            self.assertTrue(HANDLERS["THEME_PACK"](ctx, fr51, rect, 11, "THEME_PACK", "mirror/theme_hdr_f4", (760, 140), 0.95))
            self.assertTrue(any("click gear_menu" in l for l in logs), f"Expected click gear_menu on Floor 4, got: {logs}")

        # Image 2 (Dungeon Progress modal) -> h_progress finds Forfeit (template or OCR)
        if os.path.exists(img2):
            logs2 = []
            ctx2 = RunCtx(c, MirrorLogger(gui_log=logs2.append, save_debug_png=False), threading.Event())
            fr2 = cv2.resize(cv2.imread(img2, 0), lm.BASE)
            self.assertTrue(HANDLERS["PROGRESS"](ctx2, fr2, rect, 47, "PROGRESS", "mirror/progress_hdr", (760, 200), 0.90))
            self.assertTrue(any("forfeit" in l.lower() for l in logs2), f"Expected forfeit click, got: {logs2}")

        # Image 4 (Exploration Complete) -> h_summary finds Claim Rewards
        if os.path.exists(img4):
            logs4 = []
            ctx4 = RunCtx(c, MirrorLogger(gui_log=logs4.append, save_debug_png=False), threading.Event())
            fr4 = cv2.resize(cv2.imread(img4, 0), lm.BASE)
            self.assertTrue(HANDLERS["SUMMARY"](ctx4, fr4, rect, 49, "SUMMARY", "mirror/claim_rewards", (1350, 740), 0.90))
            self.assertTrue(any("claim" in l.lower() for l in logs4), f"Expected claim click, got: {logs4}")

    def test_should_detect_all_hard_map_nodes_choose_yellow_path_and_never_click_unconnected_question(self):
        from mirror import mapnav
        dbg_map = os.path.join(lm.DIR, "debug", "20261202_223322_MAP.png")
        if os.path.exists(dbg_map):
            fr = cv2.imread(dbg_map, 0)
            nodes = mapnav.detect_nodes(fr)
            # Must detect Col 2 Top danger (818,313), Col 1 Mid danger (664,429), and Col 4 battles (1123,313) & (1123,545)
            def has_near(kind, x, y, tol=35):
                return any(n["kind"] == kind and abs(n["x"] - x) <= tol and abs(n["y"] - y) <= tol for n in nodes)
            self.assertTrue(has_near("danger", 818, 313), f"Missed Col2-Top danger (818,313): {nodes}")
            self.assertTrue(has_near("danger", 664, 429), f"Missed Col1-Mid danger (664,429): {nodes}")
            self.assertTrue(has_near("battle", 1123, 313), f"Missed Col4-Top battle (1123,313): {nodes}")
            self.assertTrue(has_near("battle", 1123, 545), f"Missed Col4-Bot battle (1123,545): {nodes}")

        # Exact topology from user's Floor 2 Image 2 (Yellow path vs Blue path):
        # Blue:  0(start) -> 1(question,top) -> 4(danger,top) -> 7(question,mid) -> 8(battle) -> 10(shop) -> 11(boss) [1 danger, 2 ?]
        # Yellow:0(start) -> 3(battle,bot)   -> 5(question,bot)-> 7(question,mid) -> 8(battle) -> 10(shop) -> 11(boss) [0 danger, 2 ?]
        f2_nodes = [
            {"id": 0, "kind": "start", "x": 510, "y": 425},
            {"id": 1, "kind": "question", "x": 663, "y": 313},
            {"id": 2, "kind": "danger", "x": 664, "y": 425},
            {"id": 3, "kind": "battle", "x": 664, "y": 545},
            {"id": 4, "kind": "danger", "x": 818, "y": 313},
            {"id": 5, "kind": "question", "x": 818, "y": 540},
            {"id": 6, "kind": "battle", "x": 970, "y": 313},
            {"id": 7, "kind": "question", "x": 970, "y": 425},
            {"id": 8, "kind": "battle", "x": 1123, "y": 313},
            {"id": 9, "kind": "battle", "x": 1123, "y": 545},
            {"id": 10, "kind": "shop", "x": 1276, "y": 424},
            {"id": 11, "kind": "boss", "x": 1431, "y": 430},
        ]
        f2_edges = {
            0: [1, 2, 3],
            1: [4],
            2: [4, 5],
            3: [5],
            4: [6, 7],
            5: [7],
            6: [8],
            7: [8, 9],
            8: [10],
            9: [10],
            10: [11],
            11: [],
        }
        path, used_d = mapnav.best_path(f2_nodes, f2_edges)
        self.assertFalse(used_d, "Must avoid danger via Yellow path")
        self.assertEqual(path[:4], [0, 3, 5, 7], f"Expected Yellow path [0,3,5,7,...], got {path}")

    def test_should_reject_hard_mode_phantom_edges_and_scale_column_clustering(self):
        from mirror import mapnav
        # Bug #2: cluster_columns must scale col_tol with rect width (2x BASE -> 100px apart still same col)
        scaled_nodes = [
            {"id": 0, "kind": "battle", "x": 1000, "y": 200},
            {"id": 1, "kind": "question", "x": 1100, "y": 500},
        ]
        cols = mapnav.cluster_columns(scaled_nodes, rect=(0, 0, lm.BASE[0] * 2, lm.BASE[1] * 2))
        self.assertEqual(len(cols), 1, f"Expected 1 column at 2x scale, got {len(cols)}")

        # Bug #1: _is_edge_bgr must accept real red edges and reject phantom/grey edges on Hard mode map
        hard_img = r"C:\Users\minht.DESKTOP-7EBFRE0\.gemini\antigravity\brain\98b3cc9c-a341-454b-aabc-d27b7bc2b1f6\.user_uploaded\media_1796225694126_66383534.jpg"
        if os.path.exists(hard_img):
            bgr = cv2.resize(cv2.imread(hard_img), lm.BASE)
            hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
            self.assertTrue(mapnav._is_edge_bgr(hsv, (478, 224), (677, 224)), "Missed real active red edge start->danger_a")
            self.assertTrue(mapnav._is_edge_bgr(hsv, (677, 224), (874, 404)), "Missed real active red edge danger_a->c3_mid")
            self.assertFalse(mapnav._is_edge_bgr(hsv, (478, 224), (677, 586)), "Phantom edge start->grey_q must be False")
            self.assertFalse(mapnav._is_edge_bgr(hsv, (874, 224), (1070, 586)), "Phantom edge c3_top->c4_bot must be False")
            self.assertFalse(mapnav._is_edge_bgr(hsv, (677, 586), (874, 404)), "Grey inactive edge must be False")

    def test_should_detect_node_danger_c_abnormality_icon_as_danger(self):
        from mirror import mapnav
        fr = _canvas_with("mirror/node_danger_c", 800, 300)
        self.assertIsNotNone(fr, "node_danger_c.png asset missing")
        nodes = mapnav.detect_nodes(fr)
        self.assertTrue(
            any(n["kind"] == "danger" and n["tpl"] == "mirror/node_danger_c" for n in nodes),
            f"Expected node_danger_c detected as danger, got: {nodes}",
        )

    def test_should_click_forfeit_instead_of_gear_menu_when_progress_modal_open_over_floor4(self):
        import copy, threading
        p = r"C:\Users\minht.DESKTOP-7EBFRE0\.gemini\antigravity\brain\98b3cc9c-a341-454b-aabc-d27b7bc2b1f6\.user_uploaded\media_1796234159562_a91dfe79.jpg"
        if not os.path.exists(p):
            return
        im = cv2.imread(p, 0)
        fr = cv2.resize(im[22:503, 10:836], lm.BASE)
        rect = (0, 0, lm.BASE[0], lm.BASE[1])
        c = copy.deepcopy(DEF_MCFG)
        c["dry_run"] = True
        logs = []
        ctx = RunCtx(c, MirrorLogger(gui_log=logs.append, save_debug_png=False), threading.Event())
        # Even if h_theme_pack is called directly while Dungeon Progress modal is open, it must click Forfeit (NOT gear_menu)
        self.assertTrue(HANDLERS["THEME_PACK"](ctx, fr, rect, 11, "THEME_PACK", "mirror/theme_hdr_f4", (760, 140), 0.90))
        self.assertTrue(any("forfeit" in l.lower() and "click " in l.lower() for l in logs), f"Expected forfeit click, got: {logs}")
        self.assertFalse(any("click gear_menu" in l for l in logs), f"Must not click gear_menu when Forfeit is visible: {logs}")

    def test_should_classify_exploration_reward_modal_as_claim_modal_over_summary(self):
        p = r"C:\Users\minht.DESKTOP-7EBFRE0\.gemini\antigravity\brain\98b3cc9c-a341-454b-aabc-d27b7bc2b1f6\.user_uploaded\media_1796234515889_d7d225ba.jpg"
        if not os.path.exists(p):
            return
        im = cv2.imread(p, 0)
        fr = cv2.resize(im[22:503, 10:836], lm.BASE)
        st, step, name, pt, sc = classify(fr, last_state="SUMMARY")
        self.assertEqual(st, "CLAIM_MODAL", f"Expected CLAIM_MODAL over SUMMARY, got {st}")
        self.assertIsNotNone(pt)
        self.assertTrue(900 <= pt[0] <= 1180 and 560 <= pt[1] <= 660, f"Claim -5 pt out of button box: {pt}")

    def test_should_classify_claim_the_rewards_confirm_popup_as_claim_confirm(self):
        p = r"C:\Users\minht.DESKTOP-7EBFRE0\.gemini\antigravity\brain\98b3cc9c-a341-454b-aabc-d27b7bc2b1f6\.user_uploaded\media_1796234760262_1168fc4f.jpg"
        if not os.path.exists(p):
            return
        im = cv2.imread(p, 0)
        fr = cv2.resize(im[22:503, 10:836], lm.BASE)
        st, step, name, pt, sc = classify(fr, last_state="CLAIM_MODAL")
        self.assertEqual(st, "CLAIM_CONFIRM", f"Expected CLAIM_CONFIRM on 'Claim the rewards?' popup, got {st}")
        self.assertIsNotNone(pt)

    def test_cr7_core_modules_structure_and_facade(self):
        import core.state, core.input, core.capture, core.tasks, core.combat, core.gui
        for attr in ("find", "click", "scroll", "press_key", "combat_loop", "select_team", "TPL", "human_delay"):
            self.assertTrue(hasattr(lm, attr), f"limbus_macro facade missing {attr}")

    def test_cr10_win32_sendinput_backend_without_pyautogui_dependency(self):
        import core.input as cin
        self.assertTrue(hasattr(cin, "INPUT") and hasattr(cin, "MOUSEINPUT") and hasattr(cin, "KEYBDINPUT"))
        self.assertTrue(callable(cin.scroll) and callable(cin.press_key) and callable(cin.get_cursor_pos))
        # core.input must NOT depend on pyautogui
        self.assertNotIn("pyautogui", cin.__dict__)

    def test_cr9_heavy_tailed_timing_and_hold_distribution(self):
        import random
        import core.input as cin
        random.seed(42)
        samples = [cin.human_delay(0.30) for _ in range(200)]
        long_pauses = [s for s in samples if s >= 0.75]
        self.assertGreaterEqual(len(long_pauses), 8, f"Expected heavy-tailed hesitations >=0.75s, got {len(long_pauses)}/200")
        self.assertLess(float(np.median(samples)), 0.55)
        holds = [cin.mouse_hold_dur() for _ in range(50)]
        self.assertTrue(all(0.04 <= h <= 0.13 for h in holds))

    def test_cr11_gaussian_jitter_and_safe_miss_click_exclusion(self):
        import random
        import core.input as cin
        for bad in ("mirror/forfeit", "confirm", "mirror/confirm_grace", "mirror/gift_refuse", "cancel"):
            self.assertFalse(cin.can_miss_click(bad), f"Destructive/confirm button {bad} must never miss-click")
        self.assertTrue(cin.can_miss_click("mirror/node_sword"))
        random.seed(7)
        rect = (0, 0, lm.BASE[0], lm.BASE[1])
        pts = [cin.jitter_pt("confirm", 800, 500, rect) for _ in range(60)]
        # Must spread around center without collapsing to a single point
        self.assertGreater(len(set(pts)), 20)

    def test_cr4_unified_tpl_table_defaults(self):
        import core.capture as ccap
        self.assertIsInstance(ccap.TPL, dict)
        for k in ("drive", "to_battle", "thread_skip_battle", "victory", "battle_max"):
            self.assertIn(k, ccap.TPL, f"Expected {k} in unified TPL table")
            self.assertEqual(len(ccap.TPL[k]), 4)

    def test_cr12_theme_pack_priority_list_and_shop_auto_buy(self):
        import copy, threading
        from mirror.handlers import shop_logic
        src = r"C:\Users\minht.DESKTOP-7EBFRE0\.gemini\antigravity\brain\6ee73c2f-2878-461a-8c7e-edbb885a739c\scratch\docx_media"
        if not os.path.exists(src):
            return
        rect = (0, 0, lm.BASE[0], lm.BASE[1])
        ld = lambda fn: cv2.resize(cv2.imread(os.path.join(src, fn), 0), lm.BASE)

        # Priority list: pack_hatred (missing) -> pack_flatbroke (present) on d1_image15 (0/3 refreshes)
        # Must pick 2nd priority pack_flatbroke instead of dragging leftmost!
        c = copy.deepcopy(DEF_MCFG)
        c["dry_run"] = True
        c["floors"][0] = {"pack": "pack_hatred, pack_flatbroke", "mode": "keep"}
        logs = []
        ctx = RunCtx(c, MirrorLogger(gui_log=logs.append, save_debug_png=False), threading.Event())
        fr15 = ld("d1_image15.png")
        self.assertTrue(HANDLERS["THEME_PACK"](ctx, fr15, rect, 11, "THEME_PACK", "mirror/theme_hdr_f1", (760, 140), 0.95))
        self.assertTrue(any("drag pack pack_flatbroke down" in l for l in logs), f"Expected 2nd priority pack_flatbroke, got: {logs}")
        self.assertFalse(any("drag leftmost" in l for l in logs), f"Should not fallback to leftmost: {logs}")

        # Shop logic: default shop_auto_buy=False skips buying; shop_auto_buy=True runs cleanly on d6_image36
        fr36 = ld("d6_image36.png")
        c_off = copy.deepcopy(DEF_MCFG)
        c_off["dry_run"] = True
        c_off["shop_auto_buy"] = False
        ctx_off = RunCtx(c_off, MirrorLogger(gui_log=lambda _: None, save_debug_png=False), threading.Event())
        self.assertFalse(shop_logic(ctx_off, fr36, rect))

        c_on = copy.deepcopy(DEF_MCFG)
        c_on["dry_run"] = True
        c_on["shop_auto_buy"] = True
        slogs = []
        ctx_on = RunCtx(c_on, MirrorLogger(gui_log=slogs.append, save_debug_png=False), threading.Event())
        shop_logic(ctx_on, fr36, rect)
        self.assertTrue(any("shop" in l.lower() for l in slogs), f"Expected shop_logic log when enabled, got: {slogs}")

    def test_should_detect_3_card_reward_gifts_and_pick_1_card_for_select_0_1(self):
        import copy, threading
        p = r"C:\Users\minht.DESKTOP-7EBFRE0\.gemini\antigravity\brain\98b3cc9c-a341-454b-aabc-d27b7bc2b1f6\.user_uploaded\media_1796237211297_50bd9117.jpg"
        if not os.path.exists(p):
            return
        im = cv2.imread(p, 0)
        fr = cv2.resize(im[22:503, 10:836], lm.BASE)
        rect = (0, 0, lm.BASE[0], lm.BASE[1])
        c = copy.deepcopy(DEF_MCFG)
        c["dry_run"] = True
        logs = []
        ctx = RunCtx(c, MirrorLogger(gui_log=logs.append, save_debug_png=False), threading.Event())
        self.assertTrue(HANDLERS["REWARD_GIFTS"](ctx, fr, rect, 42, "REWARD_GIFTS", "mirror/mounting_trials", (500, 520), 0.90))
        # Must pick ONLY 1 card (Select 0/1) and click inside Card 1 (x in 300..560), NOT empty left margin (270)!
        card_clicks = [l for l in logs if "click reward_gift_" in l]
        self.assertEqual(len(card_clicks), 1, f"Expected 1 card click for Select 0/1, got: {logs}")
        m = re.search(r"pt=\((\d+),", card_clicks[0])
        self.assertIsNotNone(m)
        self.assertGreaterEqual(int(m.group(1)), 320, f"Card 1 click landed in empty left margin: {card_clicks[0]}")

    def test_winrate_to_enter_delay_range(self):
        import core.combat as cbat
        lo, hi = cbat.WINRATE_TO_ENTER_DELAY
        self.assertEqual((lo, hi), (0.5, 0.8))

    def test_should_pan_map_right_when_boss_missing_on_first_view(self):
        import copy, threading
        # Synthetic branching MAP with start + 2 branching rows (y=260, y=460), NO boss visible yet -> must pan right
        fr = np.zeros((lm.BASE[1], lm.BASE[0]), dtype=np.uint8)
        for tpl_name, x, y in (("mirror/node_start", 300, 360), ("mirror/node_question", 480, 260), ("mirror/node_sword", 480, 460)):
            tpl = lm.load_tpl(tpl_name)
            self.assertIsNotNone(tpl)
            th, tw = tpl.shape[:2]
            fr[y:y + th, x:x + tw] = tpl
        c = copy.deepcopy(DEF_MCFG)
        c["dry_run"] = True
        logs = []
        ctx = RunCtx(c, MirrorLogger(gui_log=logs.append, save_debug_png=False), threading.Event())
        rect = (0, 0, lm.BASE[0], lm.BASE[1])
        HANDLERS["MAP"](ctx, fr, rect, 16, "MAP", "mirror/node_start", (320, 380), 0.90)
        self.assertTrue(getattr(ctx, "map_panned", False), f"Expected ctx.map_panned=True when Boss missing, logs={logs}")
        self.assertTrue(any("pan map right to reveal boss" in l for l in logs), f"Expected pan log, got: {logs}")

    def test_charge_confirm_single_click_and_daily_count_ocr_guard(self):
        from unittest.mock import patch
        import core.input as cin
        import core.tasks as ctasks

        # 1) wait_click("confirm", clicks=1) must NEVER spam 1..5 clicks even if randint returns 5
        clicked = []
        with patch.object(cin, "get_rect", return_value=(0, 0, 1532, 814)), \
             patch.object(cin, "wait_find", return_value=(500, 500)), \
             patch.object(cin, "jitter_pt", side_effect=lambda n, x, y, r: (x, y)), \
             patch.object(cin.random, "randint", return_value=5), \
             patch.object(cin, "click", side_effect=lambda *a, **kw: clicked.append((a, kw))):
            cin.wait_click("confirm", clicks=1)
        self.assertEqual(len(clicked), 1)
        self.assertEqual(clicked[0][1].get("times", clicked[0][0][2] if len(clicked[0][0]) > 2 else 1), 1)

        # 2) charge(2) must click confirm strictly once per iteration (total 2 Lunacy confirms, times=1 each)
        st_box = {"date": "2026-12-08", "charges": 0}
        dc_seq = iter([0, 1, 1, 2])
        confirm_calls = []
        logs = []

        def fake_wait_click(name, timeout=8, log=None, clicks=None):
            if name == "confirm":
                confirm_calls.append(clicks)

        with patch.object(ctasks, "load_state", side_effect=lambda: dict(st_box)), \
             patch.object(ctasks, "save_json", side_effect=lambda p, d, **kw: st_box.update(d)), \
             patch.object(ctasks, "get_rect", return_value=(0, 0, 1532, 814)), \
             patch.object(ctasks, "grab", return_value=np.zeros((814, 1532), dtype=np.uint8)), \
             patch.object(ctasks, "find", side_effect=lambda name, *a, **kw: (500, 500) if name == "recharge_text" else None), \
             patch.object(ctasks, "wait_find", side_effect=lambda name, *a, **kw: (500, 500) if name == "recharge_text" else None), \
             patch.object(ctasks, "_read_daily_count", side_effect=lambda fr: next(dc_seq)), \
             patch.object(ctasks, "wait_click", side_effect=fake_wait_click), \
             patch.object(ctasks, "sleep", return_value=None), \
             patch.object(ctasks, "press_key", return_value=None):
            ctasks.charge(2, logs.append)
        self.assertEqual(confirm_calls, [1, 1], f"Expected two single-click confirms, got {confirm_calls}, logs={logs}")
        self.assertEqual(st_box["charges"], 2)

        # 3) charge(2) must stop immediately when OCR reads Daily Count 3/10 (> 2/10!) without clicking confirm
        st_box2 = {"date": "2026-12-08", "charges": 1}
        confirm_calls2 = []
        logs2 = []
        with patch.object(ctasks, "load_state", side_effect=lambda: dict(st_box2)), \
             patch.object(ctasks, "save_json", side_effect=lambda p, d, **kw: st_box2.update(d)), \
             patch.object(ctasks, "get_rect", return_value=(0, 0, 1532, 814)), \
             patch.object(ctasks, "grab", return_value=np.zeros((814, 1532), dtype=np.uint8)), \
             patch.object(ctasks, "find", side_effect=lambda name, *a, **kw: (500, 500) if name == "recharge_text" else None), \
             patch.object(ctasks, "wait_find", side_effect=lambda name, *a, **kw: (500, 500) if name == "recharge_text" else None), \
             patch.object(ctasks, "_read_daily_count", return_value=3), \
             patch.object(ctasks, "wait_click", side_effect=lambda name, *a, **kw: confirm_calls2.append((name, kw)) if name == "confirm" else None), \
             patch.object(ctasks, "sleep", return_value=None), \
             patch.object(ctasks, "press_key", return_value=None):
            ctasks.charge(2, logs2.append)
        self.assertEqual(confirm_calls2, [], f"Must NOT click confirm at Daily Count 3/10, got {confirm_calls2}")
        self.assertEqual(st_box2["charges"], 3)

    def test_screen_profile_aspect_calibration_and_reward_gifts_evidence2(self):
        import copy, threading
        prof = lm.scan_screen_profile((12, 36, 1546, 902))
        self.assertAlmostEqual(prof["fx"], 1.0, places=3)
        self.assertAlmostEqual(prof["fy"], (1546 / 902.0) / (lm.BASE[0] / float(lm.BASE[1])), places=3)
        # Restore BASE profile check
        p_base = lm.scan_screen_profile((0, 0, lm.BASE[0], lm.BASE[1]))
        self.assertEqual((p_base["fx"], p_base["fy"]), (1.0, 1.0))

        # Test actual evidence2 3-card REWARD_GIFTS frame with real 1546x902 aspect ratio!
        ev2_p = r"C:\Users\minht.DESKTOP-7EBFRE0\.gemini\antigravity\brain\98b3cc9c-a341-454b-aabc-d27b7bc2b1f6\scratch\ev2_key\t_438s.jpg"
        if not os.path.exists(ev2_p):
            return
        im = cv2.imread(ev2_p, 0)
        fr = cv2.resize(im[24:626, 4:1038], lm.BASE)
        rect = (12, 36, 1546, 902)
        c = copy.deepcopy(DEF_MCFG)
        c["dry_run"] = True
        logs = []
        ctx = RunCtx(c, MirrorLogger(gui_log=logs.append, save_debug_png=False), threading.Event())
        self.assertTrue(HANDLERS["REWARD_GIFTS"](ctx, fr, rect, 42, "REWARD_GIFTS", "mirror/mounting_trials", (1160, 560), 0.90))
        card_clicks = [l for l in logs if "click reward_gift_" in l]
        self.assertEqual(len(card_clicks), 1, f"Expected 1 card click for Select 0/1, got: {logs}")
        m = re.search(r"pt=\((\d+),", card_clicks[0])
        self.assertIsNotNone(m)
        cx = int(m.group(1))
        self.assertGreaterEqual(cx, 420, f"Clicked empty left margin instead of a card! {card_clicks[0]}")
        # Card 1 is Owned (Lithograph), Card 3 has Max HP +2.5% -> must pick unowned Card 2 (Curriculum Vitae, x ~ 700..900)
        self.assertTrue(680 <= cx <= 920, f"Expected unowned 0%-MaxHP Card 2, got {card_clicks[0]} | logs={logs}")

    def test_reward_card_cancel_popup_and_safe_loading_tap(self):
        import copy, threading
        from unittest.mock import patch
        import core.input as cin
        # 1) tap_random with safe upper zone must keep every click inside upper zone
        moves = []
        with patch.object(cin, "human_move", side_effect=lambda x, y, **kw: moves.append((x, y))), \
             patch.object(cin, "mouse_click", return_value=None), \
             patch.object(cin, "sleep", return_value=None):
            cin.tap_random((0, 0, 1500, 900), (3, 3), (0.05, 0.05), lambda _: None, "Load", zone=(0.18, 0.52, 0.08, 0.22))
        self.assertEqual(len(moves), 3)
        self.assertTrue(all(270 <= x <= 780 and 72 <= y <= 198 for x, y in moves), f"Out of safe zone: {moves}")

        # 2) h_reward_card on 'You have not selected a reward yet' popup must click Cancel, NEVER Confirm
        p426 = r"C:\Users\minht.DESKTOP-7EBFRE0\.gemini\antigravity\brain\98b3cc9c-a341-454b-aabc-d27b7bc2b1f6\scratch\ev2_detail\d_426s.jpg"
        if not os.path.exists(p426):
            return
        im = cv2.imread(p426, 0)
        fr = cv2.resize(im[24:626, 4:1038], lm.BASE)
        rect = (12, 36, 1546, 902)
        c = copy.deepcopy(DEF_MCFG)
        c["dry_run"] = True
        logs = []
        ctx = RunCtx(c, MirrorLogger(gui_log=logs.append, save_debug_png=False), threading.Event())
        self.assertTrue(HANDLERS["REWARD_CARD"](ctx, fr, rect, 41, "REWARD_CARD", "mirror/reward_hdr", (400, 140), 0.90))
        self.assertTrue(any("cancel" in l.lower() for l in logs), f"Expected popup Cancel click, got: {logs}")
        self.assertFalse(any("confirm" in l.lower() for l in logs), f"Must NOT click Confirm on abandon-reward popup: {logs}")

    def test_map_does_not_pan_when_zero_nodes_and_refines_reward_card_over_map_hdr(self):
        import copy, threading
        # 1) Blank transition frame (0 nodes) must NEVER drag pan map right
        fr_blk = np.zeros((lm.BASE[1], lm.BASE[0]), dtype=np.uint8)
        c = copy.deepcopy(DEF_MCFG)
        c["dry_run"] = True
        logs = []
        ctx = RunCtx(c, MirrorLogger(gui_log=logs.append, save_debug_png=False), threading.Event())
        HANDLERS["MAP"](ctx, fr_blk, (0, 0, lm.BASE[0], lm.BASE[1]), 16, "MAP", "mirror/map_hdr", (150, 110), 0.90)
        self.assertFalse(ctx.map_panned, f"Must not pan map when 0 nodes detected: {logs}")
        self.assertFalse(any("pan map right" in l for l in logs), f"Unexpected pan log: {logs}")

        # 2) Foreground REWARD_CARD over background 'Exploring Floor 1' must classify as REWARD_CARD, NOT MAP
        p431 = r"C:\Users\minht.DESKTOP-7EBFRE0\.gemini\antigravity\brain\98b3cc9c-a341-454b-aabc-d27b7bc2b1f6\scratch\ev2_key\t_431s.jpg"
        if not os.path.exists(p431):
            return
        im = cv2.imread(p431, 0)
        fr = cv2.resize(im[24:626, 4:1038], lm.BASE)
        st, *_ = classify(fr, last_state="REWARD_CARD", rect=(12, 36, 1546, 902))
        self.assertEqual(st, "REWARD_CARD", f"Expected REWARD_CARD over background Exploring Floor 1, got {st}")

    def test_min_action_delay_0_5s(self):
        import core.input as cin
        import mirror.handlers as mh
        self.assertGreaterEqual(cin.MIN_BTN_DELAY, 0.5)
        self.assertGreaterEqual(mh.ACTION_DELAY, 0.5)
        self.assertGreaterEqual(DEF_MCFG["tick_sec"], 0.5)
        for _ in range(20):
            self.assertGreaterEqual(mh._m2_delay(), 0.5)

    def test_jitter_pt_covers_packs_refuse_skip_confirm_refresh_select_claim(self):
        import copy, random, threading
        from unittest.mock import patch
        rect = (0, 0, lm.BASE[0], lm.BASE[1])
        targets = [
            "mirror/pack_flatbroke", "pack_leftmost",
            "mirror/tile", "mirror/dungeon08", "mirror/enter_btn", "team_slot",
            "mirror/kw_pierce", "mirror/kw_burn", "gift_slot_1", "gift_slot_3", "leftmost_gift", "reward_gift_1",
            "mirror/gift_refuse",
            "mirror/skip_red", "skip_battle", "thread_skip_battle",
            "confirm", "victory_confirm", "ocr:confirm", "mirror/confirm_team",
            "refresh_1", "mirror/refresh_03",
            "mirror/gift_select",
            "mirror/claim_rewards", "ocr:claim_rewards", "mirror/claim_5",
        ]
        random.seed(123)
        for lbl in targets:
            self.assertTrue(lm.should_jitter(lbl), f"Expected should_jitter({lbl})=True")
            pts = [lm.jitter_pt(lbl, 700, 400, rect) for _ in range(30)]
            self.assertGreaterEqual(len(set(pts)), 10, f"Expected real jitter spread for {lbl}, got {set(pts)}")
        # Verify team_slot vertical jitter stays strictly within +/-12px so adjacent team rows are never hit
        tpts = [lm.jitter_pt("team_slot", 180, 300, rect) for _ in range(80)]
        self.assertTrue(all(abs(py - 300) <= 12 for _, py in tpts), f"team_slot vertical jitter exceeded safe row bounds: {tpts[:10]}")

        # Verify select_team routes its row click through jitter_pt("team_slot", ...)
        import core.combat as cbat
        team_jcalls = []
        team_clicks = []
        with patch.object(cbat, "get_rect", return_value=rect), \
             patch.object(cbat, "wait_find", return_value=(160, 120)), \
             patch.object(cbat, "grab_raw", return_value=np.zeros((lm.BASE[1], lm.BASE[0]), dtype=np.uint8)), \
             patch.object(cbat, "find", return_value=(160, 260)), \
             patch.object(cbat, "jitter_pt", side_effect=lambda *a, **kw: (team_jcalls.append(a[0]), lm.jitter_pt(*a, **kw))[1]), \
             patch.object(cbat, "click", side_effect=lambda x, y, **kw: team_clicks.append((x, y, kw.get("label")))):
            self.assertTrue(cbat.select_team(10, lambda _: None))
        self.assertIn("team_slot", team_jcalls, f"select_team must call jitter_pt('team_slot'): {team_jcalls}")
        self.assertEqual(team_clicks[0][2], "team_slot")

        # Pack drag in h_theme_pack must route pick_pt through jitter_pt
        c = copy.deepcopy(DEF_MCFG)
        c["dry_run"] = True
        logs = []
        ctx = RunCtx(c, MirrorLogger(gui_log=logs.append, save_debug_png=False), threading.Event())
        fr = np.zeros((lm.BASE[1], lm.BASE[0]), dtype=np.uint8)
        jcalls = []
        orig_jp = lm.jitter_pt
        with patch.object(lm, "jitter_pt", side_effect=lambda *a, **kw: (jcalls.append(a[0]), orig_jp(*a, **kw))[1]), \
             patch("mirror.handlers._find_theme_pack", return_value=((760, 420), 0.95)):
            HANDLERS["THEME_PACK"](ctx, fr, rect, 12, "THEME_PACK", "mirror/theme_hdr_f1", (760, 140), 0.95)
        self.assertTrue(any("pack" in str(lbl) for lbl in jcalls), f"Expected pack drag to call jitter_pt, got {jcalls}")

    def test_combat_loop_turn_stall_and_1200s_hard_cap(self):
        import inspect
        import core.combat as cbat
        sig = inspect.signature(cbat.combat_loop)
        self.assertEqual(sig.parameters["timeout"].default, 1200)
        self.assertIn("turn_timeout", sig.parameters)
        self.assertEqual(sig.parameters["turn_timeout"].default, 240)

    def test_roman_rank_keeps_1_to_10_and_clamps_noisy_14(self):
        from mirror.handlers import _roman_rank
        # Draw noisy XIV (ring-arc blob read as X before IV) -> must NEVER return 14; must strip/clamp to 1..10 (IV=4)
        patch = np.zeros((44, 90), dtype=np.uint8)
        # X at x=6
        cv2.line(patch, (8, 9), (21, 33), 220, 3)
        cv2.line(patch, (21, 9), (8, 33), 220, 3)
        # I at x=28
        cv2.rectangle(patch, (28, 8), (31, 34), 220, -1)
        # V at x=38
        pts = np.array([[38, 8], [42, 8], [47, 28], [52, 8], [56, 8], [49, 34], [45, 34]])
        cv2.fillPoly(patch, [pts], 220)
        r = _roman_rank(patch)
        self.assertTrue(1 <= r <= 10, f"Expected rank in 1..10, got {r}")
        self.assertEqual(r, 4, f"Expected noisy XIV to resolve to IV (4), got {r}")

    def test_f3_boss_shield_detected_and_linear_fog_map_skips_pan(self):
        import copy, threading
        from mirror.mapnav import detect_nodes
        p_boss = r"C:\Users\minht.DESKTOP-7EBFRE0\.gemini\antigravity\brain\98b3cc9c-a341-454b-aabc-d27b7bc2b1f6\scratch\ev3_key\t_1024s.jpg"
        p_fog = r"C:\Users\minht.DESKTOP-7EBFRE0\.gemini\antigravity\brain\98b3cc9c-a341-454b-aabc-d27b7bc2b1f6\scratch\ev3_key\t_0940s.jpg"
        rect = (12, 36, 1554, 906)
        if os.path.exists(p_boss):
            bgr = cv2.resize(cv2.imread(p_boss)[24:628, 4:1040], lm.BASE)
            g = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
            nodes = detect_nodes(g, rect=rect, bgr=bgr)
            self.assertTrue(any(n["kind"] == "boss" for n in nodes), f"Expected F3 red shield boss detected, got {nodes}")
        if os.path.exists(p_fog):
            bgr = cv2.resize(cv2.imread(p_fog)[24:628, 4:1040], lm.BASE)
            g = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
            c = copy.deepcopy(DEF_MCFG)
            c["dry_run"] = True
            logs = []
            ctx = RunCtx(c, MirrorLogger(gui_log=logs.append, save_debug_png=False), threading.Event())
            ctx.dry_bgr = bgr
            HANDLERS["MAP"](ctx, g, rect, 16, "MAP", "mirror/map_hdr", (150, 110), 0.90)
            self.assertFalse(any("pan map right" in l for l in logs), f"Linear F3 fog map must not pan right: {logs}")

    def test_event_check_skips_sinner_click_when_check_passed_or_skip_red_active(self):
        import copy, threading
        p_red = r"C:\Users\minht.DESKTOP-7EBFRE0\.gemini\antigravity\brain\98b3cc9c-a341-454b-aabc-d27b7bc2b1f6\scratch\ev3_key\t_0968s.jpg"
        p_grey = r"C:\Users\minht.DESKTOP-7EBFRE0\.gemini\antigravity\brain\98b3cc9c-a341-454b-aabc-d27b7bc2b1f6\scratch\ev2_key\t_108s.jpg"
        if os.path.exists(p_red):
            fr = cv2.cvtColor(cv2.resize(cv2.imread(p_red)[24:628, 4:1040], lm.BASE), cv2.COLOR_BGR2GRAY)
            c = copy.deepcopy(DEF_MCFG); c["dry_run"] = True; logs = []
            ctx = RunCtx(c, MirrorLogger(gui_log=logs.append, save_debug_png=False), threading.Event())
            HANDLERS["EVENT_CHECK_PICK"](ctx, fr, (12, 36, 1554, 906), 28, "EVENT_CHECK_PICK", "mirror/very_high", (939, 867), 0.90)
            self.assertTrue(any("click mirror/skip_red" in l for l in logs), f"Expected skip_red click when active, got {logs}")
            self.assertFalse(any("very_high" in l for l in logs), f"Must NOT click very_high when skip_red active: {logs}")
        if os.path.exists(p_grey):
            fr = cv2.cvtColor(cv2.resize(cv2.imread(p_grey)[24:626, 4:1038], lm.BASE), cv2.COLOR_BGR2GRAY)
            c = copy.deepcopy(DEF_MCFG); c["dry_run"] = True; logs = []
            ctx = RunCtx(c, MirrorLogger(gui_log=logs.append, save_debug_png=False), threading.Event())
            HANDLERS["EVENT_CHECK_PICK"](ctx, fr, (12, 36, 1546, 902), 28, "EVENT_CHECK_PICK", "mirror/very_high", (603, 867), 0.90)
            self.assertTrue(any("click event_advance" in l for l in logs), f"Expected event_advance click on Check Passed, got {logs}")
            self.assertFalse(any("very_high" in l for l in logs), f"Must NOT click very_high after Check Passed: {logs}")

    def test_event_check_picks_sinner_on_who_should_do_it_threshold_screen(self):
        import copy, threading
        p_pick = os.path.join(lm.DIR, "debug", "20261209_030250_EVENT_CHECK_PICK.png")
        if not os.path.exists(p_pick):
            return
        fr = cv2.imread(p_pick, 0)
        c = copy.deepcopy(DEF_MCFG); c["dry_run"] = True; logs = []
        ctx = RunCtx(c, MirrorLogger(gui_log=logs.append, save_debug_png=False), threading.Event())
        HANDLERS["EVENT_CHECK_PICK"](ctx, fr, (0, 0, lm.BASE[0], lm.BASE[1]), 28, "EVENT_CHECK_PICK", "mirror/high", (260, 745), 0.90)
        self.assertTrue(any("click mirror/high" in l for l in logs), f"Expected High sinner click on 'Who should do it?' screen, got {logs}")
        self.assertFalse(any("check result visible" in l for l in logs), f"Must NOT treat 'Threshold + Predicted ???' as check result: {logs}")

    def test_enter_dialog_waits_4_5s_and_reward_card_polls_header_gone(self):
        import copy, threading
        from unittest.mock import patch
        import mirror.handlers as mh
        c = copy.deepcopy(DEF_MCFG); c["dry_run"] = False; logs = []
        ctx = RunCtx(c, MirrorLogger(gui_log=logs.append, save_debug_png=False), threading.Event())
        sleeps = []
        with patch.object(ctx, "act_click", return_value=True), \
             patch.object(lm, "sleep", side_effect=lambda s: sleeps.append(s)):
            mh.h_enter_dialog(ctx, np.zeros((814, 1532), np.uint8), (0, 0, 1532, 814), 3, "ENTER_DIALOG", "mirror/enter_btn", (900, 620), 0.95)
        self.assertTrue(any(s >= 4.5 for s in sleeps), f"Expected >=4.5s sleep in h_enter_dialog, got {sleeps}")

        # h_reward_card polls until mirror/reward_hdr disappears (2 polls still present -> 3rd gone)
        hdr_seq = iter([((400, 120), 0.90), ((400, 120), 0.90), None])
        sleeps2 = []
        with patch.object(ctx, "act_click", return_value=True), \
             patch.object(mh, "confirm_once", return_value=True), \
             patch.object(lm, "grab", return_value=np.zeros((814, 1532), np.uint8)), \
             patch.object(mh, "match_ms", side_effect=lambda *a, **kw: next(hdr_seq)), \
             patch.object(lm, "sleep", side_effect=lambda s: sleeps2.append(s)), \
             patch.object(mh.ocr, "find_text", return_value=None):
            mh.h_reward_card(ctx, np.zeros((814, 1532), np.uint8), (0, 0, 1532, 814), 41, "REWARD_CARD", "mirror/reward_hdr", (400, 120), 0.95)
        self.assertGreaterEqual(len(sleeps2), 2, f"Expected polling sleeps while reward_hdr still visible, got {sleeps2}")

    def test_theme_pack_avoids_full_stopped_by_a_bullet_on_0_of_3_fallback(self):
        import copy, threading
        p1004 = r"C:\Users\minht.DESKTOP-7EBFRE0\.gemini\antigravity\brain\98b3cc9c-a341-454b-aabc-d27b7bc2b1f6\scratch\ev5_key\t_1004s.jpg"
        if not os.path.exists(p1004):
            return
        fr = cv2.cvtColor(cv2.resize(cv2.imread(p1004)[24:628, 4:1040], lm.BASE), cv2.COLOR_BGR2GRAY)
        rect = (0, 0, lm.BASE[0], lm.BASE[1])
        c = copy.deepcopy(DEF_MCFG); c["dry_run"] = True; logs = []
        ctx = RunCtx(c, MirrorLogger(gui_log=logs.append, save_debug_png=False), threading.Event())
        ctx.floor = 3
        ctx.refreshes = 3
        self.assertTrue(HANDLERS["THEME_PACK"](ctx, fr, rect, 12, "THEME_PACK", "mirror/theme_hdr_f3", (760, 140), 0.90))
        drag_log = next((l for l in logs if "drag " in l), "")
        self.assertTrue(drag_log, f"Expected fallback pack drag log, got {logs}")
        m = re.search(r"pt=\((\d+),", drag_log)
        self.assertIsNotNone(m, f"Missing pt in {drag_log}")
        px = int(m.group(1))
        # Slot 1 (Full-Stopped by a Bullet) is around x=265; must skip it and pick Slot 2 (Dizzying Waves, x ~ 515)
        self.assertGreaterEqual(px, 410, f"Dragged avoided Slot 1 'Full-Stopped by a Bullet'! {drag_log}")
        self.assertLessEqual(px, 630, f"Expected Slot 2 'Dizzying Waves' around x=515, got {drag_log}")

    def test_h_map_scans_after_zoom_out_and_handles_floor_transition(self):
        import copy, threading
        from unittest.mock import patch
        import mirror.handlers as mh
        p_old = r"C:\Users\minht.DESKTOP-7EBFRE0\.gemini\antigravity\brain\98b3cc9c-a341-454b-aabc-d27b7bc2b1f6\scratch\ev5_key\t_1010s.jpg"
        p_new = r"C:\Users\minht.DESKTOP-7EBFRE0\.gemini\antigravity\brain\98b3cc9c-a341-454b-aabc-d27b7bc2b1f6\scratch\ev5_key\t_1016s.jpg"
        if not (os.path.exists(p_old) and os.path.exists(p_new)):
            return
        fr_old = cv2.cvtColor(cv2.resize(cv2.imread(p_old)[24:628, 4:1040], lm.BASE), cv2.COLOR_BGR2GRAY)
        fr_new = cv2.cvtColor(cv2.resize(cv2.imread(p_new)[24:628, 4:1040], lm.BASE), cv2.COLOR_BGR2GRAY)
        rect = (0, 0, lm.BASE[0], lm.BASE[1])
        events = []
        # Simulate live h_map on first floor entry: zoom out x4 MUST execute BEFORE scan floor map ready
        frames = iter([fr_old, fr_new, fr_new, fr_new])
        c = copy.deepcopy(DEF_MCFG); c["dry_run"] = False; logs = []
        ctx = RunCtx(c, MirrorLogger(gui_log=logs.append, save_debug_png=False), threading.Event())
        ctx.floor = 3
        ctx.expected_floor = 3
        ctx.floor_entered = True
        orig_wait = mh._wait_floor_map_ready_ex
        def _rec_zoom(cp, n):
            events.append(("zoom", n))
        def _rec_wait(*a, **kw):
            events.append(("scan", kw.get("expected_floor")))
            return orig_wait(*a, **kw)
        with patch.object(mh, "_do_zoom_out", side_effect=_rec_zoom), \
             patch.object(mh, "_wait_floor_map_ready_ex", side_effect=_rec_wait), \
             patch.object(lm, "grab", side_effect=lambda r: next(frames, fr_new)), \
             patch.object(mh, "_grab_bgr", return_value=np.zeros((lm.BASE[1], lm.BASE[0], 3), dtype=np.uint8)), \
             patch.object(lm, "sleep", return_value=None):
            mh.h_map(ctx, fr_old, rect, 16, "MAP", "mirror/map_hdr", (160, 110), 0.90)
        self.assertGreaterEqual(len(events), 2, f"Expected zoom then scan events, got {events}")
        self.assertEqual(events[0], ("zoom", 4), f"Zoom out x4 must happen BEFORE map scan: {events}")
        self.assertEqual(events[1], ("scan", 3), f"Map scan must happen right AFTER zoom out: {events}")
        # Because fr_old (Floor 2) was seen before fr_new (Floor 3), a second zoom out x4 must run on the arrived floor
        self.assertEqual(events[2], ("zoom", 4), f"Expected re-zoom after floor transition: {events}")

    def test_event_choice_centers_pass_to_gain_and_choice_top_inside_box(self):
        import copy, threading
        p25 = r"C:\Users\minht.DESKTOP-7EBFRE0\.gemini\antigravity\brain\6ee73c2f-2878-461a-8c7e-edbb885a739c\scratch\docx_media\d5_image25.png"
        p27 = r"C:\Users\minht.DESKTOP-7EBFRE0\.gemini\antigravity\brain\6ee73c2f-2878-461a-8c7e-edbb885a739c\scratch\docx_media\d5_image27.png"
        if not (os.path.exists(p25) and os.path.exists(p27)):
            return
        rect = (0, 0, lm.BASE[0], lm.BASE[1])
        # Case 1: d5_image25 composited onto right panel -> Choice 2 has "Pass to gain" (y in 337..460)
        g25 = cv2.imread(p25, 0)
        g25_s = cv2.resize(g25, (580, int(g25.shape[0] * 580 / g25.shape[1])))
        canvas = np.zeros((lm.BASE[1], lm.BASE[0]), dtype=np.uint8)
        canvas[108:108 + g25_s.shape[0], 825:825 + g25_s.shape[1]] = g25_s
        c = copy.deepcopy(DEF_MCFG); c["dry_run"] = True; logs = []
        ctx = RunCtx(c, MirrorLogger(gui_log=logs.append, save_debug_png=False), threading.Event())
        self.assertTrue(HANDLERS["EVENT_CHOICE"](ctx, canvas, rect, 25, "EVENT_CHOICE", "mirror/choices_hdr", (900, 130), 0.90))
        click_log = next((l for l in logs if "to_gain" in l), "")
        self.assertTrue(click_log, f"Expected Pass to gain click on Choice 2, got {logs}")
        m = re.search(r"pt=\((\d+),(\d+)\)", click_log)
        self.assertIsNotNone(m, f"Missing pt in {click_log}")
        cx, cy = int(m.group(1)), int(m.group(2))
        self.assertTrue(1050 <= cx <= 1180, f"Expected horizontal center of choice box, got {click_log}")
        self.assertTrue(365 <= cy <= 435, f"Expected vertical center of Choice 2 (337..460), got {click_log}")

        # Case 2: No "Pass to gain" and no Proceed -> choice_top must land dead-center of Choice 1 (186..299), NOT y=310 gap
        g27 = cv2.resize(cv2.imread(p27, 0), lm.BASE)
        g27[620:814, 1150:1532] = 0  # mask Proceed button
        logs2 = []
        ctx2 = RunCtx(c, MirrorLogger(gui_log=logs2.append, save_debug_png=False), threading.Event())
        self.assertTrue(HANDLERS["EVENT_CHOICE"](ctx2, g27, rect, 25, "EVENT_CHOICE", "mirror/choices_hdr", (900, 130), 0.90))
        top_log = next((l for l in logs2 if "choice_top" in l), "")
        self.assertTrue(top_log, f"Expected choice_top click, got {logs2}")
        m2 = re.search(r"pt=\((\d+),(\d+)\)", top_log)
        self.assertIsNotNone(m2)
        cy2 = int(m2.group(2))
        self.assertTrue(210 <= cy2 <= 280, f"choice_top must hit center of Choice 1 (186..299), not gap y=310: {top_log}")

if __name__ == "__main__":
    unittest.main()
