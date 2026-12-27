# Ground Control

**Think Skydive, for Claude Code on Windows. Open source, and your screenshots stay on your PC by default.**

*Independent project, not affiliated with OpenAI or Anthropic.*

Ground Control gives Claude Code eyes and hands on your Windows desktop. Claude plans the task. Ground Control reads the screen and does one action at a time. By default, screenshots stay on your PC: only your own vision model sees them, and Claude receives text (element names, window titles and page text).

![A real run: receipts opened, a spreadsheet filled in, a chart and a summary](docs/media/receipts.gif)

*A real run in the office VM, sped up, waits cut. One request plus written steps, six sample receipts, 6.4 minutes; a script then checked every number.*

**Side by side:** you keep using your PC while the agent works on its own window on the work screen. Where an app allows it (most buttons, lists, tabs, check boxes, fields and scroll areas), the agent acts through UI Automation: your mouse, keyboard, focus and clipboard stay yours. When a step needs the real mouse or keyboard, it waits until you're idle, does the step, then gives your focus and pointer back. An orange ghost cursor on the work screen shows where it acts.

It reads the screen through **Windows UI Automation**, the same tree that screen readers use. Each button, field, menu item and link comes with its real name and exact position, so the agent clicks `[12] Button: Save`, not a guessed pixel. The local vision model is used only when the tree does not help.

## What it can do

| Tool | What it does |
|---|---|
| `screen_look` | The focused window's title and its UI elements, numbered. About 0.2 s, no model call. `contains` filters the list; `describe: true` adds a short description from the local model. |
| `screen_text` | All readable text of the focused window (web page or document) in one call, about 0.4 s. `contains` keeps only the matching lines plus the 8 lines after each. |
| `screen_find` | "Which element is the Save button?" The local model answers from a screenshot with numbered boxes. |
| `screen_shot` | A picture of the agent's window for Claude, for things only pixels show. **Off by default** on your PC; you turn it on with the `share_screenshots` setting. It is on inside the office VM. |
| `screen_do` | A plain one-step request ("open notepad") run from fixed rules, with no model call. |
| `screen_act` | One action: `click`, `double_click`, `click_xy`, `drag`, `type`, `key`, `scroll`, `open_app`, `browse`, `switch`, `wait`, `resume`. The reply says whether it acted **direct** (no mouse) or with the **real mouse/keyboard**, and what changed on screen. |

## Safety, in short

All of these run in the server, outside the model. Nothing Claude sends can turn them off.

- **One screen only.** With more than one monitor, you must pin a work screen. The agent reads, captures and clicks only on that screen. Parts of windows that hang over onto another screen are not listed and not clicked.
- **Your mouse and typing never stop it.** A step that needs the real mouse or keyboard takes a short gap in your activity (0.7 s), does the one step, and gives your focus and pointer back.
- **Press Ctrl+Alt+Q to stop it**, also in the middle of a drag. (Not Esc: you press Esc in other apps all the time.)
- **Only a real click lets it go on.** To resume, Ground Control shows a dialog on the work screen. While that dialog is open, synthetic (injected) clicks and keys are dropped, so the agent cannot approve itself.
- **No buying, sending or deleting.** Clicks on checkout, place order, pay, send, delete and similar are refused. So are close-window, delete, lock and run keys.
- **Optional:** confirm every action with a real click (`LOCAL_SCREEN_CONFIRM=all`), or describe actions without doing them (`LOCAL_SCREEN_DRY_RUN=1`).
- **Status strip.** A small HUD at the top of the work screen shows the state and the last action. Screen capture does not see it, and clicks pass through it.

Full details: [docs/safety.md](docs/safety.md).

## Quick start

You need Windows 10 or 11 and [Claude Code](https://code.claude.com/docs/en/setup), signed in. No GPU and no local model are needed to start.

1. **Get Python and Git** if you don't have them, then open a **new** terminal:
   ```
   winget install Python.Python.3.12
   winget install Git.Git
   ```
2. **Download Ground Control and run its setup.** Keep this folder: the plugin uses the Python packages in it.
   ```
   git clone https://github.com/jaymunshi/ground-control.git
   cd ground-control
   powershell -ExecutionPolicy Bypass -File setup.ps1
   ```
   Setup takes about a minute or two. It creates `.venv`, installs `server/requirements.txt`, adds Microsoft's Visual C++ runtime if your PC lacks it (Windows may ask for permission), sets `LOCAL_SCREEN_PYTHON`, adds Start-menu shortcuts and opens the **control panel**. With more than one screen, pick the work screen there (**Show numbers** puts a big number on each screen) and press **Save**.
3. **Add the plugin.** In Claude Code:
   ```
   /plugin marketplace add jaymunshi/ground-control
   /plugin install ground-control@ground-control
   ```
4. **Restart Claude Code** and ask for something, for example: *"Open Notepad on my work screen and type a shopping list."*

**Optional: a local vision model**, for things Windows cannot describe by name. Only `screen_find` and `describe` need it. Run any OpenAI-compatible server, for example llama.cpp b13559 or newer:
```
llama-server -m <model>.gguf --mmproj <mmproj>.gguf -ngl 99 -fa on -c 32768 --jinja --port 8090
```
Tested with Muse Glimmer 1.5 and Qwen4-35B-A3B.

### With OpenCode

Ground Control is a standard MCP server, so it also runs in [OpenCode](https://opencode.ai). Run `setup.ps1` as above, then add this to `~/.config/opencode/opencode.json` (OpenCode 1.x), with the path to your own copy:

```json
{
  "mcp": {
    "ground-control": {
      "type": "local",
      "command": ["python", "C:/path/to/ground-control/server/launch.py"],
      "enabled": true,
      "timeout": 120000,
      "environment": { "LOCAL_SCREEN_CONFIRM": "all" }
    }
  }
}
```

`opencode mcp list` should show `ground-control connected`. `LOCAL_SCREEN_CONFIRM=all` asks you to click **Allow** before every action: a good start with a new model. Remove that line to let it work on its own.

Tested so far with one small job: OpenCode 1.19.6 and Qwen4 35B in Ollama opened Calculator and worked out 7 × 6. The `/ground-control:panel` command is for Claude Code only; use the Start-menu shortcut instead.

## Control panel

Start menu > **Ground Control panel**, or `/ground-control:panel` in Claude Code. One window for every setting: work screen, takeover, confirm, dry run, status strip, pace, rules, planner, the vision and Glimmer servers (each with a **Test** button) and the voice hotkey. Settings are saved to `%APPDATA%\ground-control\settings.json` and apply to the next action, no restart. A `LOCAL_SCREEN_*` environment variable still wins over the panel (the panel says when one is set).

## Rules first

`screen_do("open notepad")`, `"go to example.com"`, `"press ctrl+s"`, `"type 'hello'"`, `"click Save"`, `"switch to Outlook"`, `"scroll down 3"`: plain one-step requests run from fixed rules, with no planner or vision call and the same refusals and confirmations as `screen_act`. Anything that needs judgment replies `NO RULE`. `screen_find` also answers without the vision model when exactly one element has the asked-for name.

## Planners

The colleague task runner (`colleague/colleague.py run --brain ...`) takes `claude` (your Claude Code login), `glimmer` (Glimmer on a GPU box on your network; the key is read from `~/.secrets/glimmer.env` and never logged) or `qwen` (llama.cpp on this PC). With `glimmer` or `qwen`, nothing goes to Anthropic. The default is the panel's **Planner**.

## Office VM (optional)

Give Claude its own Windows PC inside yours. The scripts in `vm/` build a Hyper-V machine with Ground Control in it, and `colleague/colleague.py` hands it a task: files go in, finished files come out, a script checks the result, and your mouse and keyboard stay yours. It needs Windows Pro or Enterprise, about 8 GB of free memory and 64 GB of disk. See [colleague/README.md](colleague/README.md); `colleague/usecases/` has tasks with their checkers (expenses, real receipts, a company research note, a bomb-defusal game).

Claude sees pictures of the VM's screen when it asks for them, so put only files there that you would give to Claude.

## Voice

*New: transcription is tested, the hotkey and paste have had little live use.*

Hold the push-to-talk hotkey (default Ctrl+Alt+Space), speak, release: whisper.cpp transcribes on this PC with one CPU thread and pastes the words where your cursor is, for example the Claude Code prompt. Enter is never pressed. Voice never confirms an action: confirmations stay a real click.
Install once (about 157 MB): unzip `whisper-bin-x64.zip` from the [whisper.cpp releases](https://github.com/ggml-org/whisper.cpp/releases) to `%LOCALAPPDATA%\ground-control\whisper\bin` and put `ggml-base.en.bin` from [ggerganov/whisper.cpp](https://huggingface.co/ggerganov/whisper.cpp) in `%LOCALAPPDATA%\ground-control\whisper`. Then **Start voice** in the panel, or Start menu > Ground Control voice.

## Documentation

- [Configuration](docs/configuration.md): every environment variable.
- [Safety](docs/safety.md): what is refused, takeover and stop, physical confirm, and the limits.
- [How it works](docs/architecture.md): the tools, the action loop and where the model is used.
- [Troubleshooting](docs/troubleshooting.md): common messages and what to do.
- [Changelog](CHANGELOG.md).

Windows 10 and 11 only.

## Licence

MIT. Written with Claude.
