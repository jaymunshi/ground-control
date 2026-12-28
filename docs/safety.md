# Safety

Ground Control acts on your real desktop with your real accounts. Its safety checks run in the MCP server, outside the model. A prompt, a web page or a tool argument cannot turn them off. Claude Code also asks before each tool call unless you allow the tool.

## 1. One work screen

- With more than one monitor, `LOCAL_SCREEN_MONITOR` is required. Without it, every tool replies `NOT DONE` and nothing is read.
- Screenshots capture the work screen only.
- `screen_look`, `screen_text` and `screen_find` read only the agent's window, and only while its centre is on the work screen.
- Elements whose centre is on another screen are not listed, so they cannot be clicked.
- Every click, `click_xy`, and drag point is checked again just before the action. A point off the work screen is refused.
- A real-mouse `scroll` first moves the pointer onto the agent window, because the mouse wheel acts wherever the pointer is.
- New windows from `open_app` and `browse` are moved to the work screen. Windows that already exist are never moved.
- `switch` lists and chooses only windows on the work screen, without taking focus.

## 2. Side by side, takeover and stop

The agent works on its own window on the work screen: the one it opened or switched to. That window does not need focus.

| What the agent does | How |
|---|---|
| Click a button, link, menu item; select a list item or tab; tick a box; open or close a drop-down | **Direct**, through UI Automation (Invoke, SelectionItem, Toggle, ExpandCollapse). Your mouse does not move. |
| Set a field's text (single line) | **Direct** (ValuePattern). It **replaces** the field's text. Your keyboard and clipboard are not used. |
| Scroll | **Direct** (ScrollPattern) where the window allows. |
| Keys, `click_xy`, `drag`, multi-line or TAB text, controls with no direct action | **Real input.** It waits for a short gap in your activity (`LOCAL_SCREEN_IDLE_S`, 0.7 s). Then it focuses its window, does the one step, and puts your focus and pointer back. If there is no gap for 2 minutes, it replies `WAITING` and does nothing. |

| You do | The agent |
|---|---|
| Press **Ctrl+Alt+Q** | **Stops.** A drag in progress lets go at once. The next action replies `STOPPED`. |
| Use your mouse and keyboard normally | **Keeps working.** Direct actions do not use them; real-input steps fit into a short gap. |
| Move the mouse to a screen corner | The current real mouse movement aborts (PyAutoGUI fail-safe). |
| Move the mouse on the work screen, with `LOCAL_SCREEN_TAKEOVER=work` | **Pauses.** The next action replies `PAUSED`. Off by default, so you can work side by side. |

Your keystrokes can still land in the agent's window if you type during the short moment of a real-input step. The idle wait makes this rare, and the reply says which steps used real input.

## 3. Physical confirm

Resuming after `PAUSED` or `STOPPED` needs you. With `LOCAL_SCREEN_CONFIRM=all`, every action does too.

1. The agent calls `screen_act(action="resume")`.
2. A dialog opens in the middle of the work screen.
3. Click **Allow** with your mouse. **Deny**, or no click within 60 s, means no.

While the dialog is open, Ground Control installs low-level mouse and keyboard hooks. They drop every **injected** click and key, which is how PyAutoGUI and other automation tools send input. So the agent, or any other program sending synthetic input, cannot click Allow. If the hooks cannot be installed, the answer is no.

The dialog and the HUD are hidden from screen capture (`WDA_EXCLUDEFROMCAPTURE`), so the vision model never sees them.

## 4. Things it refuses

- **Clicks** on elements named like checkout, place order, pay now, buy now, submit or confirm order, complete purchase, send, delete, remove account, payment method, add card, change address and add tip.
- **`click_xy` and `drag`** while the window title contains checkout or payment.
- **Keys:** Alt+F4, Ctrl+W, Ctrl+Q, Win+L, Win+R, Win+X, Delete, Shift+Delete, Ctrl+Shift+Delete, Ctrl+Alt+Delete, Ctrl+Enter and Alt+S (send in mail apps).
- **`type`** when no text field has focus.
- **`click`** when the element at that number is no longer the one Claude saw (`expect_name` check). This prevents a click on a stale list.

The agent fills a cart; you place the order.

## 5. Hard stop: no downloads, no programs

This is not a setting. No click on Allow, prompt or web page can turn it off.

- **Browser** (Edge, Chrome, Firefox, Brave, Opera, Vivaldi): refuses links and typed addresses that point to a program, archive or Office file, controls named like "Download", "Save link as", "Keep anyway" or "Open file", every button except Cancel in the browser's Save dialog, and Ctrl+S, Ctrl+J, Ctrl+P and Ctrl+O. PDFs, pictures and text still open for reading.
- **A page can hide a download behind any button.** If a file appears in your Downloads folder within 5 seconds of a browser step, the agent stops and tells you. It does not open or delete the file. If you download something yourself in those seconds, it stops too: resume it.
- **Files:** never opens programs, scripts, shortcuts, disk images, archives or macro files (`.xlsm`, `.docm` and others). In File Explorer it checks the real file, because Windows can show `setup.exe` as just `setup`.

What it cannot see: a file saved to a folder other than Downloads, or a control with an unusual name in a language other than English. The office VM's `run_script` tool runs code by design and is not covered; it exists only inside the VM.

## 6. Saved jobs (experimental)

- A replay runs through the same gate, refusals, stop key and hard stop as every other action. It holds steps, never code.
- With `LOCAL_SCREEN_CONFIRM=all`, one **Allow** covers the whole job and shows its steps first. Without it, a replay starts without asking.
- On your own PC, a replay's click on a web page button that starts with Save, Submit, Update, Create, Add, Post, Publish, Apply, Confirm, Approve, Import, Merge or Convert asks for a real click every time, whatever the setting. Buttons with other names ("OK", "Next"), other languages and desktop apps are not covered.
- In the office VM (`LOCAL_SCREEN_WORKBENCH=1`) a replay does not ask before those buttons, because nobody sits at that PC. The VM protects your PC, not the website: wrong data in a job really reaches the site. Each row is checked only after it is submitted. Set `ask_submit` to `1` in the VM's `settings.json`, or `LOCAL_SCREEN_ASK_SUBMIT=1`, to be asked. Buying, sending, deleting, downloads and programs stay refused in both places.
- When a job runs for many rows, it closes the browser windows its own earlier rows opened, once the next row is done and checked. It never closes a window it did not open, or one with more than one tab.
- The job file is plain text on your PC and holds what was typed, except in password fields.

## 7. Privacy

- `screen_shot` can send a picture of the agent's window to Claude. It is off unless you set `share_screenshots` to `1` in `settings.json`. In the office VM (`LOCAL_SCREEN_WORKBENCH=1`) it is on.
- All other screenshots go only to `LOCAL_SCREEN_URL`, your own vision server. Use a server on `127.0.0.1` to keep them on the PC.
- Claude receives element names, window titles and page text from the work screen. Keep private windows on another screen.
- `type` pastes through the clipboard, then puts your previous clipboard text back.

## Limits

- The text lists are word-based. A purchase button with an unusual name ("Proceed") is not caught by name. Use `LOCAL_SCREEN_CONFIRM=all` on shopping sites.
- Ctrl+Alt+Q is the fastest stop. It acts between steps and inside a drag. The agent cannot send it (refused key).
- Direct actions depend on the app. Most Windows and Office controls support them. In web pages, buttons, links and fields mostly do; custom widgets may need the real mouse.
- The injected-input block depends on Windows marking synthetic input. Remote-desktop and some accessibility tools also send injected input, so they cannot click Allow either.
- Windows UI Automation does not see inside canvas apps (games, some editors, WebGL pages). There the agent depends on the vision model and `click_xy`.
