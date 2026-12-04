# claude-slack-monitor：Slack 监控会话的工作目录

这个目录放监控用的脚本、规则和数据，给所有 session 共用。监控会话（id 记在 `data/.slack-poller.owner`）负责收 Slack、分诊、派活；各个需求的开发 session 在别的 workspace 里干活。session 之间不靠对话记忆同步状态，都读写这个目录里的文件。

## 目录

| 位置 | 内容 | 谁写 |
|---|---|---|
| `matters/<id>.json` | 每件在跟的事一份：谁在做、相关 thread 和 PR、在等谁、发生过什么 | 监控会话，以及这件事 `sessions` 里的 session |
| `matters/archive/` | 归档的事项，见下面「时间和归档」 | poller |
| `matters/attachments/<id>/` | 某件事的附件（时间线、payload 这类） | 做这件事的 session |
| `rules/slack-monitor.md` | 监控会话的流程，按自己的习惯改 | 用户确认后改 |
| `rules/slack-monitor-rules.md` | 监控会话学到的处理规则，一行一条 | 监控会话；设置页「规则」也能改 |
| `monitor/` | poller（`slack_poller.py`）、收发 Slack 的 node 脚本（`slack_send.mjs` 等）、配置示例、测试、`node_modules` | 改代码时改 |
| `data/` | 运行数据：设置页配置 `slack-poller-config.json`、poller 状态 `slack-poller-state.json`、扫 session 的水位 `slack-monitor-state.json`、收发记录 `slack-activity-log.jsonl`、日志 `slack_poller.log`、Slack 水位 `.gabriel-state/`、poller 的 pid / socket / 监控会话 id / 推送最近被收下的时间（`.slack-poller.*`）、各 session 读到哪条事项记录（`.matter-seen/`） | poller、设置页、监控会话 |
| `.claude/hooks/` | 启动 poller、注入规则和事项进度的 hook | 改代码时改 |
| `.claude/skills/` | 本目录专用的 skill：`init-slack-workspace`（初始化，带脚本）、`slack-monitor-doctor`（监控会话自检） | 改代码时改 |
| `slack-todo/` | Claude Code mod：侧边的待办看板和监控总览 | 改代码时改 |

## 事项文件 `matters/<id>.json`

`id` 用 ticket 号（`PROJ-123`），没有 ticket 的用短的英文 slug（`checkout-timeout`），文件名和 `id` 一致。

```json
{
  "id": "PROJ-123",
  "title": "退款金额算错",
  "status": "active",
  "sessions": {"local_<id>": "后端开发，PR app#42"},
  "people": {"Alice": "QA", "Bob": "PM"},
  "threads": {"C0123ABCD/1700000000.000000": "需求讨论（PM Bob）"},
  "prs": {"acme/app#42": "后端 → release/1.2"},
  "follow_up": null,
  "board_source": null,
  "notes": "对接人、定下来的口径这类现在还成立的背景",
  "updated_at": "2026-11-30T17:20",
  "updated_by": "local_<id>",
  "log": [{"at": "2026-11-30T17:20", "by": "local_<id>", "text": "PR 部署到测试环境，等 Alice 复测"}]
}
```

- `status`：`active` 或 `done`。
- `sessions`：session id → 它在这件事里负责什么。
- `people`：跟这件事有关的同事，Slack 显示名 → 角色。
- `threads`：`<channel_id>/<thread_ts>` → 这个 thread 在讨论什么；只知道频道名时写频道名。
- `follow_up`：在等别人回复或动手时填，字段见 `rules/slack-monitor.md`「要跟进的事」；不等人时是 `null`。
- `board_source`：这件事放在待办看板上、还在等用户点的那张卡的 source；没有就是 `null`。
- `notes`：现在还成立的背景，过时了就改掉。
- `log`：只追加，不改旧条目。

### 什么时候更新

做这件事的 session 碰到下面任一情况，当场更新这个文件：开了或合了 PR、部署了测试环境、方案或范围变了、开始等某人（填 `follow_up`）、等的人回了、开了子 session（加进 `sessions`）、做完了（`status` 改成 `done`）。

更新时改对应字段，在 `log` 末尾追加一条，`text` 用一句话写发生了什么、下一步谁做什么；`at` 用当前时间（`YYYY-MM-DDTHH:MM`），`by` 用自己的 session id（`echo $CLAUDE_CODE_HOST_SESSION_ID`），同时把 `updated_at`、`updated_by` 改成同样的值。用 Edit 改；Edit 报文件被改过时，重新读一遍再改，不整文件覆盖。

### 怎么知道别人改了

- 监控会话：poller 每分钟看一遍 `matters/`，`updated_by` 不是监控会话的改动，在工作时间推一条 `[slack-poller] HH:MM 事项变更`，按 `rules/slack-monitor.md`「事项变更」处理。
- 其他 session：UserPromptSubmit hook `.claude/hooks/matter_context.py` 在每轮开始时，把这个 session 相关事项里别人新追加的 `log` 带进来。相关指 `sessions` 里有这个 session，或者当前 git 分支名里的 ticket 号（`jc/proj-123` 里的 `PROJ-123`）就是事项 `id`。
- 要对方马上知道的（比如等它复测），改完文件再用 SendMessage 叫它。文件是记录，消息只是提醒。

### 时间和归档

过时的事不能再被拿出来当现状说，所以每件事都按时间收起来：

- poller 每天把两种事项挪进 `matters/archive/<updated_at 的年月>/`，挪之前在 `log` 末尾记一条原因：`status` 是 `done` 且 2 天没有更新的；`active` 但 14 天没人更新的。
- 归档的事项不再推送，hook 也不带进任何 session，`matters/*.json` 的 grep 也搜不到。新消息又提到一件已归档的事，先 `grep -rl` 到 `matters/archive/` 找到它，把文件挪回 `matters/`，追加一条 `log` 说明为什么重新跟，同时更新 `updated_at`，再照常处理。
- session 第一次碰到一件事时，hook 只带最近 7 天内的最多 3 条 `log`。更早的记录还在文件里，要背景时自己读，引用之前先核对现在是否仍然成立。
- 零散的备注也写成事项文件（或者写进相关事项的 `notes`），不另外找地方存，这样到了时间会被一起归档。

### 找一件事

监控会话每条新消息推送都带着 active 事项的清单，每件一行，列出人员、thread、PR、session 和最近进展，按语义对上是哪件事（见 `rules/slack-monitor.md`「收到推送后」）。清单里对不上，或者要找归档的，再 grep：

```bash
grep -rl --include='*.json' '<ticket 号、PR 号、人名或 thread_ts>' matters/
```

## 规则写在哪

- 个人通用的工作规则：`~/.claude/CLAUDE.md`。
- 这个目录的文件约定：本文件。
- 监控会话的流程：`rules/slack-monitor.md`。监控会话学到的处理规则：`rules/slack-monitor-rules.md`，每次推送由 hook 注入。只在一段时间内有效的规则，行首写 `【到 YYYY-MM-DD 为止】`，过了这天 hook 就不再注入，并提醒删掉。
- memory 只放事实（某个系统怎么工作、某次定下来的结论），不放「以后碰到 X 怎么做」，这类写进 `rules/slack-monitor-rules.md`。
