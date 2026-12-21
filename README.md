# local-screen

Eyes and hands on your Windows desktop for Claude, with a **local** vision model. Claude plans; this plugin reads the screen and acts. Screenshots never leave your PC: they go only to a vision model on your own machine (tested with Meta's Muse Glimmer 1.5 on llama.cpp). Claude receives text.

## Tools

| Tool | What it does |
|---|---|
| `screen_look` | Foreground window title and its UI elements, numbered (Windows UI Automation, ~0.2 s, no model call). `describe: true` adds a short description from the local model. |
| `screen_find` | "Which element is the Save button?" answered by the local model from a screenshot with numbered boxes. |
| `screen_act` | One action: click or double-click an element (checked against its expected name first, so a stale list never misclicks), click at a point, type, a key combo, scroll, open an app, wait. Returns the new element list. Closing windows, delete and lock/run keys are refused. |

Claude Code asks before each tool call unless you allow it. Moving the mouse into a screen corner aborts an action.

## Setup

1. A local OpenAI-compatible vision server. For example, llama.cpp b13559 or newer with Muse Glimmer 1.5:
   ```
   llama-server -m Muse-Glimmer-1.5-30B-INT4-Q4_K.gguf --mmproj mmproj-Muse-Glimmer-1.5-30B-INT4.gguf ^
     -md dflash-Muse-Glimmer-1.5-30B-INT4-Q4_K.gguf --spec-type draft-dflash --spec-draft-n-max 6 ^
     -ngl 99 -fa on -c 32768 --jinja --image-max-tokens 1024 --port 8090
   ```
2. Python 3.11+ with `pip install -r server/requirements.txt`.
3. Set `LOCAL_SCREEN_PYTHON` to that Python and, if not on port 8090, `LOCAL_SCREEN_URL`.
4. `claude --plugin-dir <this folder>`

Windows only. `screen_look` and `screen_act` work without the model; `screen_find` and `describe` need it.

## Install

```
/plugin install local-screen --marketplace jaymunshi/local-screen
```

Then set `LOCAL_SCREEN_PYTHON` (and `LOCAL_SCREEN_URL` if needed) as in Setup, and restart Claude Code.

## Licence

MIT. Written with Claude.
