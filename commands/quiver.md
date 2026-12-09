---
description: Open the Quiver dashboard to stash, enable or disable plugins and see the context they cost.
allowed-tools: Bash(python3:*), Bash(python:*), Bash(py:*)
---

Start the Quiver dashboard in the background:

```
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/serve.py" --background
```

If `python3` isn't found (common on Windows), run the same command with `python`, then `py -3`.

The script prints the dashboard URL and opens it in the browser. Give the user that URL in one line,
and tell them the server stops by itself after 30 idle minutes. Changes made with "Apply" take effect
after Claude Code is restarted.
