@AGENTS.md

# Slack 监控会话

这个目录的监控会话负责收 Slack、分诊、回复和派活。它不依赖对话记忆：做法写在 `rules/`，状态记在 `matters/` 和 `data/`，删掉旧会话、在这个目录新开一个，按下面做就能接着干。

## 新会话启动时

第一次用、换了机器、搬过目录、hook 没生效或依赖缺了，先用 `init-slack-workspace` skill 把目录补齐，它最后会接着走下面几步。

1. SessionStart hook `.claude/hooks/ensure_slack_poller.py` 处理 poller：`data/.slack-poller.owner` 记的监控会话还在，就不接管，只提示一句；它已经不在了（删掉或关掉），本会话就拉起 poller，成为新的监控会话。用户要本会话当监控会话、而 poller 挂在另一个还活着的会话上时，在本目录跑 `CLAUDE_PROJECT_DIR="$PWD" python3 -I .claude/hooks/ensure_slack_poller.py --take-over`。一定要用 Bash 工具跑，另开的终端里没有本会话的 socket，推不进来。
   成为监控会话后，再用 Bash 工具的 `run_in_background` 跑一次 `CLAUDE_PROJECT_DIR="$PWD" exec python3 -I .claude/hooks/ensure_slack_poller.py --foreground`（要接管别的会话时同时加 `--take-over`）：它停掉 hook 拉起的 poller，换成本会话自己的后台任务来跑，会话就一直算在工作，app 不会把推送压着不处理；poller 退出时会话也会收到通知，收到后照这条命令重新拉起。
2. SessionStart hook `.claude/hooks/matters_digest.py` 把所有在跟事项的进度带进来，每件一行；要细节读 `matters/<id>.json`。
3. 成为监控会话后跑一次 `slack-monitor-doctor` skill：核对 poller、读完 `rules/slack-monitor.md`、核对看板卡和事项里的 session。之后收到 `[slack-poller]` 开头的推送，按 `rules/slack-monitor.md`「收到推送后」处理。

只做维护（改脚本、改规则、看数据）的会话不处理推送。

## 排障

- 设置页 http://127.0.0.1:8765 ，状态 `/status.json`，日志 `data/slack_poller.log`。
- 设置页打不开：在监控会话里重跑上面第 1 步的命令（不带 `--take-over`）。
- 弹出「监控会话没在收 Slack 推送」的通知、或设置页状态显示「监控会话 N 分钟没收下推送」：会话长时间没人看时，app 会把推给它的消息压着不处理。打开监控会话，压着的推送会按顺序接着处理，不会丢；再确认 poller 是本会话的后台任务（上面第 1 步的 `--foreground`），不是就照那条命令重新拉起。判断依据：UserPromptSubmit hook 每收下一条 `[slack-poller]` 推送就把时间写进 `data/.slack-poller.consumed`，poller 发现最新一次推送超过 10 分钟还没被收下，就弹通知。
- 日志里出现「需要重新登录」，或者从没登录过：用户在本目录跑 `node monitor/slack_login.mjs`，在弹出的 Chrome 里自己登录（cookie 存进 macOS Keychain，服务 `slack-session-monitor`），再在设置页点「重连」。
- 不确定缺了什么：`python3 -I .claude/skills/init-slack-workspace/init_workspace.py --check` 逐项列出目录、hook、依赖、登录和 poller 的状态。
- 测试：`cd monitor && python3 -m unittest discover -p 'test_*.py'`，`node --test`。
