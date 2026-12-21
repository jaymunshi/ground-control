# Ground Control

**Skydive goes to the cloud. This stays on your laptop.**

Eyes and hands on your Windows desktop for Claude, with a **local** vision model. Claude plans; this plugin reads the screen and acts. Screenshots never leave your PC: they go only to a vision model on your own machine (tested with Meta's Muse Glimmer 1.5 on llama.cpp). Claude receives text.

## Tools

| Tool | What it does |
|---|---|
| `screen_look` | Foreground window title and its UI elements, numbered (Windows UI Automation, ~0.2 s, no model call). `contains` filters the list. `describe: true` adds a short description from the local model. |
| `screen_text` | The page or document text of the foreground window (UI Automation, ~0.4 s). `contains` keeps only matching lines plus the lines after them: good for prices, ingredients and labels. |
| `screen_find` | "Which element is the Save button?" answered by the local model from a screenshot with numbered boxes. |
| `screen_act` | One action: click or double-click an element (checked against its expected name first, so a stale list never misclicks), click at a point, drag, type, a key combo, scroll, open an app, browse to a URL in one reused Edge window, wait. Returns the new element list. |

## Safety

- **No buying.** Clicks on checkout, place order, pay, buy now, add tip, payment method, change address and similar are refused, and blind clicks are refused on checkout or payment pages. The agent fills a cart; you place the order.
- **No destructive keys.** Closing windows, delete, lock, run and similar combos are refused.
- **`type` needs a focused text field**, so text never lands on a page by accident.
- **Work screen lock.** Set `LOCAL_SCREEN_MONITOR=2` (for example) and the plugin reads and acts only on that monitor; anything on another screen is neither read nor touched, and new windows open there.

Claude Code asks before each tool call unless you allow it. Moving the mouse into a screen corner aborts an action.

## Setup

1. A local OpenAI-compatible vision server. For example, llama.cpp b13559 or newer with Muse Glimmer 1.5:
   ```
   llama-server -m Muse-Glimmer-1.5-30B-INT4-Q4_K.gguf --mmproj mmproj-Muse-Glimmer-1.5-30B-INT4.gguf ^
     -md dflash-Muse-Glimmer-1.5-30B-INT4-Q4_K.gguf --spec-type draft-dflash --spec-draft-n-max 6 ^
     -ngl 99 -fa on -c 32768 --jinja --image-max-tokens 1024 --port 8090
   ```
2. Python 3.11+, then from this folder:
   ```
   powershell -ExecutionPolicy Bypass -File setup.ps1 -Monitor 2
   ```
   This creates `.venv`, installs `server/requirements.txt`, sets `LOCAL_SCREEN_PYTHON` (and `LOCAL_SCREEN_MONITOR` if given) and checks the vision server. Leave out `-Monitor` to work on whichever screen has focus.
3. If the vision server is not on port 8090, set `LOCAL_SCREEN_URL`.
4. `claude --plugin-dir <this folder>`

Windows only. `screen_look` and `screen_act` work without the model; `screen_find` and `describe` need it.

## Install

```
/plugin marketplace add jaymunshi/ground-control
/plugin install ground-control@ground-control
```

Then set `LOCAL_SCREEN_PYTHON` (and `LOCAL_SCREEN_URL` if needed) as in Setup, and restart Claude Code.

## Licence

MIT. Written with Claude.
