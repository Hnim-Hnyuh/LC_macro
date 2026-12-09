import ctypes, math, random, time
from core.state import BASE, JITTER_BTNS, JITTER_KEYWORDS, P, U32, cfg, click_lock, last_clicks, last_scale, last_score, stop_ev
from core.capture import fb_pt, get_rect, load_tpl, wait_find

# --- CR-10: Raw Win32 SendInput via ctypes (replaces pyautogui) ---
INPUT_MOUSE = 0
INPUT_KEYBOARD = 1
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_VIRTUALDESK = 0x4000
MOUSEEVENTF_ABSOLUTE = 0x8000
KEYEVENTF_KEYUP = 0x0002

SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79

VK_MAP = {
    "escape": 0x1B, "esc": 0x1B,
    "enter": 0x0D, "return": 0x0D,
    "space": 0x20, "tab": 0x09,
    "p": 0x50,
}

ULONG_PTR = ctypes.c_uint64 if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_uint32

class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", ctypes.c_long), ("dy", ctypes.c_long),
        ("mouseData", ctypes.c_uint32), ("dwFlags", ctypes.c_uint32),
        ("time", ctypes.c_uint32), ("dwExtraInfo", ULONG_PTR),
    ]

class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", ctypes.c_uint16), ("wScan", ctypes.c_uint16),
        ("dwFlags", ctypes.c_uint32), ("time", ctypes.c_uint32),
        ("dwExtraInfo", ULONG_PTR),
    ]

class _INPUT_UNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT)]

class INPUT(ctypes.Structure):
    _anonymous_ = ("_u",)
    _fields_ = [("type", ctypes.c_uint32), ("_u", _INPUT_UNION)]

class FailSafeException(Exception):
    pass

def _send_input(*inputs):
    arr = (INPUT * len(inputs))(*inputs)
    return U32.SendInput(len(inputs), ctypes.byref(arr), ctypes.sizeof(INPUT))

def get_cursor_pos():
    pt = P(0, 0)
    U32.GetCursorPos(ctypes.byref(pt))
    return int(pt.x), int(pt.y)

def _check_failsafe():
    x, y = get_cursor_pos()
    if x <= 2 and y <= 2:
        raise FailSafeException("Failsafe corner (0, 0) triggered")

def move_abs(x, y):
    _check_failsafe()
    vx = U32.GetSystemMetrics(SM_XVIRTUALSCREEN)
    vy = U32.GetSystemMetrics(SM_YVIRTUALSCREEN)
    vw = max(1, U32.GetSystemMetrics(SM_CXVIRTUALSCREEN))
    vh = max(1, U32.GetSystemMetrics(SM_CYVIRTUALSCREEN))
    nx = int(round((int(x) - vx) * 65535.0 / max(1, vw - 1)))
    ny = int(round((int(y) - vy) * 65535.0 / max(1, vh - 1)))
    inp = INPUT(type=INPUT_MOUSE, mi=MOUSEINPUT(
        dx=max(0, min(65535, nx)), dy=max(0, min(65535, ny)),
        dwFlags=MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK,
    ))
    _send_input(inp)

def mouse_down():
    _check_failsafe()
    _send_input(INPUT(type=INPUT_MOUSE, mi=MOUSEINPUT(dwFlags=MOUSEEVENTF_LEFTDOWN)))

def mouse_up():
    _send_input(INPUT(type=INPUT_MOUSE, mi=MOUSEINPUT(dwFlags=MOUSEEVENTF_LEFTUP)))

def mouse_hold_dur():
    """CR-9: Human-like mouse button press duration (40-130ms)."""
    return random.uniform(0.04, 0.13)

def mouse_click():
    mouse_down()
    sleep(mouse_hold_dur())
    mouse_up()

def scroll(amount):
    """CR-10: Send mouse wheel scroll via Win32 SendInput (negative = scroll down/zoom out)."""
    _check_failsafe()
    delta = ctypes.c_uint32(int(amount) & 0xFFFFFFFF).value
    _send_input(INPUT(type=INPUT_MOUSE, mi=MOUSEINPUT(mouseData=delta, dwFlags=MOUSEEVENTF_WHEEL)))

def press_key(key):
    """CR-10: Press & release a keyboard key via Win32 SendInput."""
    _check_failsafe()
    k = str(key).lower()
    vk = VK_MAP.get(k, ord(k.upper()) if len(k) == 1 else 0)
    if not vk:
        return
    scan = U32.MapVirtualKeyW(vk, 0)
    _send_input(INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=0)))
    sleep(random.uniform(0.035, 0.095))
    _send_input(INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=KEYEVENTF_KEYUP)))

# --- CR-9: Heavy-tailed / mixture timing distribution ---
MIN_BTN_DELAY = 0.5

def human_delay(base=None):
    """85% quick log-normal cadence around base (~150-450ms), 15% natural hesitation (0.75-2.2s)."""
    b = 0.30 if base is None else max(0.05, float(base))
    if random.random() < 0.15:
        return random.uniform(max(0.75, b * 1.8), max(1.6, b * 3.2))
    val = random.lognormvariate(math.log(max(0.08, b)), 0.32)
    return max(0.06, min(b * 2.4, val))

def sleep(sec):
    if stop_ev.wait(max(0.0, float(sec))):
        raise InterruptedError("Stopped")

def human_move(tx, ty, dur=None):
    sx, sy = get_cursor_pos()
    dur = (random.uniform(0.16, 0.34) if dur is None else dur)
    steps = random.randint(10, 18)
    cx = (sx + tx) / 2 + random.randint(-70, 70)
    cy = (sy + ty) / 2 + random.randint(-50, 50)
    dt = max(0.004, dur / steps)
    for i in range(1, steps + 1):
        if stop_ev.is_set():
            raise InterruptedError("Stopped")
        u = i / steps
        t = u * u * (3 - 2 * u)
        px = int((1 - t) ** 2 * sx + 2 * (1 - t) * t * cx + t ** 2 * tx)
        py = int((1 - t) ** 2 * sy + 2 * (1 - t) * t * cy + t ** 2 * ty)
        move_abs(px, py)
        sleep(dt)

# --- CR-11: Expanded 2D Gaussian jitter & rare safe miss-click recovery ---
NO_MISS_KEYWORDS = ("confirm", "forfeit", "refuse", "cancel", "claim", "leave", "quit", "giveup")

def can_miss_click(label):
    low = str(label or "").lower()
    return not any(k in low for k in NO_MISS_KEYWORDS)

JITTER_FALLBACK_BOX = (
    ("pack", None, (160, 220)),
    ("team_slot", None, (110, 22)),
    ("mirror/kw_", "mirror/kw_pierce", (120, 200)),
    ("gift_slot", None, (220, 86)),
    ("reward_gift", None, (160, 160)),
    ("leftmost_gift", None, (160, 160)),
    ("refresh", "mirror/refresh_03", (150, 48)),
    ("claim", "mirror/claim_rewards", (180, 56)),
    ("refuse", "mirror/gift_refuse", (170, 52)),
    ("select", "mirror/gift_select", (170, 52)),
    ("skip", "mirror/skip_red", (170, 56)),
    ("confirm", "confirm", (170, 48)),
)

def should_jitter(label):
    if not label:
        return False
    if label in JITTER_BTNS:
        return True
    low = str(label).lower()
    return any(k in low for k in JITTER_KEYWORDS)

def _jitter_box(name):
    tpl = load_tpl(name)
    if tpl is not None:
        return tpl.shape[1], tpl.shape[0]
    low = str(name or "").lower()
    for kw, alias, box in JITTER_FALLBACK_BOX:
        if kw in low:
            if alias:
                atpl = load_tpl(alias)
                if atpl is not None:
                    return atpl.shape[1], atpl.shape[0]
            return box
    return None

def jitter_pt(name, cx, cy, rect, raw=False):
    box = _jitter_box(name)
    if box is None:
        return cx, cy
    tw, th = box
    sc = last_scale.get(name, 1.0)
    sx, sy = (sc, sc) if raw else (rect[2] / BASE[0], rect[3] / BASE[1])
    half_x, half_y = max(4.0, tw * sx * 0.48), max(3.0, th * sy * 0.46)
    # 2D Gaussian: ~85% within 76% core, ~15% near 76-98% edge
    sig_x, sig_y = half_x * 0.42, half_y * 0.42
    hist = last_clicks.setdefault(name, [])
    best, best_d = (cx, cy), -1
    for _ in range(15):
        dx = max(-half_x, min(half_x, random.gauss(0, sig_x)))
        dy = max(-half_y, min(half_y, random.gauss(0, sig_y)))
        nx, ny = int(round(cx + dx)), int(round(cy + dy))
        d = min(((nx - px) ** 2 + (ny - py) ** 2 for px, py in hist), default=10**9)
        if d > best_d:
            best, best_d = (nx, ny), d
        if d >= 64:
            break
    hist.append(best)
    if len(hist) > 20:
        hist.pop(0)
    return best

def click(x, y, times=1, delay=None, gap=None, label=None):
    with click_lock:
        if stop_ev.is_set():
            raise InterruptedError("Stopped")
        # CR-11: Rare (~3%) natural slight overshoot + micro-correction on non-destructive buttons
        if times == 1 and label and can_miss_click(label) and random.random() < 0.03:
            ox = int(x + random.choice((-1, 1)) * random.randint(14, 24))
            oy = int(y + random.choice((-1, 1)) * random.randint(10, 18))
            move_abs(ox, oy)
            sleep(random.uniform(0.25, 0.55))
        move_abs(x, y)
        sleep(random.uniform(0.08, 0.16))
        for i in range(times):
            if stop_ev.is_set():
                raise InterruptedError("Stopped")
            mouse_click()
            if i < times - 1:
                sleep(random.uniform(0.06, 0.22) if gap is None else gap)
    if delay is None:
        post = max(MIN_BTN_DELAY, human_delay(max(MIN_BTN_DELAY, cfg["delay"] * 0.65)))
    elif delay >= MIN_BTN_DELAY:
        post = max(delay, human_delay(delay))
    else:
        post = delay
    sleep(post)

def drag(x1, y1, x2, y2, dur=0.45, hold=0.35):
    with click_lock:
        if stop_ev.is_set():
            raise InterruptedError("Stopped")
        move_abs(x1, y1)
        sleep(random.uniform(0.06, 0.12))
        mouse_down()
        steps = max(10, int(dur / 0.02))
        dt = dur / steps
        for i in range(1, steps + 1):
            if stop_ev.is_set():
                mouse_up()
                raise InterruptedError("Stopped")
            t = i / steps
            move_abs(int(x1 + (x2 - x1) * t), int(y1 + (y2 - y1) * t))
            sleep(dt)
        sleep(hold)
        mouse_up()
    sleep(random.uniform(0.16, 0.28))

def tap_random(rect, clicks_range, d_range, log, tag, zone=None, stop_if=None):
    l, t, w, h = rect
    x0, x1, y0, y1 = zone if zone is not None else (0.15, 0.75, 0.15, 0.85)
    m = random.randint(1, 3)
    pts = [(l + random.randint(int(w * x0), int(w * x1)), t + random.randint(int(h * y0), int(h * y1))) for _ in range(m)]
    k = random.randint(*clicks_range)
    done = 0
    with click_lock:
        for i in range(k):
            if stop_ev.is_set():
                raise InterruptedError("Stopped")
            if stop_if and stop_if():
                break
            human_move(*pts[i % m])
            if stop_if and stop_if():
                break
            mouse_click()
            done += 1
            if i < k - 1:
                sleep(random.uniform(*d_range))
    log(f"{tag} x{done} ({m} pts)")

def wait_click(name, timeout=8, log=None, clicks=None):
    rect = get_rect()
    pt = wait_find(name, timeout, log=log) or fb_pt(name, rect)
    if not pt:
        raise TimeoutError(f"Timeout: {name} (best={last_score.get(name)})")
    if log and last_score.get(name, 1) < 0.72 and name in cfg["fallback"]:
        log(f"Fallback: {name}")
    if should_jitter(name):
        pt = jitter_pt(name, *pt, rect)
    if name == "drive":
        click(*pt, times=2 if clicks is None else clicks, gap=0.67, label=name)
    else:
        n = clicks if clicks is not None else (random.randint(1, 5) if "confirm" in name else 1)
        click(*pt, times=n, label=name)
