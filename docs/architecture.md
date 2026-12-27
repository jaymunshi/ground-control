# How it works

```
Claude Code (plans)  --MCP stdio-->  screen_server.py  --UI Automation-->  focused window on the work screen
                                          |    desk.py: agent window, direct actions, polite real input
                                          |    guard.py: pin, Ctrl+Alt+Q stop, confirm, HUD, ghost
                                          +--screenshot (work screen only)-->  local vision server (127.0.0.1)
```

## Two ways to see

1. **UI Automation first.** `screen_look` walks the agent window's UI Automation tree. It keeps elements that can be clicked or typed into (buttons, links, menu items, fields and so on), up to 120, and numbers them. No model call, about 0.2 s. `screen_text` reads a page's or document's full text through the TextPattern.
2. **Vision when needed.** `screen_find` and `describe` take a screenshot of the work screen and draw a numbered red box on each element. They send the image with the element list to the local model, which answers with a number. The model chooses from real elements, so it does not have to guess coordinates.

`click_xy` and `drag` use fractions of the work screen (0 to 1). They are for canvas content that UI Automation cannot see.

## Side by side: the agent window (`desk.py`)

The agent acts on **its window**, not on the focused window:
1. the window it last opened (`open_app`, `browse`) or chose (`switch`), if that window is still on the work screen;
2. else the focused window, if it is on the work screen;
3. else the topmost window on the work screen.

`desk.py` tries a UI Automation pattern first (Invoke, SelectionItem, Toggle, ExpandCollapse, Value, Scroll). If the control has none, `real_input()` waits for the user to be idle (`GetLastInputInfo`), focuses the agent window, does the step, and restores the user's foreground window and pointer position. New windows from `open_app` are moved to the work screen, and focus goes back to the user.

The ghost cursor (`guard.py`) glides to each target and pulses on a click. It is hidden for the moment the agent captures a screenshot.

## One action at a time

Each `screen_act` call:

1. **Gate** (`guard.py`): the work screen is pinned, the agent is not paused or stopped, and it has a window on the work screen. In confirm mode, it also waits for your click.
2. **Check the target:** it reads the list again and checks that element `n` still has the name Claude expects. If the element moved, it finds the one element with that name. Refused names are checked here.
3. **Act**: direct through UI Automation if possible, else real input (PyAutoGUI) at the element's centre, after a check that the point is on the work screen.
4. **Report:** it records where the pointer is (for the optional takeover), updates the HUD, and returns only what changed in the element list. It returns the full list only for a new window or page.

## Files

| File | What it holds |
|---|---|
| `server/screen_server.py` | The MCP server and its screen tools. |
| `server/guard.py` | The safety layer: work-screen pin, optional takeover, stop-key watcher, confirm dialog with injected-input block, HUD, ghost cursor. |
| `server/webguard.py` | The hard stop: no downloads from web pages, no opening of programs, scripts, archives or macro files. |
| `server/jobs.py` | Saved jobs (experimental): the job file, its blanks, and matching a recorded control to the screen. |
| `server/desk.py` | Side by side: the agent window, direct UI Automation actions, real input borrowed while the user is idle. |
| `.mcp.json` | How Claude Code starts the server, and which environment variables it passes. |
| `setup.ps1` | Creates the venv, installs packages, sets user variables. |
| `tests/test_offline.py` | Checks that need no screen, mouse or keyboard. |
| `tests/mcp_readonly.py` | Starts the server over stdio, lists the tools, calls `screen_look`. |
| `tests/live_check.py` | Live: HUD, confirm dialog (an injected click must be blocked), Ctrl+Alt+Q stop. A person must be there. |
| `tests/live_side_by_side.py` | Live: opens Calculator on the work screen and presses 7 x 6 = directly. The user can keep working. |

## Threads

- **Main thread:** MCP requests, one at a time.
- **`gc-stop`:** polls Ctrl+Alt+Q every 30 ms.
- **`gc-ui`:** a Tk loop for the HUD, the ghost cursor and the confirm dialog. The low-level hooks live here, because they need a thread that pumps window messages.
