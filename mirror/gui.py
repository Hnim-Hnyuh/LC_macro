import os, threading, tkinter as tk
import limbus_macro as lm
from mirror.cfg import ALL_KEYWORDS, READY_KEYWORDS, load_mcfg, save_mcfg
from mirror.runner import run_mirror

_win = [None]

def open_window(root, log, run_bg, stop, standalone=False):
    if _win[0] and _win[0].winfo_exists():
        return _win[0].lift()
    w = _win[0] = root if standalone else tk.Toplevel(root)
    w.title("Mirror Dungeon")
    w.attributes("-topmost", True)
    w.bind("<Escape>", stop)

    mcfg = load_mcfg()
    sel = list(mcfg.get("sinners", []))
    gslots = list(mcfg.get("gift_slots", [1, 3]))
    tid_v = tk.StringVar(value=str(mcfg.get("team_id", 0)))
    kw_v = tk.StringVar(value=mcfg.get("keyword", "Pierce"))
    fl_v = tk.StringVar(value=str(mcfg.get("floors_to_run", 3)))
    runs_v = tk.StringVar(value=str(mcfg.get("runs", 1)))
    unk_v = tk.StringVar(value=str(mcfg.get("unknown_timeout", 20)))
    dry_v = tk.BooleanVar(value=bool(mcfg.get("dry_run", False)))
    cur_v = tk.BooleanVar(value=bool(mcfg.get("start_from_current", False)))
    chg_v = tk.BooleanVar(value=bool(mcfg.get("auto_charge_before_claim", False)))
    shop_v = tk.BooleanVar(value=bool(mcfg.get("shop_auto_buy", False)))
    dbg_v = tk.BooleanVar(value=bool(mcfg.get("save_debug_png", True)))
    ea_p = tk.BooleanVar(value=bool(mcfg["enhance_all"].get("plus", False)))
    ea_p2 = tk.BooleanVar(value=bool(mcfg["enhance_all"].get("plus2", False)))
    g_vars = [tk.BooleanVar(value=bool(g)) for g in mcfg["graces"]]
    f_vars = [(tk.StringVar(value=f["pack"]), tk.StringVar(value=f["mode"])) for f in mcfg["floors"]]

    ctrls, imgs, sbtns, kw_btns, gs_btns, g_frames = [], [], [], {}, [], []

    def _int(v, lo, hi, fb):
        try:
            return max(lo, min(hi, int(v.get())))
        except ValueError:
            return fb

    def persist():
        mcfg["team_id"] = _int(tid_v, 0, 39, 0)
        mcfg["sinners"] = list(sel)
        mcfg["enhance_all"] = {"plus": bool(ea_p.get()), "plus2": bool(ea_p2.get())}
        mcfg["graces"] = [bool(v.get()) for v in g_vars]
        mcfg["keyword"] = kw_v.get()
        mcfg["gift_slots"] = list(gslots)
        mcfg["floors"] = [{"pack": p.get().strip(), "mode": m.get()} for p, m in f_vars]
        mcfg["floors_to_run"] = _int(fl_v, 1, 3, 3)
        mcfg["runs"] = _int(runs_v, 1, 99, 1)
        mcfg["unknown_timeout"] = _int(unk_v, 5, 120, 20)
        mcfg["dry_run"] = bool(dry_v.get())
        mcfg["start_from_current"] = bool(cur_v.get())
        mcfg["auto_charge_before_claim"] = bool(chg_v.get())
        mcfg["shop_auto_buy"] = bool(shop_v.get())
        mcfg["save_debug_png"] = bool(dbg_v.get())
        save_mcfg(mcfg)
        return mcfg

    def set_busy(busy, st_txt=""):
        def _():
            for c in ctrls:
                try:
                    c.config(state="disabled" if busy else "normal")
                except tk.TclError:
                    pass
            if st_txt:
                st_lbl.config(text=st_txt)
        w.after(0, _)

    def launch(fn, label):
        persist()
        def wrapped():
            set_busy(True, label)
            try:
                fn()
            finally:
                set_busy(False, "Idle")
        run_bg(wrapped, label)

    # --- Top: Team + 12 Sinners ---
    tf = tk.Frame(w); tf.pack(fill="x", padx=6, pady=3)
    tk.Label(tf, text="Team ID (0-39):").pack(side="left")
    sp_t = tk.Spinbox(tf, from_=0, to=39, width=4, textvariable=tid_v, command=persist); sp_t.pack(side="left", padx=4)
    b_st = tk.Button(tf, text="Select Team", command=lambda: launch(lambda: lm.select_team(persist()["team_id"], log), "Select team"))
    b_st.pack(side="right")
    ctrls.extend([sp_t, b_st])

    gf = tk.Frame(w); gf.pack(padx=6, pady=2)
    def ref_s():
        for i, b in enumerate(sbtns):
            b.config(text=f"#{sel.index(i)+1}", bg="#f0c040") if i in sel else b.config(text="", bg="SystemButtonFace")
        ord_lbl.config(text="Order: " + ("->".join(str(i+1) for i in sel) if sel else "None"))
    for i in range(12):
        p = os.path.join(lm.ASSETS_DIR, "sinners", f"s{i}.png")
        im = tk.PhotoImage(file=p) if os.path.exists(p) else None
        imgs.append(im)
        b = tk.Button(gf, image=im, text="" if im else f"S{i+1}", compound="top", width=54 if im else 5, height=68 if im else 2,
                      command=lambda idx=i: (sel.remove(idx) if idx in sel else sel.append(idx), ref_s(), persist()))
        b.grid(row=i // 6, column=i % 6, padx=1, pady=1)
        sbtns.append(b); ctrls.append(b)
    w._imgs = imgs

    of = tk.Frame(w); of.pack(fill="x", padx=6)
    ord_lbl = tk.Label(of, text="Order: None"); ord_lbl.pack(side="left")
    b_clr = tk.Button(of, text="Clear", command=lambda: (sel.clear(), ref_s(), persist())); b_clr.pack(side="right")
    ctrls.append(b_clr)

    # --- Grace Panel (2x5: 1 centered checkbox per grace + global Enhance All +/++) ---
    grf = tk.LabelFrame(w, text="Grace of Stars (5/row)"); grf.pack(fill="x", padx=6, pady=3)
    def ref_g():
        for i, v in enumerate(g_vars):
            g_frames[i].config(bg="#2ecc71" if v.get() else "SystemButtonFace")
    for i in range(10):
        cell = tk.Frame(grf, bd=1, relief="groove", width=56, height=42); cell.grid(row=i // 5, column=i % 5, padx=3, pady=2)
        cb = tk.Checkbutton(cell, variable=g_vars[i], command=lambda: (ref_g(), persist()))
        cb.pack(anchor="center")
        tk.Label(cell, text=f"Grace {i+1}", font=("Arial", 8)).pack()
        g_frames.append(cell); ctrls.append(cb)
    eaf = tk.Frame(grf); eaf.grid(row=0, column=5, rowspan=2, padx=6)
    tk.Label(eaf, text="Enhance\nAll", font=("Arial", 8, "bold")).pack()
    ce1 = tk.Checkbutton(eaf, text="+", variable=ea_p, command=persist); ce1.pack()
    ce2 = tk.Checkbutton(eaf, text="++", variable=ea_p2, command=persist); ce2.pack()
    ctrls.extend([ce1, ce2])

    # --- Start Gift Panel (10 keywords + 3 slots, pick 2) ---
    sgf = tk.LabelFrame(w, text="Start E.G.O Gift"); sgf.pack(fill="x", padx=6, pady=3)
    def ref_kw():
        cur = kw_v.get()
        for k, b in kw_btns.items():
            b.config(bg="#2ecc71" if k == cur else "SystemButtonFace")
    kf = tk.Frame(sgf); kf.pack()
    for i, kw in enumerate(ALL_KEYWORDS):
        lbl = kw if kw in READY_KEYWORDS else f"{kw}\n(chua cai dat)"
        b = tk.Button(kf, text=lbl, width=11, font=("Arial", 7),
                      command=lambda k=kw: (kw_v.set(k), ref_kw(), persist()))
        b.grid(row=i // 5, column=i % 5, padx=1, pady=1)
        kw_btns[kw] = b; ctrls.append(b)
    sf = tk.Frame(sgf); sf.pack(fill="x", pady=2)
    tk.Label(sf, text="Gift slots (pick 2):").pack(side="left")
    def ref_gs():
        for i, b in enumerate(gs_btns, 1):
            if i in gslots:
                b.config(text=f"Slot {i} (#{gslots.index(i)+1})", bg="#2ecc71")
            else:
                b.config(text=f"Slot {i}", bg="SystemButtonFace")
    def tog_gs(idx):
        if idx in gslots:
            gslots.remove(idx)
        elif len(gslots) < 2:
            gslots.append(idx)
        else:
            gslots.pop(0); gslots.append(idx)
        ref_gs(); persist()
    for i in (1, 2, 3):
        b = tk.Button(sf, text=f"Slot {i}", width=10, command=lambda idx=i: tog_gs(idx))
        b.pack(side="left", padx=3)
        gs_btns.append(b); ctrls.append(b)

    # --- Floor & Options Panel ---
    flf = tk.LabelFrame(w, text="Floors & Options"); flf.pack(fill="x", padx=6, pady=3)
    for fi in range(3):
        rf = tk.Frame(flf); rf.pack(fill="x", padx=4, pady=1)
        tk.Label(rf, text=f"F{fi+1} pack:").pack(side="left")
        e = tk.Entry(rf, textvariable=f_vars[fi][0], width=18); e.pack(side="left", padx=3)
        om = tk.OptionMenu(rf, f_vars[fi][1], "normal", "keep", "hard", command=lambda *_: persist()); om.pack(side="right")
        ctrls.extend([e, om])
    opt1 = tk.Frame(flf); opt1.pack(fill="x", padx=4, pady=2)
    for lbl, v, lo, hi in (("Floors:", fl_v, 1, 3), ("Runs N:", runs_v, 1, 99), ("Unk(s):", unk_v, 5, 120)):
        tk.Label(opt1, text=lbl).pack(side="left")
        sp = tk.Spinbox(opt1, from_=lo, to=hi, width=4, textvariable=v, command=persist); sp.pack(side="left", padx=(2, 6))
        ctrls.append(sp)
    opt2 = tk.Frame(flf); opt2.pack(fill="x", padx=4)
    for lbl, v in (("Dry-run", dry_v), ("Resume current", cur_v), ("Auto charge", chg_v), ("Shop buy", shop_v), ("Debug PNG", dbg_v)):
        cb = tk.Checkbutton(opt2, text=lbl, variable=v, command=persist); cb.pack(side="left")
        ctrls.append(cb)

    # --- Action Buttons ---
    bf1 = tk.Frame(w); bf1.pack(fill="x", padx=6, pady=3)
    b_run = tk.Button(bf1, text="Run Mirror Dungeon", bg="#4caf50", fg="white",
                      command=lambda: launch(lambda: run_mirror(persist(), log, lambda s: w.after(0, lambda: st_lbl.config(text=s))), "Mirror Dungeon"))
    b_run.pack(side="left", fill="x", expand=True, padx=(0, 3))
    tk.Button(bf1, text="Stop (Esc)", command=stop).pack(side="right", padx=(3, 0))
    ctrls.append(b_run)

    bf2 = tk.Frame(w); bf2.pack(fill="x", padx=6, pady=(0, 4))
    b_td = tk.Button(bf2, text="Run Team + Deploy", command=lambda: launch(lambda: (lm.select_team(persist()["team_id"], log) and lm.deploy_sinners(list(sel), log)), "Team+Deploy"))
    b_dp = tk.Button(bf2, text="Deploy Only", command=lambda: launch(lambda: lm.deploy_sinners(list(sel), log), "Deploy"))
    b_bt = tk.Button(bf2, text="Battle", command=lambda: launch(lambda: lm.run_battle(persist()["team_id"], list(sel), log), "Battle"))
    for b in (b_td, b_dp, b_bt):
        b.pack(side="left", fill="x", expand=True, padx=2); ctrls.append(b)

    st_lbl = tk.Label(w, text="Idle"); st_lbl.pack()
    ref_s(); ref_g(); ref_kw(); ref_gs()
    return w
