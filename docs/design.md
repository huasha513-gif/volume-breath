# 设计说明（v0）

## 目标

让别人也能装上"分卷呼吸"：长会话里不靠 Claude Code 自带的有损压缩，而是把最老的一段原话写成结构化的"卷"，旧卷一字不改，回忆块接回会话。

## 官方可用的口子（实测/查文档）

| 口子 | 能做什么 | 不能做什么 |
|---|---|---|
| `hooks/hooks.json`（`${CLAUDE_PLUGIN_ROOT}`） | SessionStart / UserPromptSubmit / PostToolUse / Stop / PreCompact 等事件，stdin 给 JSON：`session_id`、`transcript_path`、`cwd`、`prompt`、`source`、`trigger` | — |
| 钩子输出 `systemMessage` | 在屏上给人看一行字 | 不进模型上下文 |
| `decision:"block"` + `reason` | 拦下一次 UserPromptSubmit（理由显示给人，不花模型一轮）；拦下自动 PreCompact | 不能替换压缩摘要（**没有** `customSummary` 之类的口子） |
| PreCompact | 拦自动压缩，或（CC ≥ 2.1.280）补一段纯文本压缩指令 | 不能换摘要 |
| SessionEnd | 会话结束时跑 | 预算只有约 1.5 秒，来不及接回 |
| `idleCompaction:false`（settings） | 关空闲自动压缩 | — |
| `claude plugin validate / marketplace add / install / list` | 打包安装 | 安装时不能执行任何代码（所以体检放在第一次 SessionStart） |
| `CLAUDE_CODE_EXECPATH`（钩子环境） | 知道启动本会话的是哪个 claude 可执行文件 | — |
| `claude -p --resume <id>` / `/resume <id>` | 重新读档（从会话文件重建上下文） | — |

## 选定的办法

没有任何官方口子能直接替换压缩摘要，所以接回 = **往会话文件末尾追加两行 + 重新读档**：

1. 一行 `compact_boundary`（带 `preservedSegment`，指明保留哪一段原话）；
2. 一行 `isCompactSummary` 记录，正文是"回忆块"。

追加前核对备份 sha 和前缀 sha；用 O_APPEND；追加后整份用 CC 自己的链解析方式重新解析，链必须是"分界线 + 回忆块 + 保留名单"，不对就截回。撤销 = 会话文件大小还等于追加后大小时截回 + 卷册还原。

接回只认放行（0.2.6）：回忆写好 + 核账兵交回 + 窗跑 `breath ready`（时间戳在这一程开始之后）+ 窗空闲，没有等待上限；放行前引擎往窗里递开始纸条、找人纸条（报了整理好了后 15/30 分钟对方没说话）、兜底纸条（用量到 `fallback_tokens`）；接回后递完成纸条让窗自己开口。程序只递纸条，不发短信不打电话。

重新读档只有 tmux 一种（0.2.5 起拿掉了手动模式）：后台工作进程看窗格空闲（连续两次）→ 输入框打 `/resume <id>`（不回车）→ 追加 → 回车；成没成由钩子在下一次真请求之后按真用量核（`graft_check`），不再往窗里敲 `/context`。不在 tmux 里（`TMUX`、`TMUX_PANE` 缺一个，或找不到 tmux）钩子什么都不做，只在开窗和 doctor 里说一句。

状态放 `<数据目录>/state/<session_id>.json`（阶段：starting / writing / ready / grafting / done / failed / asking）。

## 为什么是"哨兵 + 后台工作进程"

写一卷要十几秒到几分钟，钩子预算装不下；Stop 钩子只负责：看用量、叫起工作进程（`start_new_session`，日志在 `logs/`）、读状态、给人提示。工作进程里的内层 `claude -p` 带 `VOLUME_BREATH_INNER=1`，钩子见到就直接放行，避免递归。

## 写卷

直调 `claude -p --no-session-persistence --safe-mode --tools "" --append-system-prompt <人设 + 摘要词 + 五栏规则>`。摘要词 v1.3.1 里没有任何专有人名和具体事件，对人统一称"对方"（`human_label` 可换）。程序核：字数上限、禁词（配置）、④⑤逐字对原话、引号、来源标签 `[原话]/[见到]/[推测]`、取代标记、更正账、"最近我们怎么样"一行；接口拒绝重试 2 次；核不过的按原话改一轮。

## 从原型带过来时去掉的东西

原型是一套自用脚本。搬进插件时：人名、称呼、端口、窗口名、聊天推送、短信/电话一律不带；待办本变成可选配置（没有就跳过）；"等对方在场再接回"变成"放行才接回"（窗跑 `breath ready` 放行，见 README 的流程一节）；人设文件走配置（`persona_files`，只读）；禁词表走配置（`banned_words`，缺省空）；所有阈值走配置。

## v0 没做

- "整个会话从头重新分卷"（只做从现在起，旧式摘要原样收成第 1 卷）。
- 钩子里读不到"我是不是正处在交互式界面"，所以只看 `TMUX` 和 `TMUX_PANE` 两个环境变量（都在才算在 tmux 里）。

## 合一以后的分层（2026-11）

- `lib/core.py` 内核：切点、写卷、核对、卷册、归档、回忆块、追加和截回。格式相关的东西只问 `Dialect`（本子写法）。
- `lib/vb_flow.py` 流程规矩：放行、找人的钟、兜底线/强制线、接回成没成、滚动补卷留多少、写失败以后。只有判断，不碰终端和会话文件。
- `lib/vb_notes.py` + `words/notes/`：递给窗的纸条叫什么、文案、长度守法。
- `lib/vb_load.py`：把内核当库装进来（换称呼、换几个字面常数），别的壳（常驻进程、自己的脚本）用它拿到同一份内核。
- `lib/engine.py` / `lib/hook.py`：Claude Code 插件这一种跑法（钩子 + 后台进程）。

这一版起的几条规矩：保留段里的会话开场包不进保留名单（`drop_open_pack`，实测 2.1.281 / 2.1.332 读档都认名单，少发约 3.7 万）；
接回后不再往窗里敲 `/context`，成没成由钩子在下一次真请求之后按真用量核（`graft_check`）；核原话时全角半角标点算同一个、卷里换回原话的写法；
选不出理想切点时四档兜底（`cut_tiers`）。
