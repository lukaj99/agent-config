# agent-config

Unified Claude Code + Google Antigravity setup built from Anthropic's Opus 5.5 / Fable 5.2 prompting guides and Google's Gemini 4 (Neon / Carbon / Hydrogen / Orchestrator) & Antigravity documentation, plus deterministic hooks.

Install or update on any machine:

    git clone https://github.com/lukaj99/agent-config ~/.claude-config   # first time
    cd ~/.claude-config && git pull && ./install.sh                        # thereafter

Cloud sessions (Claude app Code tab, claude.ai/code, `claude --cloud`): set the cloud environment's setup script to

    git clone --depth 1 https://github.com/lukaj99/agent-config /tmp/cc && /tmp/cc/install.sh

## What it installs

| Piece | Claude Code | Google Antigravity |
|---|---|---|
| Working defaults | `opus-5-5.md` imported into `~/.claude/CLAUDE.md` | Model-aware `SessionStart` injects `gemini-4.md` (Gemini / Orchestrator) or `opus-5-5.md` (Claude) |
| Effort / Model | `effortLevel: medium` | Sets `Orchestrator (Neon)` in `~/.gemini/antigravity-cli/settings.json` only if unset; warns on `Low` or Gemini 3 |
| Patient-data guard (`PreToolUse`) | `~/.claude/settings.json` hooks | `~/.gemini/config/hooks.json` (`run_command`, `write_file`, `call_mcp_tool`, `mcp_.*`) |
| Open-items `Stop` hook | Unattended only: checks `TaskCreate`/`TodoWrite` + blockers | Unattended only: checks `fullyIdle` + `update_steps` in `transcript.jsonl` + blockers |
| `claude-auto` / `agy-auto` | Sets `AGENT_UNATTENDED=1`, appends `unattended.md` | Sets `AGENT_UNATTENDED=1`; `SessionStart` injects `unattended.md` once on top-level conversations |
| Rule & budget audit | Scans `CLAUDE.md` for stale thinking directives | Scans `~/.gemini/` rules for stale directives and checks the 20,000-token always-on budget |

## Gemini 4 model & thinking-level cheat sheet

- **Thinking is always on** on Gemini 4 Neon, Carbon, and Hydrogen (`thinking_level`: `low`, `medium`, `high`, `xhigh` on Neon/Hydrogen; `MINIMAL` and `thinking_budget` are invalid; `temperature`/`top_k`/`top_p` are ignored).
- **`Orchestrator (Neon)`** (recommended default): plans & reviews with Gemini 4 Neon, executes edits/tests with Gemini 4 Hydrogen, and hands back on friction.
- **`Gemini 4 Neon`** (`Medium` / `High` / `Extra`): balanced frontier reasoning, parallel tool batching, repo-level coding, multimodal analysis.
- **`Gemini 4 Carbon`** (`Medium` / `High`): deepest root-cause debugging, formal proofs, security verification, extended build-verify loops.
- **`Gemini 4 Hydrogen`** (`Low` / `Medium` / `High` / `Extra`): rapid everyday execution and parallel subagents.
- **Escalation ladder**: single thread -> `Orchestrator` -> `/boost` (deep tangled bug) -> `/swarm` (parallel slices + `@verifier`) -> `/run-workflow` (repeatable batch/stages) -> `/goal` (unattended until evidence-verified).

## Guard behaviour

Protected paths: regexes in `~/.config/agent-guard/protected.txt` (default `patient[-_ ]?data`).

- **Deny**: shell commands that mention a protected path *and* send data off the machine (`curl`, `wget`, `scp`, `sftp`, `ssh`, `rsync` to `host:`, `rclone`, `gsutil`, `aws s3`, `gh gist/release/api`, `git add/push/commit -a`, `mail`, `docker push`, deploy CLIs, `python -m http.server`), or shell copies / `write_file` calls targeting a cloud-synced folder (iCloud, CloudStorage, Google Drive, Dropbox, OneDrive, pCloud, Box Sync).
- **Ask**: any MCP tool call whose arguments mention a protected path, unless the server is listed in `~/.config/agent-guard/allow_mcp.txt`.
- **Allow**: everything else, including reading and processing in place.

The script always exits 0 (both tools ignore crashed hooks); on an internal error it asks if the payload mentions protected data.

`selftest.py` runs on every install; if it fails, nothing else is installed.
