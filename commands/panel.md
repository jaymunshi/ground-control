---
description: Open the Ground Control control panel (work screen, safety, models, voice)
allowed-tools: Bash
---
Open the Ground Control control panel in the background, without waiting for it:

`"${LOCAL_SCREEN_PYTHON:-python}" "${CLAUDE_PLUGIN_ROOT}/server/panel.py" &`

Then tell the user the panel is open and that saved settings apply to the next action without a restart.
