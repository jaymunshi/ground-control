# Changelog

## 0.7.0 (2026-12-30): Linux preview

- **Linux, X11 desktops only (preview):** the same tools, stop key, Allow dialog and refusals. Set up with `sh setup.sh`; see [docs/linux.md](docs/linux.md). In a Wayland session every tool refuses and says why.
- Not on Linux yet: saved jobs, the control panel, voice and the office VM.
- **Fix, safety, also on Windows:** some refused key combinations got through when written another way, such as `del` for `delete` or `shift+ctrl+delete` for `ctrl+shift+delete`. All spellings now count as the same keys.
- If the stop key can no longer be read, the agent stops.
- The Windows code moved into its own files (`host_win.py`, `guard_win.py`). It is meant to behave as before.

## 0.6.2 (2026-12-28): the office VM works without you

- In the office VM, saved jobs no longer ask for **Allow** before Save or Submit on a web page. Set `ask_submit` to `1` there to be asked again. On your own PC they still ask every time.
- Buying, sending, deleting, downloads and opening programs are still refused in both places.
- Office VM: the watchdog now also notices a server that is frozen with its port still open, and restarts the VM if Windows cannot end it. This happened once in testing; the cause is not known. A frozen server now writes where it stood to `%TEMP%\ground-control-freeze.txt`.
- Fix: a Windows notification that holds the keyboard or covers the spot to click no longer blocks the agent. It is moved to the Notification Center with its own button; nothing in it is accepted.
- Fix: a job that ran for many rows left one browser window open per row. Each row's window is now closed once the next row is done and checked; the last one stays open. Windows the job did not open, and windows with more than one tab, are never closed.
- Fix: in LibreOffice, a click on a radio button or check box with a short name (such as "All" in PDF Options) said DONE but changed nothing. The circle or box itself is now clicked.
- After a real mouse click on a radio button or check box, its state is read back. If it did not change, the reply is NOT DONE.
- Fix, office VM: a new folder in File Explorer kept the name "New folder", because the naming box closed before the name was typed. On your own PC this can still happen when you are using another window: the keyboard goes back to you after each step. The reply is then NOT DONE.
- Only one window capture runs at a time. The control panel keeps settings it does not show.

## 0.6.1 (2026-12-28): download links, and no false "done"

- The hard stop now also refuses addresses that ask for a file without ending in one, such as `?file=setup.exe`, `?export=download`, GitHub source archives and `ftp://`.
- An address that gives no sign of a file can still start a download. The agent then stops, does not open the file and tells you, as before.
- Fix: text typed into a LibreOffice dialog, such as a chart title, was reported as done but lost. It is now typed like a person would and read back; if the field does not hold the text, the reply is NOT DONE.
- Fix: before a real mouse click, Ground Control checks that no other window covers the spot. It brings the right window up, or does not click and says which window is in the way.
- Fix: in the office VM, `switch` puts the window in front and checks it. On your own PC it says when the window may still be behind another one.
- Tests: `live_office` (office VM only).

## 0.6.0 (2026-12-27): saved jobs (experimental)

- **Saved jobs:** `job_record`, `job_save`, `job_list` and `job_run`. Do a job once with the agent, then replay it with new values and no model call (`server/jobs.py`).
- `job_run(rows=[...])` runs a job once per row, for example a spreadsheet into a web form. It checks each row and stops at the first that fails.
- Web drop-down lists open and choose directly, without your mouse.
- A replay finds each control by name and type, waits for it, and stops when the screen is not as recorded. It never guesses.
- Every step goes through the same checks as `screen_act`. With confirm on, one Allow covers the whole job; Save or Submit on a web page asks every time.
- A replay never unticks a check box that already has the wanted tick.
- Tests: `test_jobs` (offline), `live_jobs` (Calculator) and `live_jobs_web` (a web form).
- Passwords are never saved. Other typed text is saved as plain text in `%APPDATA%\ground-control\jobs`.

## 0.5.2 (2026-12-27): no downloads, no programs

- **Hard stop:** Ground Control refuses to download files from web pages, and to open programs, scripts, archives and macro files. No setting or Allow click turns it off (`server/webguard.py`, docs/safety.md).
- If a page starts a download anyway, the agent stops and tells you.
- Fix: File Explorer could open a program by double-click or Enter. It now checks the real file, even when Windows hides the extension.
- Fix: an action could fail when any window closed at the same moment.
- Fix: the first web page after Edge was closed could show only the toolbar, not the page.
- Fix: a tooltip or key hint could be taken for a dialog, so the agent lost sight of the app.
- Fix: small app windows (Calculator on a 100% scale display) were taken for pop-ups and not used.
- Tests: `test_webguard` (offline) and `live_webguard` (dummy files in a real browser and File Explorer).

## 0.5.1 (2026-12-27): fresh-install fixes

Found by installing 0.5.0 from GitHub on a clean Windows 11 machine.
- **Setup installs Microsoft's Visual C++ runtime when it is missing.** Without it (`mfc140u.dll`) the server could not start, and setup still said "Done".
- Setup stops with a clear message when the packages do not install or load, and when `python` is only the Microsoft Store shortcut.
- README: full install steps, including the download; the local vision model is marked optional.

## 0.5.0 (2026-12-27): office VM, OCR, use cases

- **Office VM:** scripts to build a Hyper-V Windows machine for the agent (`vm/`), and a task runner with checkpoints, file transfer, checkers and screen recording (`colleague/`).
- **OCR:** `screen_text(ocr=true)` reads text inside pictures with Windows' own OCR.
- **`screen_shot`:** a picture of the agent's window for Claude. Off by default on your PC (`share_screenshots`), on in the office VM.
- **Use cases with checkers:** expenses, real receipts (CORD v2, CC BY 4.0), a company research note, and Defuse It, a bomb-defusal game.
- **Fixes:** the plugin finds its own Python on first run; keys go only to a window whose focus was verified; windows with the same title can be told apart; spreadsheet tabs; large file downloads from the VM.

## 0.4.0 (2026-12-25): control panel, rules, Glimmer, voice

- **Control panel** (`server/panel.py`, Start menu or `/ground-control:panel`): every setting in one window, with Show numbers for the work screen and Test buttons for the servers.
- **Live settings file** (`server/gcconfig.py`, `%APPDATA%\ground-control\settings.json`): read on change, no restart. Environment variables still win; `.mcp.json` now passes them empty. `setup.ps1` moves old ones into the file.
- **Rules first:** new `screen_do` tool runs plain one-step requests with no model call; `screen_find` skips the vision model for a single exact name match (`server/rules.py`).
- **Glimmer planner:** `colleague --brain glimmer`; the default planner comes from the panel.
- **Voice:** push-to-talk with whisper.cpp on one CPU thread, pasted where your cursor is, never Enter, never a confirmation (`server/voice.py`).
- Tests: `test_rules`, `test_config` (precedence, panel), `test_voice` (synthesized speech, word for word), `mcp_screen_do` (dry run over stdio).

## 0.3.0 (2026-12-22): side by side

- **The agent works on its own window**, which need not be in focus, so you can keep using the PC. New `server/desk.py`.
- **Direct actions** through UI Automation: click (Invoke, SelectionItem, Toggle, ExpandCollapse), double-click to open list items (Invoke), set a field (ValuePattern), scroll (ScrollPattern). Your mouse, keyboard, focus and clipboard are not used. Replies say `direct` or `real mouse/keyboard`.
- **Real input waits for you:** keys, drags, `click_xy` and controls with no direct action wait until you have been idle for 2 s (`LOCAL_SCREEN_IDLE_S`). Then they give your focus and pointer back. `WAITING` if you stay busy.
- `type` takes `n` (and `expect_name`) to fill a field directly.
- `open_app` gives focus back to you. `switch` no longer takes focus. Unknown apps are no longer searched in Start.
- **Ghost cursor** on the work screen (`LOCAL_SCREEN_GHOST`).
- **Your mouse and typing never stop it.** `LOCAL_SCREEN_TAKEOVER` now defaults to `off`. Real-input steps take a 0.7 s gap in your activity and look for one for up to 2 minutes.
- **Stop key is now Ctrl+Alt+Q** (was Esc Esc, which you press in other apps while working side by side). The agent cannot send it.
- Live test `tests/live_side_by_side.py`: Calculator 7 x 6 = 42, all four presses direct.
- Fix: the confirm dialog's input hooks failed on 64-bit Python (module handle declared as `int`), so every confirm was denied.

## 0.2.0 (2026-12-22)

**Safety, outside the model** (new `server/guard.py`):
- **Work screen is required** when more than one monitor is connected. `LOCAL_SCREEN_MONITOR` now also takes `left`, `right` and `primary`. Before, with no setting, the agent followed the focused window to any screen.
- Elements whose centre is on another screen are no longer listed. Every click and drag point is checked against the work screen just before it happens, and `x = 1` or `y = 1` stay on it. `scroll` parks the pointer on the work screen first. The Start-search fallback in `open_app` runs only from the work screen.
- **Takeover:** moving the mouse on the work screen pauses the agent (`LOCAL_SCREEN_TAKEOVER`).
- **Esc Esc stop**, which also aborts a drag in progress.
- **Physical confirm** for `resume`, and optionally for every action (`LOCAL_SCREEN_CONFIRM=all`). Injected clicks and keys are dropped while the dialog is open.
- **HUD** status strip on the work screen, hidden from capture, click-through (`LOCAL_SCREEN_HUD`).
- **Dry-run mode** (`LOCAL_SCREEN_DRY_RUN=1`).

**Other changes:**
- New `resume` action.
- `setup.ps1 -Monitor` takes `left` / `right` / `primary`, and warns when several screens are found and none is set.
- `.mcp.json` passes all settings through to the server.
- Documentation: `docs/configuration.md`, `docs/safety.md`, `docs/architecture.md`, `docs/troubleshooting.md`.
- Tests: `tests/test_offline.py`, `tests/mcp_readonly.py`.

## 0.1.x (2026-12-20 to 12-21)

- `screen_look`, `screen_text`, `screen_find`, `screen_act`, using Windows UI Automation and a local vision model.
- Refused purchase, send and delete clicks; refused close, lock and run keys.
- `browse`, `switch`, `drag`, launch-by-program, screens numbered by position, demo URL typing, cooldown.
