"""LIVE check on the work screen (moves the mouse once). A person must be there.
1. HUD strip appears.  2. Confirm dialog opens; a synthetic click on Allow must be blocked.
3. The person clicks Allow.  4. The person presses Ctrl+Alt+Q -> STOPPED."""
import os, sys, threading, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "server"))
os.environ.setdefault("LOCAL_SCREEN_MONITOR", "right")
import pyautogui
import guard

def log(msg):
    print(time.strftime("%H:%M:%S"), msg, flush=True)

guard.start()
log(f"HUD up: {guard._ui_ok}; work screen {guard.work_monitor()['left']},{guard.work_monitor()['top']}")
guard.hud_update("LIVE TEST: wait for the dialog")
time.sleep(2)
res = {}
t = threading.Thread(target=lambda: res.update(ok=guard.confirm("LIVE TEST. First Ground Control tries to click Allow by itself: that must fail. Then YOU click Allow.", res)))
t.start()
for _ in range(50):
    if "allow_xy" in res:
        break
    time.sleep(0.1)
xy = res.get("allow_xy")
log(f"dialog open, Allow at {xy}")
before = dict(guard._blocked)
if xy and guard.inside(guard.work_monitor(), *xy):
    pyautogui.click(*xy)
    time.sleep(1.0)
    blocked = guard._blocked["mouse"] - before["mouse"]
    log(f"synthetic click sent: blocked events = {blocked}; dialog still open = {t.is_alive()}")
    print("RESULT synthetic-click-blocked:", "PASS" if blocked >= 1 and t.is_alive() else "FAIL", flush=True)
else:
    print("RESULT synthetic-click-blocked: SKIPPED (Allow not on the work screen)", flush=True)
log("waiting up to 60 s for a REAL click on Allow")
t.join(70)
print("RESULT physical-allow:", "PASS" if res.get("ok") else "FAIL (denied or timed out)", flush=True)
guard.hud_update("LIVE TEST: now press Ctrl+Alt+Q")
log("waiting up to 45 s for Ctrl+Alt+Q")
for _ in range(450):
    if guard.CONTROL.stopped():
        break
    time.sleep(0.1)
print("RESULT stop-key:", "PASS" if guard.CONTROL.stopped() else "FAIL (no Ctrl+Alt+Q seen)", flush=True)
time.sleep(3)
