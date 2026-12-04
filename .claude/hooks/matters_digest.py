"""SessionStart hook: give a session opened in this directory the current progress of every active matter, one line each.

A new or compacted session has no memory of earlier work; matters/ is where that state lives (AGENTS.md).
Each line also carries the people, threads, PRs and sessions of the matter, so the monitor session can tell which
matter a Slack message belongs to (slack_todo_reminder.py repeats the digest on every new-message push).
Archived matters are left out, and so is every log entry but the newest.
"""
import json
from pathlib import Path

MATTERS_DIR = Path(__file__).resolve().parents[2] / "matters"


def summarize(matter):
    parts = [f"{matter['id']} {matter.get('title', '')}"]
    for label, field in (("人", "people"), ("thread", "threads"), ("PR", "prs"), ("session", "sessions")):
        values = matter.get(field) or {}
        if values:
            parts.append(f"{label}：" + "、".join(f"{k}（{v}）" if field == "people" else k for k, v in values.items()))
    follow_up = matter.get("follow_up")
    if isinstance(follow_up, dict):
        parts.append(f"在等 {follow_up.get('waiting_on', '?')}：{str(follow_up.get('what', ''))[:80]}")
    if matter.get("board_source"):
        parts.append("看板上有卡在等用户")
    logs = [e for e in matter.get("log") or [] if isinstance(e, dict)]
    if logs:
        parts.append(f"{logs[-1].get('at', '')} {str(logs[-1].get('text', ''))[:80]}")
    return "- " + "｜".join(parts)


def build_digest(matters):
    active = sorted((m for m in matters if m.get("status") != "done"),
                    key=lambda m: str(m.get("updated_at", "")), reverse=True)
    if not active:
        return ""
    return "\n".join([f"目前在跟 {len(active)} 件事（matters/*.json，按最近更新排序；细节读对应文件，格式见 AGENTS.md）：",
                      *map(summarize, active)])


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


def main():
    digest = build_digest(load_matters())
    if digest:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": digest}},
                         ensure_ascii=False))


if __name__ == "__main__":
    main()
