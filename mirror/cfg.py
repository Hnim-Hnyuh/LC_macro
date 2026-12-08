import collections, copy, glob, json, os, time
from datetime import datetime
import cv2
import limbus_macro as lm

MCFG_PATH = os.path.join(lm.DIR, "mirror_config.json")
LOG_DIR = os.path.join(lm.DIR, "logs")
DEBUG_DIR = os.path.join(lm.DIR, "debug")

ALL_KEYWORDS = ["Burn", "Bleed", "Tremor", "Rupture", "Sinking", "Poise", "Charge", "Slash", "Pierce", "Blunt"]
READY_KEYWORDS = {"Pierce"}
GRACE_NAMES = [
    "Star of the Beginning", "Cumulating Starcloud", "Interstellar Travel", "Star-shower", "Binary Star-shop",
    "Moon Star-shop", "Favor of the Nebulae", "Starlight Guidance", "Chance Comet", "Perfected Possibility",
]

DEF_MCFG = {
    "team_id": 0,
    "sinners": [],
    "enhance_all": {"plus": False, "plus2": False},
    "graces": [False] * 10,
    "keyword": "Pierce",
    "gift_slots": [1, 3],
    "keywords": {"Pierce": {"tpl": "mirror/kw_pierce", "gifts": [1, 3]}},
    "floors": [
        {"pack": "pack_flatbroke", "mode": "normal"},
        {"pack": "pack_hells", "mode": "keep"},
        {"pack": "pack_hatred", "mode": "hard"},
    ],
    "floors_to_run": 3,
    "runs": 1,
    "dry_run": False,
    "start_from_current": False,
    "auto_charge_before_claim": False,
    "shop_auto_buy": False,
    "shop_max_buys": 2,
    "save_debug_png": True,  # NOTE: debug_png (toggle/remove easily)
    "unknown_timeout": 20,
    "same_state_timeout": 60,
    "max_runtime_min": 60,
    "tick_sec": 0.5,
}

def load_mcfg():
    c = copy.deepcopy(DEF_MCFG)
    if os.path.exists(MCFG_PATH):
        with open(MCFG_PATH, encoding="utf-8") as f:
            u = json.load(f)
        for k, v in u.items():
            if k in ("enhance_all", "keywords") and isinstance(v, dict):
                c[k].update(v)
            elif k in c:
                c[k] = v
        if len(c["graces"]) != 10:
            c["graces"] = (c["graces"] + [False] * 10)[:10]
        c["graces"] = [bool(g.get("plus") or g.get("plus2")) if isinstance(g, dict) else bool(g) for g in c["graces"]]
        if len(c["floors"]) != 3:
            c["floors"] = (c["floors"] + copy.deepcopy(DEF_MCFG["floors"]))[:3]
    else:
        save_mcfg(c)
    return c

def save_mcfg(c):
    lm.save_json(MCFG_PATH, c, 2)

class MirrorLogger:
    def __init__(self, gui_log=None, save_debug_png=True):
        self.gui_log = gui_log
        self.save_debug_png = save_debug_png
        self.recent = collections.deque(maxlen=5)
        os.makedirs(LOG_DIR, exist_ok=True)
        self._rotate_logs()

    def _rotate_logs(self):
        files = sorted(glob.glob(os.path.join(LOG_DIR, "mirror_*.log")))
        for old in files[:-7]:
            try:
                os.remove(old)
            except OSError:
                pass

    def _log_path(self):
        return os.path.join(LOG_DIR, f"mirror_{datetime.now().strftime('%Y%m%d')}.log")

    def log(self, step, floor, state, action, score=None, pt=None):
        ts = time.strftime("%H:%M:%S")
        s_tag = f"S{step}" if step is not None else "S0"
        tail = ""
        if score is not None or pt is not None:
            parts = []
            if score is not None:
                parts.append(f"score={score:.2f}")
            if pt is not None:
                parts.append(f"pt=({pt[0]},{pt[1]})")
            tail = " | " + " ".join(parts)
        line = f"[{ts}][{s_tag}][F{floor}][{state}] {action}{tail}"
        self.recent.append(line)
        with open(self._log_path(), "a", encoding="utf-8") as f:
            f.write(line + "\n")
        if self.gui_log:
            self.gui_log(line)
        return line

    def save_debug(self, frame, state):  # NOTE: debug_png
        if not self.save_debug_png or frame is None:
            return None
        os.makedirs(DEBUG_DIR, exist_ok=True)
        path = os.path.join(DEBUG_DIR, f"{time.strftime('%Y%m%d_%H%M%S')}_{state}.png")
        cv2.imwrite(path, frame)
        files = sorted(glob.glob(os.path.join(DEBUG_DIR, "*.png")))
        for old in files[:-50]:
            try:
                os.remove(old)
            except OSError:
                pass
        return path

    def error(self, step, floor, state, msg, frame=None):
        dbg = self.save_debug(frame, state)
        ctx = " || ".join(self.recent)
        return self.log(step, floor, state, f"ERROR: {msg} | dbg={dbg} | last5=[{ctx}]")
