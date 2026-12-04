"""UserPromptSubmit hook for every session: bring in what other sessions logged on the matters this session works on.

A matter is this session's when its `sessions` lists this session, or when the current git branch names its ticket.
The first time a session meets a matter it also gets told where the file is and when to update it (AGENTS.md),
with at most the last 3 log entries from the past RECENT_DAYS days. Archived matters (matters/archive/) are never read.
Registered in ~/.claude/settings.json so it runs in every workspace; it stays silent when nothing matches.
"""
import datetime as dt
import json
import os
import re
import subprocess
import sys
from pathlib import Path

WORKSPACE = Path(__file__).resolve().parents[2]
MATTERS_DIR = WORKSPACE / "matters"
SEEN_DIR = WORKSPACE / "data" / ".matter-seen"
OWNER_PATH = WORKSPACE / "data" / ".slack-poller.owner"
SESSION_KEY = re.compile(r"[A-Za-z0-9_-]{8,80}")
RECENT_DAYS = 7


def load_matters():
    matters = []
    for path in sorted(MATTERS_DIR.glob("*.json")):
        try:
            matter = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        if isinstance(matter, dict) and matter.get("id") == path.stem:
            matters.append(matter)
    return matters


def branch_ticket(cwd):
    try:
        branch = subprocess.run(["git", "-C", cwd, "branch", "--show-current"],
                                capture_output=True, text=True, timeout=2).stdout
    except (OSError, subprocess.SubprocessError):
        return ""
    hit = re.search(r"[a-z][a-z0-9]+-\d+", branch, re.I)
    return hit.group(0).upper() if hit else ""


def related_matters(matters, session_id, ticket):
    return [m for m in matters
            if (session_id and session_id in (m.get("sessions") or {})) or (ticket and m["id"].upper() == ticket)]


def build_context(matters, seen, session_id, recent_since):
    blocks, new_seen = [], dict(seen)
    for m in matters:
        mid = m["id"]
        logs = [e for e in m.get("log") or [] if isinstance(e, dict)]
        new_seen[mid] = max((str(e.get("at", "")) for e in logs), default="")
        if mid in seen:
            fresh = [e for e in logs if str(e.get("at", "")) > seen[mid] and e.get("by") != session_id]
            if not fresh:
                continue
            head = f"事项 {mid}（{m.get('title', '')}）有别的 session 写了新记录："
        else:
            fresh = [e for e in logs[-3:] if str(e.get("at", "")) >= recent_since]
            head = (f"这个会话在跟事项 {mid}（{m.get('title', '')}），记录在 {MATTERS_DIR / (mid + '.json')}。"
                    f"状态变了（开或合 PR、部署、方案变了、开始等人、等的人回了、做完）就按 {WORKSPACE / 'AGENTS.md'}「事项文件」更新它。最近的记录：")
        blocks.append("\n".join([head, *(f"- {e.get('at')} {e.get('by')}：{e.get('text')}" for e in fresh)]))
    return "\n\n".join(blocks), new_seen


def main():
    payload = json.load(sys.stdin)
    session_id = os.environ.get("CLAUDE_CODE_HOST_SESSION_ID", "")
    seen_key = session_id or str(payload.get("session_id", ""))
    if not MATTERS_DIR.is_dir() or not SESSION_KEY.fullmatch(seen_key):
        return
    try:
        if session_id == OWNER_PATH.read_text().strip():
            return  # the monitor session hears about matter changes from the poller
    except FileNotFoundError:
        pass

    matters = related_matters(load_matters(), session_id, branch_ticket(str(payload.get("cwd") or os.getcwd())))
    if not matters:
        return
    seen_path = SEEN_DIR / f"{seen_key}.json"
    try:
        seen = json.loads(seen_path.read_text())
    except (OSError, ValueError):
        seen = {}
    recent_since = (dt.datetime.now() - dt.timedelta(days=RECENT_DAYS)).strftime("%Y-%m-%dT%H:%M")
    context, new_seen = build_context(matters, seen, session_id, recent_since)
    if new_seen != seen:
        SEEN_DIR.mkdir(exist_ok=True)
        seen_path.write_text(json.dumps(new_seen, ensure_ascii=False))
    if context:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": context}},
                         ensure_ascii=False))


if __name__ == "__main__":
    main()
