import re
import cv2
import numpy as np
import limbus_macro as lm

_ENGINE = None
_TRIED = False

def _get_engine():
    global _ENGINE, _TRIED
    if not _TRIED:
        _TRIED = True
        try:
            from rapidocr_onnxruntime import RapidOCR
            _ENGINE = RapidOCR()
        except Exception:
            _ENGINE = None
    return _ENGINE

def is_available():
    return _get_engine() is not None

def read_lines(frame, roi=None, min_conf=0.55, enhance_dim=False):
    """Run lightweight CPU OCR on a grayscale/BGR BASE (1532x814) frame or ROI.
    Returns [(text, (bx, by), conf), ...] in BASE coordinates.
    """
    eng = _get_engine()
    if eng is None or frame is None or frame.size == 0:
        return []
    ox, oy = 0, 0
    g = frame
    if roi is not None:
        ox, oy = max(0, int(roi[0])), max(0, int(roi[1]))
        x2, y2 = min(frame.shape[1], int(roi[2])), min(frame.shape[0], int(roi[3]))
        if x2 <= ox or y2 <= oy:
            return []
        g = frame[oy:y2, ox:x2]
    if enhance_dim and g.ndim == 2 and float(g.max()) > 0 and float(g.max()) < 110:
        g = cv2.normalize(g, None, 0, 255, cv2.NORM_MINMAX)
    scale = 2.0 if g.shape[0] < 95 else 1.0
    if scale != 1.0:
        g = cv2.resize(g, (int(g.shape[1] * scale), int(g.shape[0] * scale)), interpolation=cv2.INTER_CUBIC)
    img = cv2.cvtColor(g, cv2.COLOR_GRAY2BGR) if g.ndim == 2 else g
    res, _ = eng(img)
    if not res:
        return []
    out = []
    for box, txt, conf in res:
        c = float(conf)
        if c < min_conf or not txt:
            continue
        xs = [p[0] for p in box]
        ys = [p[1] for p in box]
        bx = ox + int((sum(xs) / 4.0) / scale)
        by = oy + int((sum(ys) / 4.0) / scale)
        out.append((str(txt).strip(), (bx, by), c))
    return out

def find_text(frame, targets, roi=None, rect=None, min_conf=0.55, enhance_dim=False):
    """Find first OCR line containing any target substring (case-insensitive).
    Returns ((sx, sy), conf, text) in screen coordinates, or None.
    """
    if isinstance(targets, str):
        targets = (targets,)
    needles = [t.lower() for t in targets]
    rect = rect or (0, 0, lm.BASE[0], lm.BASE[1])
    best = None
    for txt, (bx, by), conf in read_lines(frame, roi=roi, min_conf=min_conf, enhance_dim=enhance_dim):
        low = txt.lower()
        if any(n in low for n in needles):
            if best is None or conf > best[1]:
                sx = rect[0] + int(bx * rect[2] / lm.BASE[0])
                sy = rect[1] + int(by * rect[3] / lm.BASE[1])
                best = ((sx, sy), conf, txt)
    return best

def read_refresh_count(frame, roi=(1180, 10, 1430, 95)):
    """Read remaining Theme Pack refreshes ('3/3' -> 3, '0/3' -> 0) via OCR."""
    for txt, _, _ in read_lines(frame, roi=roi, min_conf=0.45, enhance_dim=True):
        m = re.search(r"([0-3])\s*/\s*3", txt)
        if m:
            return int(m.group(1))
    return None
