"""SessionStart hook: keep slack_poller.py running and wired to this session's inbox.

The poller pushes into the session through CLAUDE_CODE_MESSAGING_SOCKET, which changes
every time Claude restarts. A poller left over from an earlier run still serves the
settings page but pushes into a dead socket, so it is restarted whenever the recorded
socket differs from the current one.

The session recorded in data/.slack-poller.owner is the monitor session. Another session opened in
this directory leaves the poller alone while the monitor session's socket still accepts connections;
once that session is gone (deleted or closed), the new session takes the poller over and becomes the
monitor session. `--take-over` makes the calling session the monitor session regardless.

`--foreground` replaces this process with the poller instead of detaching it. The monitor session runs it
through Bash `run_in_background`, so the poller is the session's own background task: the session counts as
busy while the poller runs and is told when the poller exits.
"""
import json
import os
import signal
import socket as unix_socket
import subprocess
import sys
import time
import urllib.request

PROJECT_DIR = os.environ.get("CLAUDE_PROJECT_DIR") or os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MONITOR_DIR = os.path.join(PROJECT_DIR, "monitor")
DATA_DIR = os.path.join(PROJECT_DIR, "data")
PID_FILE = os.path.join(DATA_DIR, ".slack-poller.pid")
SOCKET_FILE = os.path.join(DATA_DIR, ".slack-poller.socket")
OWNER_FILE = os.path.join(DATA_DIR, ".slack-poller.owner")
LOG_FILE = os.path.join(DATA_DIR, "slack_poller.log")
SETTINGS_URL = "http://127.0.0.1:8765"


def report(message):
    print(json.dumps({"systemMessage": message}, ensure_ascii=False))


def read(path):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return ""


def alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except (OSError, ValueError):
        return False


def socket_accepts(path):
    if not path:
        return False
    conn = unix_socket.socket(unix_socket.AF_UNIX, unix_socket.SOCK_STREAM)
    conn.settimeout(0.5)
    try:
        conn.connect(path)
        return True
    except OSError:
        return False
    finally:
        conn.close()


def poller_pids():
    out = subprocess.run(["pgrep", "-f", "slack_poller.py"], capture_output=True, text=True).stdout
    return [int(p) for p in out.split() if p.isdigit() and int(p) != os.getpid()]


def stop(pids):
    for pid in pids:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
    deadline = time.time() + 5
    while time.time() < deadline and any(alive(p) for p in pids):
        time.sleep(0.2)
    subprocess.run(["pkill", "-f", "slack_source.mjs"], capture_output=True)


def settings_page_up():
    try:
        with urllib.request.urlopen(SETTINGS_URL, timeout=1) as resp:
            return resp.status == 200
    except OSError:
        return False


def main():
    socket = os.environ.get("CLAUDE_CODE_MESSAGING_SOCKET", "")
    if not socket:
        report("Slack 监控没启动：这个会话没有 inbox socket")
        return

    recorded = read(PID_FILE)
    pid = int(recorded) if recorded.isdigit() else 0
    bound = read(SOCKET_FILE)
    me = os.environ.get("CLAUDE_CODE_HOST_SESSION_ID", "")
    owner = read(OWNER_FILE)
    foreground = "--foreground" in sys.argv
    if pid and alive(pid) and bound == socket and not foreground:
        return
    if me != owner and "--take-over" not in sys.argv and socket_accepts(bound):
        report(f"Slack 监控会话是 {owner}，它还在，这个会话不接管。要让这个会话当监控会话，"
               f"在这里跑 CLAUDE_PROJECT_DIR=\"$PWD\" python3 -I .claude/hooks/ensure_slack_poller.py --take-over")
        return
    if me and me != owner:
        with open(OWNER_FILE, "w") as f:
            f.write(me)

    stop(poller_pids())
    if foreground:
        with open(PID_FILE, "w") as f:
            f.write(str(os.getpid()))
        with open(SOCKET_FILE, "w") as f:
            f.write(socket)
        log = os.open(LOG_FILE, os.O_WRONLY | os.O_APPEND | os.O_CREAT)
        os.dup2(log, 1)
        os.dup2(log, 2)
        os.chdir(MONITOR_DIR)
        os.execv(sys.executable, [sys.executable, "-I", "slack_poller.py"])
    with open(LOG_FILE, "a") as log:
        proc = subprocess.Popen(
            [sys.executable, "-I", "slack_poller.py"],
            cwd=MONITOR_DIR,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    with open(PID_FILE, "w") as f:
        f.write(str(proc.pid))
    with open(SOCKET_FILE, "w") as f:
        f.write(socket)

    deadline = time.time() + 8
    while time.time() < deadline and proc.poll() is None and not settings_page_up():
        time.sleep(0.3)
    if proc.poll() is not None:
        report(f"Slack 监控启动失败，看 {LOG_FILE}")
    elif settings_page_up():
        report(f"Slack 监控已启动（pid {proc.pid}），这个会话是监控会话，设置页 {SETTINGS_URL}")
    else:
        report(f"Slack 监控已拉起（pid {proc.pid}），设置页还没响应，看 {LOG_FILE}")


if __name__ == "__main__":
    main()
