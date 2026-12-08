# Compatibility facade re-exporting modular core/* package (CR-7)
import time
import mss

from core.state import (
    ASSETS_DIR, BASE, CFG_PATH, DEF_CFG, DIR, JITTER_BTNS, JITTER_KEYWORDS, LM_THR, P, R,
    STATE_PATH, TEAM_MARKS, U32, _hwnd, cfg, click_lock, last_clicks,
    last_scale, last_score, load_cfg, load_state, missing, on_state,
    save_json, scale_cache, stop_ev, tls, tpl_cache,
)
from core.capture import (
    TPL, _match_tpl, fb_pt, find, get_rect, grab, grab_raw, load_tpl, req,
    scan_screen_profile, screen_profile, wait_find,
)
from core.input import (
    FailSafeException, INPUT, KEYBDINPUT, MIN_BTN_DELAY, MOUSEINPUT, can_miss_click,
    click, drag, get_cursor_pos, human_delay, human_move, jitter_pt, mouse_click,
    mouse_down, mouse_hold_dur, mouse_up, move_abs, press_key, scroll, should_jitter,
    sleep, tap_random, wait_click,
)
from core.tasks import TASKS, charge, dismiss, find_diff_lv60, rand_worker, skip10, thread
from core.combat import _battle_entered, _team_list_geom, combat_loop, deploy_sinners, run_battle, select_team
from core.gui import main

if __name__ == "__main__":
    main()
