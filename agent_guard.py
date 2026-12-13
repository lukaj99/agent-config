#!/usr/bin/env python3
"""agent-guard: one hook script for Claude Code and Google Antigravity.

  agent_guard.py pre    PreToolUse guard: keeps protected data (default: patient-data/)
                        from leaving the machine. High specificity, low sensitivity:
                        it denies clear egress and asks on MCP calls, nothing else.
  agent_guard.py stop   Stop hook: in unattended runs (AGENT_UNATTENDED=1), sends the
                        agent back when its task list still has open items, or when
                        background work is still running. Capped per session.

Detects which tool called it from the payload (snake_case = Claude Code,
camelCase = Antigravity) and answers in that tool's format. Always exits 0:
both tools ignore a crashed hook, so internal errors fall back to "ask" when
the payload mentions protected data and to "allow" otherwise.
"""
import json, os, re, sys
from pathlib import Path

CONF = Path(os.environ.get("AGENT_GUARD_HOME", Path.home() / ".config" / "agent-guard"))
STATE = Path.home() / ".cache" / "agent-guard"
MAX_CONTINUATIONS = 3


def _lines(name, default):
    p = CONF / name
    if p.exists():
        out = [l.strip() for l in p.read_text().splitlines() if l.strip() and not l.lstrip().startswith("#")]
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
# Copies into folders that sync to a cloud provider.
CLOUD_SYNC = re.compile(
    r"(^|[\s;&|])(cp|mv|rsync|ditto|tar|zip|ln)\b[^;&|]*"
    r"(Mobile\\?\s?Documents|CloudStorage|Google\\?\s?Drive|Dropbox|OneDrive|iCloud|pCloud|Box\\?\s?Sync)", re.I)

BLOCKER = re.compile(
    r"\b(blocked|blocker|need (your|you to)|waiting (for|on) you|can.?t (proceed|continue)|"
    r"requires? your|your (input|decision|approval)|before I (continue|proceed))\b", re.I)


def flatten(x):
    if isinstance(x, dict):
        return " ".join(flatten(v) for v in x.values())
    if isinstance(x, list):
        return " ".join(flatten(v) for v in x)
    return str(x)


# ---------------------------------------------------------------- pre
def judge(tool, args):
    """Return (decision, reason): decision in allow|ask|deny."""
    text = flatten(args)
    if not PROTECTED.search(text):
        return "allow", ""
    t = tool.lower()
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
            if payload.get("terminationReason") in ("USER_CANCELED", "ERROR", "MAX_TOKEN_BUDGET_EXCEEDED"):
                return allow
            if payload.get("fullyIdle") is False:
                reason = ("Background tasks you started are still running. Wait for them to finish and use "
                          "their output before reporting the task as done.")
            else:
                return allow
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
        out = pre(payload, raw) if mode == "pre" else stop(payload)
    except Exception:
        out = {}
    sys.stdout.write(json.dumps(out))
    sys.exit(0)


if __name__ == "__main__":
    main()
