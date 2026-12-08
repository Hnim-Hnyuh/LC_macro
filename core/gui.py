import os, threading, time, tkinter as tk
from core import state as st_mod
from core.state import ASSETS_DIR, CFG_PATH, cfg, load_state, save_json, stop_ev
from core.capture import get_rect
from core.input import FailSafeException
from core.tasks import TASKS, rand_worker
from core.combat import deploy_sinners, run_battle, select_team

def main():
    root = tk.Tk()
    root.title("Limbus Macro")
    root.geometry("320x400")
    root.attributes("-topmost", True)
    ctrls, vars_, en_vars, order, combat_win = [], {}, {}, [], [None]

    def log(msg):
        def _():
            txt.config(state="normal")
            txt.insert("end", f"[{time.strftime('%H:%M:%S')}] {msg}\n")
            lines = int(txt.index("end-1c").split(".")[0])
            if lines > 50:
                txt.delete("1.0", f"{lines - 49}.0")
            txt.see("end")
            txt.config(state="disabled")
        root.after(0, _)

    def set_busy(busy, st_text):
        root.after(0, lambda: ([w.config(state="disabled" if busy else "normal") for w in ctrls], st_lbl.config(text=st_text)))

    def sync_cfg():
        for k in order:
            try:
                nv = max(1, int(vars_[k].get()))
            except ValueError:
                nv = cfg["tasks"][k]["n"]
            cfg["tasks"][k] = {"en": bool(en_vars[k].get()), "n": nv}
        save_json(CFG_PATH, cfg, 2)

    def run_bg(fn, label):
        stop_ev.clear()
        done_ev = threading.Event()
        set_busy(True, label)
        def w():
            try:
                fn()
            except InterruptedError:
                log("Stopped")
            except FailSafeException:
                log("Failsafe triggered")
            except Exception as e:
                log(f"Error: {e}")
            finally:
                done_ev.set()
                st_mod.on_state()
                set_busy(False, "Idle")
        threading.Thread(target=rand_worker, args=(done_ev, log), daemon=True).start()
        threading.Thread(target=w, daemon=True).start()

    def start():
        sync_cfg()
        queue = [(k, cfg["tasks"][k]["n"]) for k in order if cfg["tasks"][k]["en"]]
        if not queue:
            return log("No task selected")
        def job():
            get_rect(focus=True)
            for k, n in queue:
                if stop_ev.is_set():
                    break
                root.after(0, lambda key=k: st_lbl.config(text=f"Running: {key}"))
                log(f"--- Start: {k} (x{n}) ---")
                TASKS[k](n, log)
            if not stop_ev.is_set():
                log("All tasks finished")
        run_bg(job, "Running...")

    def stop(*_):
        stop_ev.set()

    def open_combat():
        if combat_win[0] and combat_win[0].winfo_exists():
            return combat_win[0].lift()
        cw = combat_win[0] = tk.Toplevel(root)
        cw.title("Testing - combat")
        cw.attributes("-topmost", True)
        cw.resizable(False, False)
        cw.bind("<Escape>", stop)
        sel, tid_var = list(cfg["combat"].get("sinners", [])), tk.StringVar(value=str(cfg["combat"].get("team_id", 0)))
        imgs, sbtns = [], []

        def save_combat():
            try:
                t = max(0, min(39, int(tid_var.get())))
            except ValueError:
                t = 0
            cfg["combat"] = {"team_id": t, "sinners": list(sel)}
            save_json(CFG_PATH, cfg, 2)
            return t

        def refresh():
            for i, b in enumerate(sbtns):
                b.config(text=f"#{sel.index(i) + 1}", bg="#f0c040") if i in sel else b.config(text="", bg="SystemButtonFace")
            ord_lbl.config(text="Order: " + (" -> ".join(str(i + 1) for i in sel) if sel else "None"))

        tf = tk.Frame(cw); tf.pack(fill="x", padx=8, pady=6)
        tk.Label(tf, text="Team ID (0-39):").pack(side="left")
        tk.Spinbox(tf, from_=0, to=39, width=5, textvariable=tid_var, command=save_combat).pack(side="left", padx=4)
        tk.Button(tf, text="Select Team", command=lambda: run_bg(lambda: select_team(save_combat(), log), "Selecting team...")).pack(side="right")

        gf = tk.Frame(cw); gf.pack(padx=8, pady=4)
        for i in range(12):
            p = os.path.join(ASSETS_DIR, "sinners", f"s{i}.png")
            im = tk.PhotoImage(file=p) if os.path.exists(p) else None
            imgs.append(im)
            b = tk.Button(gf, image=im, text="" if im else f"S{i+1}", compound="top", width=58 if im else 6, height=74 if im else 3, command=lambda idx=i: (sel.remove(idx) if idx in sel else sel.append(idx), refresh(), save_combat()))
            b.grid(row=i // 6, column=i % 6, padx=2, pady=2)
            sbtns.append(b)
        cw._imgs = imgs

        of = tk.Frame(cw); of.pack(fill="x", padx=8, pady=2)
        ord_lbl = tk.Label(of, text="Order: None"); ord_lbl.pack(side="left")
        tk.Button(of, text="Clear", command=lambda: (sel.clear(), refresh(), save_combat())).pack(side="right")

        af = tk.Frame(cw); af.pack(fill="x", padx=8, pady=6)
        tk.Button(af, text="Run Team + Deploy", command=lambda: run_bg(lambda: (select_team(save_combat(), log) and deploy_sinners(list(sel), log)), "Combat setup...")).pack(side="left", fill="x", expand=True, padx=(0, 3))
        tk.Button(af, text="Deploy Only", command=lambda: run_bg(lambda: deploy_sinners(list(sel), log), "Deploying...")).pack(side="left", fill="x", expand=True, padx=3)
        tk.Button(af, text="Stop", command=stop).pack(side="right", padx=(3, 0))
        tk.Button(cw, text="Battle", command=lambda: run_bg(lambda: run_battle(save_combat(), list(sel), log), "Battle...")).pack(fill="x", padx=8, pady=(0, 6))
        refresh()

    def add_row(label, key, default, on_chg=None):
        order.append(key)
        tc = cfg["tasks"].setdefault(key, {"en": True, "n": default})
        f = tk.Frame(root); f.pack(fill="x", padx=6, pady=2)
        ev = tk.BooleanVar(value=tc.get("en", True))
        cb = tk.Checkbutton(f, text=label, variable=ev, command=sync_cfg); cb.pack(side="left")
        v = tk.StringVar(value=str(tc.get("n", default)))
        if on_chg:
            v.trace_add("write", lambda *_: on_chg())
        sp = tk.Spinbox(f, from_=1, to=99, width=5, textvariable=v, command=sync_cfg); sp.pack(side="right")
        ctrls.extend([cb, sp]); en_vars[key], vars_[key] = ev, v

    chg_lbl = tk.Label(root)
    st_mod.on_state = lambda: root.after(0, lambda: chg_lbl.config(text=f"charges today: {load_state()['charges']}/{vars_['charge'].get() or 0}"))
    add_row("Charge Enkephalin", "charge", 2, st_mod.on_state)
    add_row("EXP Skip Stage 10", "skip10", 1)
    add_row("Thread Skip Lv60", "thread", 3)

    bf = tk.Frame(root); bf.pack(fill="x", padx=6, pady=4)
    start_btn = tk.Button(bf, text="Start", command=start); start_btn.pack(side="left", fill="x", expand=True, padx=(0, 3))
    tk.Button(bf, text="Stop (Esc)", command=stop).pack(side="right", fill="x", expand=True, padx=(3, 0))
    ctrls.append(start_btn)
    tk.Button(root, text="Testing - combat", command=open_combat).pack(fill="x", padx=6, pady=(0, 4))
    from mirror.gui import open_window as open_mirror
    tk.Button(root, text="Mirror Dungeon", command=lambda: open_mirror(root, log, run_bg, stop)).pack(fill="x", padx=6, pady=(0, 4))
    st_lbl = tk.Label(root, text="Idle"); st_lbl.pack()
    chg_lbl.pack()
    txt = tk.Text(root, height=8, state="disabled"); txt.pack(fill="both", expand=True, padx=6, pady=4)
    st_mod.on_state()
    root.bind("<Escape>", stop)
    root.mainloop()
