# Troubleshooting

| Message or symptom | Cause | What to do |
|---|---|---|
| `NOT DONE: 2 monitors and no work screen set` | More than one screen and no `LOCAL_SCREEN_MONITOR`. | `setx LOCAL_SCREEN_MONITOR right` (or `left`, `primary`, a number), then restart Claude Code. |
| `WAITING: this step needs the real mouse or keyboard` | No 0.7 s gap in your activity for 2 minutes, and the step has no direct route. | Nothing was done; it retries. Lower `LOCAL_SCREEN_IDLE_S` (for example `0.4`) if this happens often. |
| `NOT DONE: there is no window on the work screen` | Nothing open there for the agent. | It uses `open_app` or `browse`, or you move a window there. |
| `PAUSED: you moved the mouse on the work screen` | `LOCAL_SCREEN_TAKEOVER=work` is set and you used the mouse there. | Tell Claude to continue; it calls `resume` and you click **Allow**. |
| `STOPPED: the user pressed Ctrl+Alt+Q` | You stopped it. | Same as above when you want it to go on. |
| `NOT DONE: the user did not allow it to continue` | Deny, no click within 60 s, or no HUD/Tk available. | Ask again and click **Allow**. Check that Python's Tk works: `.venv\Scripts\python -m tkinter`. |
| `DENIED: the user did not click Allow` | Confirm mode is on (`LOCAL_SCREEN_CONFIRM=all`). | Click **Allow** in time, or set `LOCAL_SCREEN_CONFIRM=off`. |
| `REFUSED: ... looks like ordering, paying, sending or deleting` | A refused element name. | Do that step yourself. |
| `element [n] is now '...'` | The screen changed after the last list. | The agent calls `screen_look` again. This is the stale-click guard working. |
| `screen_find` or `describe` times out | The vision server is not running, or has no vision projector loaded. | Start `llama-server` with `--mmproj`. Check `http://127.0.0.1:8090/health`. |
| Clicks land a little off on a high-DPI screen | Mixed scaling between screens. | Use the same scaling (Settings > Display) on all screens. |
| The screens swapped after sleep | Windows renumbered them. | Nothing: Ground Control numbers screens by position, not by Windows' order. |
| `ImportError: DLL load failed while importing win32ui` | The Microsoft Visual C++ runtime is missing. | Run `setup.ps1` again, or install [vc_redist.x64.exe](https://aka.ms/vs/17/release/vc_redist.x64.exe). |
| No HUD strip | `LOCAL_SCREEN_HUD=0`, or Tk is not available. | The HUD starts with the first `screen_act`. Check `python -m tkinter`. |

Run the offline checks after any change:
```
.venv\Scripts\python tests\test_offline.py
```
