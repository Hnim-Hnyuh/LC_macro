# Change Requests

| ID | Status | Note |
| :--- | :--- | :--- |
| CR-1 | **APPLIED** | Added "Mirror Dungeon" button in `limbus_macro.py` |
| CR-2 | **APPLIED** | Optional `clicks=None` in `wait_click` + `clicks=1` & OCR `Daily Count` guard in `charge()` |
| CR-3 | **APPLIED** | Timeout + `exit_check` (MAP/REWARD/DEFEAT) in `combat_loop` |
| CR-4 | **APPLIED** | Unified `TPL` registry table in `core/capture.py` |
| CR-5 | **APPLIED** | Filled `requirements.txt`, removed `__pycache__` and 4 unused assets |
| CR-6 | PENDING | `rand_worker` error logging & `tap_safe` callable |
| CR-7 | **APPLIED** | Split `limbus_macro.py` into `core/` (`state`, `capture`, `input`, `tasks`, `combat`, `gui`) + facade |
| CR-8 | **APPLIED (Option A)** | `select_team()` & global `find()` auto-scale across window resolutions |
| CR-9 | **APPLIED** | Heavy-tailed 85/15 mixture `human_delay()` + `mouse_hold_dur()` (`core/input.py`) |
| CR-10 | **APPLIED** | Replaced `pyautogui` input calls with raw Win32 `SendInput` (`ctypes`) (`core/input.py`) |
| CR-11 | **APPLIED** | 2D Gaussian `jitter_pt()` & rare safe miss-click recovery (`core/input.py`) |
| CR-12 | **APPLIED** | Theme Pack priority list (`_floor_pack_list`) & OCR Shop auto-buy (`shop_logic`) |

---

## CR-1 [APPLIED]: Add "Mirror Dungeon" button in `limbus_macro.py`
- **File:** `limbus_macro.py`
- **Lines:** 724–726
- **Why:** Allow opening the Mirror Dungeon window directly from the main macro GUI instead of running `launch_mirror.py` separately.
- **Exact diff:**
```diff
     tk.Button(root, text="Testing - combat", command=open_combat).pack(fill="x", padx=6, pady=(0, 4))
+    from mirror.gui import open_window as open_mirror
+    tk.Button(root, text="Mirror Dungeon", command=lambda: open_mirror(root, log, run_bg, stop)).pack(fill="x", padx=6, pady=(0, 4))
     st_lbl = tk.Label(root, text="Idle"); st_lbl.pack()
```
- **Risk:** Low. Lazy import avoids circular import on startup; main window height (`320x370`) may need `+28px` (`320x400`) to fit comfortably.

---

## CR-2: Optional `clicks=None` parameter in `wait_click`
- **File:** `limbus_macro.py`
- **Lines:** 252–265
- **Why:** Currently any template name containing `"confirm"` triggers 1–5 random clicks. Resource-spending or irreversible confirm dialogs need a guaranteed single click while keeping default behaviour unchanged.
- **Exact diff:**
```diff
-def wait_click(name, timeout=8, log=None):
+def wait_click(name, timeout=8, log=None, clicks=None):
     rect = get_rect()
     pt = wait_find(name, timeout, log=log) or fb_pt(name, rect)
     if not pt:
         raise TimeoutError(f"Timeout: {name} (best={last_score.get(name)})")
     if log and last_score.get(name, 1) < 0.72 and name in cfg["fallback"]:
         log(f"Fallback: {name}")
     if name in JITTER_BTNS:
         pt = jitter_pt(name, *pt, rect)
     if name == "drive":
         click(*pt, times=2, gap=0.67)
     else:
-        click(*pt, random.randint(1, 5) if "confirm" in name else 1)
+        n = clicks if clicks is not None else (random.randint(1, 5) if "confirm" in name else 1)
+        click(*pt, n)
```
- **Risk:** Very low. Fully backwards-compatible (`clicks=None` preserves existing spam-confirm behaviour).

---

## CR-3: Timeout and Defeat detection in `combat_loop`
- **File:** `limbus_macro.py`
- **Lines:** 483–545
- **Why:** `combat_loop` currently loops indefinitely if a battle stalls and never detects the Defeat screen, blocking Mirror Dungeon recovery to S47–S52.
- **Exact diff:**
```diff
-def combat_loop(log):
+def combat_loop(log, timeout=600):
     log("Waiting for battle screen (<< MAX)...")
     rect = get_rect(focus=True)
     in_load, load_left = False, 0
+    t_battle = time.time()
...
     while not stop_ev.is_set():
+        if time.time() - t_battle > timeout:
+            log(f"Abort combat: timeout > {timeout}s")
+            return "timeout"
         fr_raw = grab_raw(rect)
         if handle_loading(cv2.resize(fr_raw, BASE)):
             continue
+        if find("mirror/defeat", 0.78, log=log, frame=cv2.resize(fr_raw, BASE), rect=rect):
+            log("Defeat detected in combat_loop")
+            return "defeat"
         if find("victory", 0.78, log=log, frame=fr_raw, rect=rect, raw=True):
             ...
-            return True
+            return "victory"
```
- **Risk:** Low. `"victory"` is truthy (`bool("victory") == True`), so existing callers checking `if combat_loop(log):` still work; callers wanting explicit status check `== "victory"`.

---

## CR-4 [ON-HOLD — after M6]: Unified `TPL` table with pre-scaled templates (remove `raw`/`BASE` split)
- **File:** `limbus_macro.py`
- **Lines:** 76–155
- **Why:** Currently half of templates use `BASE=1532x814` resize and half use `raw=True`, causing scale mismatches when templates are cropped at different resolutions. A single `TPL = {name: (thr, roi, bright)}` table with pre-scaled templates eliminates per-frame resize overhead.
- **Exact diff:** Deferred until Mirror Dungeon is verified stable; requires re-checking scale of all 47 existing assets.
- **Risk:** Medium. Touches every existing task (`charge`, `skip10`, `thread`, `select_team`, `combat_loop`).

---

## CR-5 [APPLIED]: Repo hygiene (`requirements.txt`, `__pycache__`, unused assets)
- **File:** `requirements.txt`, `__pycache__/`, `assets/image.png`, `assets/daily_bonuses.png`, `assets/team_testing.png`, `assets/team_testing_sel.png`
- **Why:** `requirements.txt` is currently empty; `__pycache__/` and 4 legacy assets are no longer referenced.
- **Exact diff (`requirements.txt`):**
```diff
+opencv-python
+numpy
+mss
+pyautogui
+pygetwindow
```
- **Risk:** Very low. Confirm none of the 4 unused assets are needed for manual testing before deletion.

---

## CR-6: `rand_worker` exception logging and `tap_safe` callable
- **File:** `limbus_macro.py`
- **Lines:** 209–217
- **Why:** `rand_worker` silently swallows exceptions and taps regardless of current screen state. Adding `tap_safe=None` lets callers gate random taps safely.
- **Exact diff:**
```diff
-def rand_worker(done_ev, log):
+def rand_worker(done_ev, log, tap_safe=None):
     while not done_ev.wait(random.uniform(60, 120)):
         if stop_ev.is_set():
             return
+        if tap_safe and not tap_safe():
+            continue
         try:
             if not done_ev.is_set():
                 tap_random(get_rect(), (1, 3), (0.05, 0.2), log, "Random click")
-        except Exception:
-            pass
+        except Exception as e:
+            log(f"rand_worker err: {e}")
```
- **Risk:** Very low. Default `tap_safe=None` preserves existing behaviour.

---

## CR-7 [ON-HOLD — after M6]: Split `limbus_macro.py` into modules
- **File:** `limbus_macro.py` (733 lines)
- **Why:** Once Mirror Dungeon is stable, splitting `limbus_macro.py` into `core/` (`capture.py`, `input.py`, `tasks.py`, `combat.py`, `gui.py`) improves maintainability.
- **Risk:** Medium. Defer until M6 is complete and tested live.

---

## CR-8 [APPLIED — Option A]: `select_team()` & global `find()` auto-scale
- **File:** `limbus_macro.py`
- **Lines:** 396–450
- **Why:** `select_team()` matches `teams_hdr` and `teams/lm_*` with `raw=True` (`LM_THR = 0.88`) and uses raw-pixel `team_slot_h`. When the game window size differs from the resolution used to capture `assets/teams/lm_*.png`, matching fails (e.g. `teams/lm_9 not found (best=0.44)`).
- **Options:**
  1. **Option A (Auto-scale in `select_team`):** Scale `teams/lm_*` templates (or switch to `BASE`-normalized / multi-scale matching) and scale `team_slot_h` proportionally to `rect[3] / BASE[1]` so team selection works at any window size.
  2. **Option B (Window-size guard / preset):** Keep `raw=True` untouched, add a pre-check warning (or auto-resize helper) when the Limbus Company client rect differs from the calibrated resolution (`1532x814` or user-saved rect).
- **Risk:** Low (Option B) to Medium (Option A — affects `select_team` for both `Testing - combat` and Mirror Dungeon).

---

## CR-9 [PENDING]: Heavy-tailed / higher-variance click & pause timing distribution
- **File:** `limbus_macro.py`, `mirror/handlers.py`
- **Why:** Current `sleep()` and `click()` delays use narrow uniform ranges (e.g. `0.05–0.2s` or fixed `0.8s`), producing a low standard deviation across tens/hundreds of clicks. Real human click cadence is right-skewed / heavy-tailed (mostly ~150–400ms, occasionally hesitating 0.8–2.5s).
- **Proposed approach:** Replace narrow uniform/fixed post-click waits with a log-normal / mixture distribution (e.g. 85% normal quick cadence + 15% longer hesitation) and randomized mouse-down/up hold duration (`40–130ms`).
- **Risk:** Low. Slightly increases total run time (~5–10%) in exchange for realistic timing variance.

---

## CR-10 [PENDING]: Direct Win32 `SendInput` via `ctypes` (replace `pyautogui`)
- **File:** `limbus_macro.py` (and `mirror/handlers.py` scroll/key calls)
- **Why:** Remove `pyautogui` wrapper overhead and fixed internal pause/legacy `mouse_event` calls by invoking Win32 `SendInput` (`INPUT`/`MOUSEINPUT`/`KEYBDINPUT`) directly via `ctypes`.
- **Notes:** Needs user decision after technical comparison (both `pyautogui` and `SendInput` set `LLMHF_INJECTED` / `LLKHF_INJECTED` in Windows low-level hooks; `SendInput` mainly improves timing control, removes `mouse_event` deprecation, and removes `pyautogui` dependency/signatures).
- **Risk:** Medium. Touches all mouse move, click, drag, scroll, and keyboard input paths; must keep `FAILSAFE`/Esc stop reliable.

---

## CR-11 [PENDING]: Expand click jitter boundary & natural miss-click recovery
- **File:** `limbus_macro.py` (`jitter_pt`), `mirror/handlers.py`
- **Why:** Currently `jitter_pt()` strictly clamps clicks inside 76% of the button box. Real users occasionally click near the button edge or slightly miss a button, pause briefly, then adjust and click again.
- **Proposed approach:** Use a 2D Gaussian-like distribution centered on the button so ~85% land inside 76%, ~10–12% land near the 76–100% edge, and ~2–5% intentionally undershoot/overshoot slightly outside non-destructive buttons (followed by a natural 0.25–0.6s pause + micro-correction click). Exclude irreversible/resource-spending buttons or handle via state re-check.
- **Risk:** Low–Medium. Must ensure miss-clicks never hit an adjacent destructive button (e.g. `Forfeit`, `Refuse`, `Cancel`).

---

## CR-12 [PENDING]: Theme Pack priority list & Shop Gift buy/enhance/fuse logic
- **File:** `mirror/cfg.py`, `mirror/handlers.py`, `mirror/gui.py`
- **Why:** Currently `h_theme_pack()` looks for a single configured pack per floor and falls back to the leftmost pack once refreshes hit `0/3`, while `h_shop()` leaves immediately without buying or enhancing E.G.O Gifts.
- **Proposed approach:**
  1. Allow configuring an ordered priority/weight list of Theme Packs per floor (e.g. `["pack_flatbroke", "pack_hells", ...]`) so when refreshes run out, the best available pack on screen is chosen instead of blindly dragging leftmost.
  2. Implement `shop_logic()` using `mirror/ocr.py` + keyword templates to read Cost, buy matching-keyword E.G.O Gifts within budget, and optionally enhance/fuse gifts before clicking Leave.
- **Risk:** Low–Medium. Keep default shop behaviour toggleable (`shop_auto_buy: false`) so fast-farm runs remain unaffected.
