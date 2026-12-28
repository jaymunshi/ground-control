# Configuration

Ground Control reads environment variables. Set them as **user** variables (`setup.ps1` sets the first two for you), then restart Claude Code. The plugin's `.mcp.json` passes each one to the server.

| Variable | Default | Values | What it does |
|---|---|---|---|
| `LOCAL_SCREEN_PYTHON` | `python` | path to `python.exe` | The Python that runs the server. `setup.ps1` points it at `.venv`. |
| `LOCAL_SCREEN_MONITOR` | (empty) | `left`, `right`, `primary`, or `1`, `2`, ... | The work screen. **Required with more than one monitor.** Numbers count from the left. |
| `LOCAL_SCREEN_URL` | `http://127.0.0.1:8090` | URL | The OpenAI-compatible vision server. |
| `LOCAL_SCREEN_IDLE_S` | `2` | seconds | How long you must be idle before the agent borrows the real mouse or keyboard. It waits up to 20 s, then replies `WAITING`. |
| `LOCAL_SCREEN_TAKEOVER` | `off` | `off`, `work`, `any` | Also pause the agent when you move the mouse. `work`: on the work screen. `any`: on any screen. `off`: your activity only delays real-input steps (side-by-side). |
| `LOCAL_SCREEN_GHOST` | `1` | `0`, `1` | The orange ghost cursor that shows where the agent acts. Screen recorders see it; the agent's own screenshots do not. |
| `LOCAL_SCREEN_CONFIRM` | `off` | `off`, `all` | `all`: every action except `wait` needs your click on Allow. |
| `LOCAL_SCREEN_DRY_RUN` | `0` | `0`, `1` | `1`: actions are described, not done. Reading tools still work. |
| `LOCAL_SCREEN_ASK_SUBMIT` | `0` | `0`, `1` | Office VM only. `1`: saved jobs ask for Allow before Save or Submit on a web page. On your own PC they always ask, whatever this says. |
| `LOCAL_SCREEN_HUD` | `1` | `0`, `1` | The status strip at the top of the work screen. |
| `LOCAL_SCREEN_COOLDOWN` | `0` | seconds | A pause before each action. Use it to rest a laptop GPU during long runs. |
| `LOCAL_SCREEN_URL_TYPE_S` | `0` | seconds per character | Types URLs at human speed for demo videos. |

## Choosing the work screen

Screens are numbered from the left, then from the top. Ground Control does not use Windows' own numbering, because that order can change after sleep or hibernate.

- Two screens side by side: `left` or `right`.
- The screen with the taskbar clock: `primary`.
- Three or more: `1` is the leftmost.

To check which screen is which, run:
```
.venv\Scripts\python -c "import mss; [print(i+1, m) for i, m in enumerate(sorted(mss.MSS().monitors[1:], key=lambda m: (m['left'], m['top'])))]"
```

## Example: a recorded demo on the right screen

```
setx LOCAL_SCREEN_MONITOR right
setx LOCAL_SCREEN_URL_TYPE_S 0.08
setx LOCAL_SCREEN_COOLDOWN 2
```
Restart Claude Code after `setx`.
