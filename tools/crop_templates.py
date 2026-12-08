import argparse, os, sys
import cv2

BASE = (1532, 814)
OUT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "mirror")

def main():
    ap = argparse.ArgumentParser(description="Crop Mirror Dungeon templates at 1532x814")
    ap.add_argument("image", help="Path to source screenshot")
    ap.add_argument("name", help="Output template name (saved to assets/mirror/<name>.png)")
    ap.add_argument("--no-resize", action="store_true", help="Keep original size instead of resizing to 1532x814")
    args = ap.parse_args()

    im = cv2.imread(args.image)
    if im is None:
        sys.exit(f"Cannot read image: {args.image}")
    if not args.no_resize:
        im = cv2.resize(im, BASE, interpolation=cv2.INTER_AREA)

    x, y, w, h = cv2.selectROI(f"Crop {args.name} (ENTER/SPACE=save, ESC=cancel)", im, fromCenter=False, showCrosshair=True)
    cv2.destroyAllWindows()
    if w <= 0 or h <= 0:
        sys.exit("Cancelled")

    os.makedirs(OUT_DIR, exist_ok=True)
    out = os.path.join(OUT_DIR, f"{args.name}.png")
    cv2.imwrite(out, im[int(y):int(y + h), int(x):int(x + w)])
    print(f"Saved {out} ({int(w)}x{int(h)}) roi=({int(x)}, {int(y)}, {int(x+w)}, {int(y+h)})")

if __name__ == "__main__":
    main()
