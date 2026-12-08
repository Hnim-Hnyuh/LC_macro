import argparse, threading, time, tkinter as tk
import limbus_macro as lm
from mirror.cfg import load_mcfg, save_mcfg
from mirror.gui import open_window
from mirror.runner import run_mirror

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--headless", action="store_true")
    args = ap.parse_args()

    if args.headless:
        c = load_mcfg()
        if args.dry_run:
            c["dry_run"] = True
        lm.stop_ev.clear()
        run_mirror(c, gui_log=print)
        return

    if args.dry_run:
        c = load_mcfg()
        c["dry_run"] = True
        save_mcfg(c)

    root = tk.Tk()
    def log(msg):
        def _():
            txt.config(state="normal")
            txt.insert("end", f"{msg}\n")
            lines = int(txt.index("end-1c").split(".")[0])
            if lines > 80:
                txt.delete("1.0", f"{lines - 79}.0")
            txt.see("end")
            txt.config(state="disabled")
        root.after(0, _)

    def stop(*_):
        lm.stop_ev.set()

    def run_bg(fn, label):
        lm.stop_ev.clear()
        def w():
            try:
                fn()
            except InterruptedError:
                log("Stopped")
            except lm.FailSafeException:
                log("Failsafe triggered")
            except Exception as e:
                log(f"Error: {e}")
        threading.Thread(target=w, daemon=True).start()

    open_window(root, log, run_bg, stop, standalone=True)
    txt = tk.Text(root, height=8, state="disabled")
    txt.pack(fill="both", expand=True, padx=6, pady=(0, 6))
    root.mainloop()

if __name__ == "__main__":
    main()
