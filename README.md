# agent-config

Claude Code + Google Antigravity setup from Anthropic's Opus 5.5 / Opus 5 / general prompting guidance, plus deterministic guards.

Install or update on any machine:

    git clone https://github.com/lukaj99/claude-config ~/.claude-config   # first time
    cd ~/.claude-config && git pull && ./install.sh                        # thereafter

Cloud sessions (Claude app Code tab, claude.ai/code, `claude --cloud`): set the cloud environment's setup script to

    git clone --depth 1 https://github.com/lukaj99/claude-config /tmp/cc && /tmp/cc/install.sh

## What it installs

| Piece | Claude Code | Antigravity |
|---|---|---|
| Working defaults (`opus-5-5.md`) | imported into `~/.claude/CLAUDE.md` | `~/.gemini/config/rules/opus-5-5.md` (always_on) |
| Effort | `effortLevel: medium` | n/a |
| Patient-data guard (PreToolUse) | `~/.claude/settings.json` hooks | `~/.gemini/config/hooks.json` |
| Open-items Stop hook | unattended runs only | unattended runs only (background tasks) |
| `claude-auto` / `agy-auto` | sets `AGENT_UNATTENDED=1`, appends `unattended.md` | sets `AGENT_UNATTENDED=1` |

## Guard behaviour

Protected paths: regexes in `~/.config/agent-guard/protected.txt` (default `patient[-_ ]?data`).

- **Deny**: shell commands that mention a protected path *and* send data off the machine (curl, wget, scp, sftp, ssh, rsync to `host:`, rclone, gsutil, aws s3, gh gist/release/api, git add/push/commit -a, mail, docker push, deploy CLIs, `python -m http.server`) or copy it into a cloud-synced folder (iCloud, CloudStorage, Google Drive, Dropbox, OneDrive).
- **Ask**: any MCP tool call whose arguments mention a protected path, unless the server is listed in `~/.config/agent-guard/allow_mcp.txt`.
- **Allow**: everything else, including reading and processing in place.

The script always exits 0 (both tools ignore crashed hooks); on an internal error it asks if the payload mentions protected data.

`selftest.py` runs on every install; if it fails, nothing else is installed.
