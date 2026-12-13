#!/usr/bin/env python3
"""agent-guard: one hook script for Claude Code and Google Antigravity.

  agent_guard.py start  SessionStart (Antigravity): injects model-specific defaults
                        (gemini-4.md or opus-5-5.md) and unattended.md when AGENT_UNATTENDED=1.
  agent_guard.py pre    PreToolUse guard: keeps protected data (default: patient-data/)
                        from leaving the machine. High specificity, low sensitivity:
                        it denies clear egress and asks on MCP calls, nothing else.
  agent_guard.py stop   Stop hook: in unattended runs (AGENT_UNATTENDED=1), sends the
                        agent back when its task list / update_steps checklist still has
                        open items, or when background work is still running. Capped per session.

Detects which tool called it from the payload (snake_case = Claude Code,
camelCase = Antigravity) and answers in that tool's format. Always exits 0:
both tools ignore a crashed hook, so internal errors fall back to "ask" when
the payload mentions protected data and to "allow" otherwise.
"""
import json
import os
import re
import sys
from pathlib import Path

CONF = Path(os.environ.get("AGENT_GUARD_HOME", Path.home() / ".config" / "agent-guard"))
STATE = Path.home() / ".cache" / "agent-guard"
MAX_CONTINUATIONS = 3


def _lines(name, default):
    p = CONF / name
    if p.exists():
        out = [line.strip() for line in p.read_text().splitlines() if line.strip() and not line.lstrip().startswith("#")]
        return out or default
    return default


PROTECTED = re.compile("|".join(_lines("protected.txt", [r"patient[-_ ]?data"])), re.I)
MCP_ALLOW = [s.lower() for s in _lines("allow_mcp.txt", [])]

# Commands that send data off the machine (or towards a remote).
EGRESS = re.compile(
    r"""(?x)(^|[\s;&|(`$])(
        curl|wget|scp|sftp|ftp|lftp|nc|ncat|socat|telnet|ssh|
        rclone|gsutil|s3cmd|mail|mailx|sendmail|mutt|
        gcloud\s+storage|aws\s+s3|az\s+storage|
        gh\s+(gist|release|issue|pr|api|repo\s+create)|
        git\s+(add|push|commit\s+(-\w*a|--all))|
        docker\s+push|wrangler|vercel|netlify|firebase\s+deploy|
        python[0-9.]*\s+-m\s+http\.server
    )(?=[\s;&|)`]|$)
    | (^|[\s;&|(])rsync\s[^;&|]*\s[\w.@-]+:   # rsync to host:path
    """)
# Copies or writes into folders that sync to a cloud provider.
CLOUD_SYNC_DIR = re.compile(
    r"(Mobile\\?\s?Documents|CloudStorage|Google\\?\s?Drive|Dropbox|OneDrive|iCloud|pCloud|Box\\?\s?Sync)", re.I)
CLOUD_SYNC = re.compile(
    r"(^|[\s;&|])(cp|mv|rsync|ditto|tar|zip|ln)\b[^;&|]*" + CLOUD_SYNC_DIR.pattern, re.I)

BLOCKER = re.compile(
    r"\b(blocked|blocker|need (your|you to)|waiting (for|on) you|can.?t (proceed|continue)|"
    r"requires? your|your (input|decision|approval)|before I (continue|proceed))\b", re.I)


def flatten(x):
    if isinstance(x, dict):
        return " ".join(flatten(v) for v in x.values())
    if isinstance(x, list):
        return " ".join(flatten(v) for v in x)
    return str(x)


# ---------------------------------------------------------------- start
def _read_prompt(name):
    p = CONF / name
    if p.exists():
        return p.read_text(errors="replace").strip()
    return ""


def start(payload):
    """Antigravity SessionStart: inject model-appropriate defaults (and unattended.md)."""
    try:
        steps = []
        model = str(payload.get("modelName") or "").lower()
        filename = "opus-5-5.md" if ("claude" in model and "gemini" not in model) else "gemini-4.md"
        body = _read_prompt(filename)
        if body:
            steps.append({"systemMessage": {"systemMessage": body}})
        if os.environ.get("AGENT_UNATTENDED") == "1":
            conv_id = payload.get("conversationId") or ""
            root_id = payload.get("rootConversationId") or ""
            if not root_id or not conv_id or root_id == conv_id:
                unattended = _read_prompt("unattended.md")
                if unattended:
                    steps.append({"systemMessage": {"systemMessage": unattended}})
        return {"injectSteps": steps} if steps else {}
    except Exception:
        return {}


# ---------------------------------------------------------------- pre
def judge(tool, args):
    """Return (decision, reason): decision in allow|ask|deny."""
    text = flatten(args)
    if not PROTECTED.search(text):
        return "allow", ""
    t = tool.lower()
    if t == "write_file":
        target = str(args.get("Path") or args.get("path") or "")
        if CLOUD_SYNC_DIR.search(target):
            return "deny", "agent-guard: this writes protected data into a cloud-synced folder."
        return "allow", ""
    if t in ("bash", "powershell", "run_command", "shell", "monitor"):
        if EGRESS.search(text):
            return "deny", ("agent-guard: this command would send protected data off the machine. "
                            "Process it in place; if this really is local-only, the user can run it themselves.")
        if CLOUD_SYNC.search(text):
            return "deny", "agent-guard: this copies protected data into a cloud-synced folder."
        return "allow", ""
    if t.startswith("mcp__") or t.startswith("mcp_") or t == "call_mcp_tool":
        server = t
        if t == "call_mcp_tool":
            server = str(args.get("ServerName") or args.get("serverName") or args.get("server") or "").lower()
        if any(server.startswith(a) or a in server for a in MCP_ALLOW):
            return "allow", ""
        return "ask", ("agent-guard: an MCP tool is about to receive protected data and may send it off the "
                       "machine. Approve only if this server runs locally.")
    return "allow", ""


def pre(payload, raw):
    is_ag = "hookEventName" in payload or "toolCall" in payload
    try:
        if is_ag:
            tc = payload.get("toolCall") or {}
            decision, reason = judge(tc.get("name", ""), tc.get("args") or {})
        else:
            decision, reason = judge(payload.get("tool_name", ""), payload.get("tool_input") or {})
    except Exception as e:  # fail towards a prompt, never silently open, when protected data is involved
        decision, reason = ("ask", f"agent-guard internal error ({e}); confirm manually") if PROTECTED.search(raw) else ("allow", "")
    if is_ag:
        ag = {"allow": "allow", "ask": "force_ask", "deny": "deny"}[decision]
        out = {"decision": ag}
        if reason:
            out["reason"] = reason
        return out
    if decision == "allow":
        return {}
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                   "permissionDecision": decision,
                                   "permissionDecisionReason": reason}}


# ---------------------------------------------------------------- stop
def open_items_claude(transcript):
    """Best-effort: open TodoWrite items, or TaskCreate/TaskUpdate tasks."""
    todos, tasks, pending, seq = None, {}, {}, 0
    try:
        lines = Path(transcript).expanduser().read_text(errors="replace").splitlines()
    except Exception:
        return []
    for line in lines:
        try:
            e = json.loads(line)
        except Exception:
            continue
        content = (e.get("message") or {}).get("content")
        if not isinstance(content, list):
            continue
        for c in content:
            if not isinstance(c, dict):
                continue
            if c.get("type") == "tool_use":
                name, inp = c.get("name", ""), c.get("input") or {}
                if name == "TodoWrite" and isinstance(inp.get("todos"), list):
                    todos = inp["todos"]
                elif name == "TaskCreate":
                    pending[c.get("id")] = inp.get("subject") or inp.get("description", "")[:80]
                elif name == "TaskUpdate" and inp.get("taskId"):
                    t = tasks.setdefault(str(inp["taskId"]), {"subject": "", "status": "pending"})
                    if inp.get("status"):
                        t["status"] = inp["status"]
                    if inp.get("subject"):
                        t["subject"] = inp["subject"]
            elif c.get("type") == "tool_result" and c.get("tool_use_id") in pending:
                subj = pending.pop(c["tool_use_id"])
                m = re.search(r'#(\d+)|[Tt]ask (\d+)|"?id"?\s*[:=]\s*"?(\d+)', flatten(c.get("content")))
                seq += 1
                tid = next((g for g in m.groups() if g), str(seq)) if m else str(seq)
                tasks.setdefault(tid, {"subject": subj, "status": "pending"})
    if tasks:
        return [t["subject"] or f"task {k}" for k, t in tasks.items() if t["status"] not in ("completed", "deleted")]
    if todos:
        return [t.get("content", "") for t in todos if t.get("status") != "completed"]
    return []


def open_items_agy(transcript):
    """Best-effort: open update_steps items and latest model text from Antigravity transcript.jsonl."""
    latest_steps, last_text = None, ""
    if not transcript:
        return [], last_text
    try:
        lines = Path(transcript).expanduser().read_text(errors="replace").splitlines()
    except Exception:
        return [], last_text
    for line in lines:
        try:
            e = json.loads(line)
        except Exception:
            continue
        if not isinstance(e, dict):
            continue
        tcs = e.get("tool_calls")
        if isinstance(tcs, list):
            for tc in tcs:
                if not isinstance(tc, dict) or tc.get("name") != "update_steps":
                    continue
                raw_steps = (tc.get("args") or {}).get("steps")
                parsed = None
                if isinstance(raw_steps, str):
                    try:
                        parsed = json.loads(raw_steps)
                    except Exception:
                        parsed = None
                elif isinstance(raw_steps, list):
                    parsed = raw_steps
                if isinstance(parsed, list):
                    latest_steps = parsed
        if (e.get("type") == "PLANNER_RESPONSE" or e.get("source") == "MODEL"):
            content = e.get("content")
            if isinstance(content, str) and content.strip():
                last_text = content
    items = [
        s.get("title", "")
        for s in (latest_steps or [])
        if isinstance(s, dict) and s.get("status") in ("pending", "in_progress")
    ]
    return items, last_text


def bump(session):
    STATE.mkdir(parents=True, exist_ok=True)
    f = STATE / f"stop-{re.sub(r'[^A-Za-z0-9_-]', '', session or 'x')}.count"
    n = int(f.read_text()) if f.exists() else 0
    f.write_text(str(n + 1))
    return n


def stop(payload):
    is_ag = "hookEventName" in payload or "fullyIdle" in payload
    allow = {}
    if os.environ.get("AGENT_UNATTENDED") != "1":
        return allow
    try:
        if is_ag:
            if payload.get("terminationReason") in ("USER_CANCELED", "ERROR", "MAX_TOKEN_BUDGET_EXCEEDED", "TERMINAL_CUSTOM_HOOK"):
                return allow
            if payload.get("fullyIdle") is False:
                reason = ("Background tasks you started are still running. Wait for them to finish and use "
                          "their output before reporting the task as done.")
            else:
                items, last_msg = open_items_agy(payload.get("transcriptPath", ""))
                if not items or BLOCKER.search(last_msg):
                    return allow
                shown = "; ".join(i for i in items[:5] if i) + (" …" if len(items) > 5 else "")
                reason = (f"Your checklist still has open steps: {shown}. Continue with them. "
                          "If one is blocked, say what is blocking it.")
            session = payload.get("rootConversationId") or payload.get("conversationId")
        else:
            items = open_items_claude(payload.get("transcript_path", ""))
            if not items or BLOCKER.search(payload.get("last_assistant_message") or ""):
                return allow
            shown = "; ".join(i for i in items[:5] if i) + (" …" if len(items) > 5 else "")
            reason = (f"Your task list still has open items: {shown}. Continue with them. "
                      "If one is blocked, say what is blocking it.")
            session = payload.get("session_id")
        if bump(session) >= MAX_CONTINUATIONS:
            return allow
        return {"decision": "continue", "reason": reason} if is_ag else {"decision": "block", "reason": reason}
    except Exception:
        return allow


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "pre"
    raw = sys.stdin.read()
    try:
        payload = json.loads(raw or "{}")
    except Exception:
        payload = {}
    try:
        if mode == "start":
            out = start(payload)
        elif mode == "pre":
            out = pre(payload, raw)
        else:
            out = stop(payload)
    except Exception:
        out = {}
    sys.stdout.write(json.dumps(out))
    sys.exit(0)


if __name__ == "__main__":
    main()
