import ctypes, json, os, threading
from datetime import datetime, timedelta

DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CFG_PATH, STATE_PATH, ASSETS_DIR = (os.path.join(DIR, x) for x in ("config.json", "state.json", "assets"))
BASE, LM_THR = (1532, 814), 0.88
TEAM_MARKS = [(0, "teams/lm_0"), (9, "teams/lm_9"), (19, "teams/lm_19"), (29, "teams/lm_29"), (39, "teams/lm_39")]
DEF_CFG = {
    "delay": 0.8, "reset_hour": 7, "team_slot_h": 45.4,
    "fallback": {"energy_bar": [0.300, 0.934], "drive": [0.768, 0.919], "luxcavation": [0.344, 0.160]},
    "tasks": {"charge": {"en": True, "n": 2}, "skip10": {"en": True, "n": 1}, "thread": {"en": True, "n": 3}},
    "combat": {"team_id": 0, "sinners": []},
}
stop_ev, click_lock, tls = threading.Event(), threading.Lock(), threading.local()
tpl_cache, missing, last_score, last_scale, scale_cache, last_clicks, _hwnd = {}, set(), {}, {}, {}, {}, [0]
JITTER_BTNS = {
    "luxcavation", "skip_battle", "thread_skip_battle", "energy_bar",
    "tab_lunacy", "tab_modules", "btn_max", "confirm", "victory_confirm",
    "mirror/tile", "mirror/dungeon08", "mirror/enter_btn", "team_slot", "leftmost_gift",
    "mirror/gift_refuse", "mirror/skip_red", "mirror/gift_select",
    "mirror/claim_rewards", "mirror/claim_5", "mirror/refresh_03",
    "mirror/confirm_team", "mirror/confirm_grace", "mirror/confirm_gift", "mirror/confirm_reward",
    "mirror/pack_flatbroke", "mirror/pack_hells", "mirror/pack_hatred",
}
JITTER_KEYWORDS = (
    "refuse", "skip", "confirm", "refresh", "select", "claim", "pack",
    "mirror/kw_", "gift_slot", "reward_gift", "team_slot",
)
on_state = lambda: None
U32 = ctypes.windll.user32

class R(ctypes.Structure):
    _fields_ = [("l", ctypes.c_long), ("t", ctypes.c_long), ("r", ctypes.c_long), ("b", ctypes.c_long)]

class P(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

def save_json(path, data, indent=None):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=indent)

def load_cfg():
    c = json.loads(json.dumps(DEF_CFG))
    if os.path.exists(CFG_PATH):
        with open(CFG_PATH, encoding="utf-8") as f:
            u = json.load(f)
        c.update({k: v for k, v in u.items() if k not in ("fallback", "tasks", "combat")})
        for sec in ("fallback", "combat"):
            c[sec].update(u.get(sec, {}))
        for k, v in u.get("tasks", {}).items():
            if k in c["tasks"] and isinstance(v, dict):
                c["tasks"][k].update(v)
    else:
        save_json(CFG_PATH, c, 2)
    return c

cfg = load_cfg()

def load_state():
    d = (datetime.now() - timedelta(hours=cfg["reset_hour"])).strftime("%Y-%m-%d")
    if os.path.exists(STATE_PATH):
        with open(STATE_PATH, encoding="utf-8") as f:
            st = json.load(f)
        if st.get("date") == d:
            return st
    st = {"date": d, "charges": 0}
    save_json(STATE_PATH, st)
    return st
