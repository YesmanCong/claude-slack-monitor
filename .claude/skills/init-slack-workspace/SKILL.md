---
name: init-slack-workspace
description: 初始化 Slack 监控目录（slack_workspace）：补目录、装依赖、注册项目和全局 hook、核对 Slack 登录，再把当前会话拉成监控会话并跑 doctor。换机器、搬了目录、删过 node_modules 或 settings、hook 没生效、用户说「初始化 workspace / 重新装一下监控」时用。
---

# 初始化 Slack 监控目录

目录结构和各文件的用途见 `AGENTS.md`，监控会话怎么启动见 `CLAUDE.md`「新会话启动时」。这个 skill 把一个缺东西的目录补到能按那一节启动的状态。

## 1. 跑初始化脚本

在监控目录里：

```bash
python3 -I .claude/skills/init-slack-workspace/init_workspace.py
```

每一行是一项检查，`✓` 是齐了或刚补上，`✗` 是还差、要照后面的说明做。脚本可以重复跑，只补缺的；加 `--check` 只看不改。它会：

- 建 `data/`、`rules/`、`matters/archive/`、`matters/attachments/`。
- 往 `.claude/settings.local.json` 补本目录的 hook（启动 poller、事项进度、推送规则、派活记录），已经写在 `.claude/settings.json` 里的不再加。
- 往 `~/.claude/settings.json` 的 UserPromptSubmit 注册 `matter_context.py`，所有 workspace 的会话都靠它看到事项文件的新记录；目录搬过就把旧路径改成新的。
- 按设置页「接收渠道」卡片上的步骤核对当前渠道：`npm ci`、`bash slk/build.sh` 直接跑，要登录的只报出来。
- 看 poller 是不是在跑、监控会话是谁。

改 settings 之前会把原文件备份成同目录的 `*.bak-<时间>`，要撤回就拿备份覆盖回去。

## 2. 处理 `✗`

- 「登录网页版 Slack」：用 `run_in_terminal` 在本目录跑 `node monitor/slack_login.mjs`，告诉用户在弹出的 Chrome 里自己登录；登录完再跑一次脚本确认这一项变成 `✓`。
- 「把工作区加进 slk」：同样在 Terminal 面板里跑，用户在弹出的选择器里选工作区。
- 核心文件缺失、`npm ci` 失败、python3 / node 没装：自己修不了的写进汇报，停在这一步。

## 3. 当监控会话

脚本最后一行 poller 是 `✗`，或者用户要这个会话当监控会话：照 `CLAUDE.md`「新会话启动时」第 1 步，用 Bash 工具的 `run_in_background` 跑 `--foreground` 那条命令；另一个监控会话还活着、用户又要换成这个会话时加 `--take-over`。只是修安装的维护会话不接管。

## 4. 跑 doctor

成为监控会话后调用 `slack-monitor-doctor` skill，它核对 poller 推送、重读流程、对齐事项文件。

## 汇报

一张表：项 / 状态 / 说明，行就是脚本输出的各项加上第 3、4 步。改了哪个 settings、备份在哪写在说明里；还要用户动手的单独列在表下面。
