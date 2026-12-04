---
name: slack-monitor-doctor
description: Slack 监控会话的 doctor：检查 poller 有没有推到当前会话、重新读处理流程、核对看板卡和事项文件里的 session。新开的监控会话启动后、会话 clear / compact 之后接着监控、推送收不到、用户说 doctor 时用。
---

# Slack 监控 doctor

监控目录（下文的 `$DIR`）：这个 skill 所在 workspace 的根目录，也就是 `.claude/skills/` 往上两级。目录结构和事项文件格式见 `$DIR/AGENTS.md`。

五步都要做完再汇报。能自己修的直接修，修完写进汇报。

## 1. poller 推到的是不是这个会话

```bash
cd "$DIR"
cat data/.slack-poller.pid data/.slack-poller.socket data/.slack-poller.owner; echo
echo "$CLAUDE_CODE_MESSAGING_SOCKET $CLAUDE_CODE_HOST_SESSION_ID"
ps -p "$(cut -c1-10 data/.slack-poller.pid)" -o pid,command
pgrep -fl slack_source.mjs
curl -s -m 3 http://127.0.0.1:8765/status.json
tail -20 data/slack_poller.log
```

满足下面五条才算正常：pid 还活着；`data/.slack-poller.socket` 和 `$CLAUDE_CODE_MESSAGING_SOCKET` 一样；`data/.slack-poller.owner` 和 `$CLAUDE_CODE_HOST_SESSION_ID` 一样；`/status.json` 的 `state` 是 `connected`；日志最后一条状态是「已连上 Slack」。

- 进程不在、socket 对不上、设置页打不开，或者 poller 不是本会话的后台任务（会话重启、hook 重新拉起过）：在 `$DIR` 里用 Bash 工具的 `run_in_background` 跑 `CLAUDE_PROJECT_DIR="$PWD" exec python3 -I .claude/hooks/ensure_slack_poller.py --foreground`，跑完把五条再查一遍。poller 要挂在本会话的后台任务上，会话才一直算在工作，app 不会把推送压着不处理。另开的终端里拿不到这个会话的 socket，不能在那里跑。
- 它提示另一个监控会话还在：用户说了要这个会话当监控会话，就加 `--take-over` 再跑；没说就在汇报里写明是哪个会话，问用户。
- 日志里出现「需要重新登录」：自己修不了。让用户在 `$DIR` 里跑 `node monitor/slack_login.mjs`，在弹出来的 Chrome 里登录，然后在设置页点「重连」。
- 日志前面有 `ENOTFOUND` 或握手超时，但最后已经连上：这是之前断过网，gabriel-slack 会补拉断网期间的消息。在汇报里写一句就行，不用处理。

## 2. 重新读处理流程

把 `$DIR/rules/slack-monitor.md` 完整读一遍。之后收到 `[slack-poller]` 推送，都按它「收到推送后」那一节处理。这一步读完才算完成，只看目录不算。

## 3. 看板卡和跟进

`grep -l '"board_source": "' $DIR/matters/*.json` 和 `grep -l '"follow_up": {' $DIR/matters/*.json` 找出挂着看板卡、在等别人的事项。带 `board_source`（事项上的，或 `follow_up` 里的）的逐条用同一个 source 调一次 `add_todo` 查卡片状态，`status: ignored` 的当已结束，按 `rules/slack-monitor.md`「待办看板」清掉。`follow_up` 里 `scheduled_nudge.at` 已经过了的，按「跟进检查」去催。

## 4. 核对事项里的 session

1. 调 `mcp__ccd_session_mgmt__list_sessions`（`include_archived: true`，`limit: 80`）。
2. 每个 `status` 是 `active` 的事项，`sessions` 里每个 id 都要对一遍：
   - 已经归档或不存在的：用 `search_session_transcripts` 搜这个 ticket 号，看有没有接手它的 session。有就换成新的 id，没有就从 `sessions` 去掉。
   - session 现在的 `prNumber` 不在事项的 `prs` 里：用 `gh pr view <n> -R <repo> --json title,state,baseRefName` 查一下，补进 `prs`，写上用途、base 和状态。
3. 没有归档、挂着 PR 或标题里有 ticket 编号、又不在任何事项 `sessions` 里的 session，按 ticket 号找事项文件补进去；没有事项文件就按 `AGENTS.md` 新建一个。闲聊、工具配置这类 session 不建。
4. 改过的事项照 `AGENTS.md`「什么时候更新」在 `log` 追加一条，`updated_by` 写本会话 id。

做完的标准：每个 active 事项的 `sessions` 都对过一遍，所有没归档、挂着 PR 或 ticket 编号的 session，要么已经在某个事项里，要么在汇报里写明为什么不建。

## 5. 定时任务

调 `mcp__scheduled-tasks__list_scheduled_tasks`。如果有任务带 `notRead`、带 `waiting`，或者 `enabled` 是 false，写进汇报。再调一次 `CronList`，列出这个会话里的 cron。

## 汇报

用一张表，列是「项 / 状态 / 说明」，行是上面五步，每行一句话。核对事项那一行写清楚补了哪些、改了哪些（事项 id + session 标题 + PR 号）。最后单独一行写哪些没核对。
