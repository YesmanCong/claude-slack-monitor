"""Bring this workspace to a state a monitor session can start from, and report what is still missing.

Safe to rerun: each step checks first and only adds what is absent. `--check` reports without changing anything.
What only the user can do (logging in to Slack) and what needs the calling session (starting the poller on its
socket) are reported, never attempted.
"""
import argparse
import datetime as dt
import importlib.util
import json
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

WORKSPACE = Path(__file__).resolve().parents[3]
MONITOR_DIR = WORKSPACE / "monitor"
DATA_DIR = WORKSPACE / "data"
SHARED_SETTINGS = WORKSPACE / ".claude" / "settings.json"
PROJECT_SETTINGS = WORKSPACE / ".claude" / "settings.local.json"
GLOBAL_SETTINGS = Path.home() / ".claude" / "settings.json"
MATTER_CONTEXT_HOOK = WORKSPACE / ".claude" / "hooks" / "matter_context.py"
REQUIRED_FILES = ["AGENTS.md", "CLAUDE.md", "rules/slack-monitor.md", "monitor/slack_poller.py"]
DIRECTORIES = ["data", "rules", "matters/archive", "matters/attachments"]


def build_project_hooks():
    def hook(script, timeout=10):
        return {"type": "command", "command": f'python3 -I "$CLAUDE_PROJECT_DIR/.claude/hooks/{script}"', "timeout": timeout}

    return {
        "SessionStart": [{"hooks": [hook("ensure_slack_poller.py", 20), hook("matters_digest.py")]}],
        "UserPromptSubmit": [{"hooks": [hook("slack_todo_reminder.py"), hook("slack_task_log.py")]}],
        "Stop": [{"hooks": [hook("slack_task_log.py")]}],
        "PostToolUse": [{"matcher": "SendMessage|mcp__ccd_session_mgmt__send_message",
                         "hooks": [hook("slack_task_log.py")]}],
    }


def merge_hooks(settings, wanted, shared=None):
    """Add each wanted hook command missing from both settings and the shared settings under the same event;
    returns the commands added."""
    hooks = settings.setdefault("hooks", {})
    added = []
    for event, groups in wanted.items():
        present = {h.get("command") for source in (hooks, (shared or {}).get("hooks", {}))
                   for g in source.get(event, []) for h in g.get("hooks", [])}
        for group in groups:
            missing = [h for h in group["hooks"] if h["command"] not in present]
            if missing:
                hooks.setdefault(event, []).append({**group, "hooks": missing})
                added += [f"{event}: {h['command']}" for h in missing]
    return added


def point_matter_context_hook(settings, command):
    """Register matter_context.py for every session, replacing an entry left by an earlier location of this workspace."""
    groups = settings.setdefault("hooks", {}).setdefault("UserPromptSubmit", [])
    for group in groups:
        for h in group.get("hooks", []):
            if "matter_context.py" in str(h.get("command", "")):
                if h["command"] == command:
                    return None
                old, h["command"] = h["command"], command
                return f"把路径从 {old} 改成 {command}"
    groups.append({"hooks": [{"type": "command", "command": command, "timeout": 5}]})
    return f"注册 {command}"


def write_settings(path, settings, apply):
    if not apply:
        return ""
    backup = ""
    if path.exists():
        backup = path.with_name(f"{path.name}.bak-{dt.datetime.now():%Y%m%d%H%M%S}")
        shutil.copy2(path, backup)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(settings, ensure_ascii=False, indent=2) + "\n")
    return f"（原文件备份在 {backup}）" if backup else ""


def read_settings(path):
    try:
        return json.loads(path.read_text())
    except FileNotFoundError:
        return {}


def load_poller():
    spec = importlib.util.spec_from_file_location("slack_poller", MONITOR_DIR / "slack_poller.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def check_channel(poller, apply, report):
    """Walk the active receiving channel's setup steps from the settings page, running the ones that need no user."""
    runnable = {"npm install": ["npm", "ci"], "bash slk/build.sh": ["bash", "slk/build.sh"]}
    cfg = poller.load_json(poller.CONFIG_PATH, poller.DEFAULT_CONFIG)
    backend = cfg["slack_backend"]
    for _ in range(len(runnable) + 1):
        channel = poller.check_channels(cfg)[backend]
        steps = channel["steps"][:-1]  # the last step is the live connection, which belongs to the running poller
        pending = [(label, how, command) for done, label, how, command in steps if not done]
        if not pending or not apply or pending[0][2] not in runnable:
            break
        label, _, command = pending[0]
        ran = " ".join(runnable[command])
        result = subprocess.run(runnable[command], cwd=MONITOR_DIR)
        if result.returncode != 0:
            report("✗", f"渠道 {backend}：{label}", f"`cd monitor && {ran}` 失败（exit {result.returncode}）")
            return
        report("✓", f"渠道 {backend}：{label}", f"跑了 `cd monitor && {ran}`")
    for label, how, command in pending:
        report("✗", f"渠道 {backend}：{label}", f"{how}：`cd monitor && {command}`" if command else how)
    if not pending:
        report("✓", f"渠道 {backend}", "依赖和登录都在")


def check_poller(poller, report):
    owner = DATA_DIR / ".slack-poller.owner"
    owner_id = owner.read_text().strip() if owner.exists() else ""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{poller.PORT}/status.json", timeout=3) as resp:
            state = json.load(resp).get("state")
    except (OSError, ValueError):
        state = None
    if state == "connected":
        report("✓", "poller", f"在跑，已连上 Slack，监控会话 {owner_id or '未记录'}")
    else:
        report("✗", "poller", f"状态 {state or '没在跑'}，监控会话 {owner_id or '未记录'}；"
                              "按 CLAUDE.md「新会话启动时」第 1 步在监控会话里用 --foreground 拉起")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="只检查，不改任何东西")
    apply = not parser.parse_args().check
    failed = []

    def report(mark, item, note):
        print(f"{mark} {item}：{note}")
        if mark == "✗":
            failed.append(item)

    missing = [f for f in REQUIRED_FILES if not (WORKSPACE / f).is_file()]
    if missing:
        report("✗", "核心文件", f"缺 {', '.join(missing)}，这个目录不完整，先从备份恢复")
        return 1
    for tool in ("python3", "node", "npm"):
        if not shutil.which(tool):
            report("✗", tool, "没装")
    if failed:
        return 1

    absent = [d for d in DIRECTORIES if not (WORKSPACE / d).is_dir()]
    if not absent:
        report("✓", "目录", "齐全")
    elif apply:
        for d in absent:
            (WORKSPACE / d).mkdir(parents=True)
        report("✓", "目录", f"建了 {', '.join(absent)}")
    else:
        report("✗", "目录", f"缺 {', '.join(absent)}")

    settings = read_settings(PROJECT_SETTINGS)
    added = merge_hooks(settings, build_project_hooks(), read_settings(SHARED_SETTINGS))
    if added:
        note = write_settings(PROJECT_SETTINGS, settings, apply)
        report("✓" if apply else "✗", "项目 hook（.claude/settings.local.json）",
               ("加上了 " if apply else "缺 ") + "；".join(added) + note)
    else:
        report("✓", "项目 hook（.claude/settings.local.json）", "齐全")

    settings = read_settings(GLOBAL_SETTINGS)
    change = point_matter_context_hook(settings, f"python3 -I {MATTER_CONTEXT_HOOK}")
    if change:
        note = write_settings(GLOBAL_SETTINGS, settings, apply)
        report("✓" if apply else "✗", f"全局 hook matter_context（{GLOBAL_SETTINGS}）",
               ("已" if apply else "待") + change + note)
    else:
        report("✓", f"全局 hook matter_context（{GLOBAL_SETTINGS}）", "已注册")

    poller = load_poller()
    check_channel(poller, apply, report)
    check_poller(poller, report)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
