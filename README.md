# volume-breath

**volume-breath is a Claude Code plugin for very long sessions. Instead of letting Claude Code's auto-compaction squash old conversation into one lossy summary, it writes the oldest segment as a structured "volume" (rules, promises, what happened day by day, the other party's verbatim words, numbers they set), checks the quotes and numbers against the transcript with code, appends the recall block to the session file and reloads it, so one session can keep going while the context window drops.** Older volumes are never rewritten and the original transcript stays intact; a graft can be undone (`/volume-breath:undo`). It needs Python 3 (standard library only) and Claude Code running inside tmux. Install with one line: `claude plugin marketplace add huasha513-gif/volume-breath && claude plugin install volume-breath@volume-breath-local`. MIT licensed. The full documentation below is in Chinese; a short English description is at the end of this file and the changelog is in English.

---

# volume-breath · 分卷呼吸（Claude Code 插件，0.2.58）

> **最近更新**：0.2.58 —— 新增只读的呼吸前体检 `breath preflight`（在复制件上空跑呼吸前半段，查坏行、切点、墙余量、写卷程序、窗格），首回呼吸的窗开工前先过体检，会话读不出或写卷程序找不到就不开。
> 0.2.56 —— 治"写回忆期间撞墙"：情感地标、周记、月记挪到接回以后补，接回只等新卷；开始线按窗口和上回实测增长自动往前挪；卷还没写好就撞墙，先发一声通知、写好立刻自己接回。200K 小窗也不会在写回忆时顶到墙。
> 0.2.54 —— 接回那一刻有人往框里打字，不再粘进 `/resume`（框里没发出去的半句会被清掉；正好夹进字就清掉重打）。
> 0.2.53 —— 接回那几秒从别处递进来的话不再粘进 `/resume`（以前话会被吞、接回失败）。
> 0.2.52 —— 接回等窗说完的硬顶从窗口的 92% 降到 90%。
>
> 上一版 0.2.51 —— 可以手动提前开一回呼吸（`/volume-breath:breathe` 或 `breath breathe`），离得太远会拒绝。
>
> 上一版 0.2.50 —— 切点时给“等接回这段时间窗里还会长”的量留出余量，接回后不再因此超目标。
>
> 上一版 0.2.49 —— 别的窗敲进来的帖子不再算你回过话；全是帖子的窗接回后不再超目标几万。
>
> 上一版 0.2.48 —— 待办卡在窗报“整理好了”时立刻发给你，不再等核账查完。
>
> 上一版 0.2.47 —— ①接回不再因为窗一直说话干等到快撞墙（等到顶就叫它停一下、立刻接回）。②待办卡可以由程序自己发给你（`todo_card_cmd`）。③空待办本也能出卡。④你回过话时纸条不再写“还没回”。
>
> 上一版 0.2.46 —— 剔除名单可以直接写**要忘掉的句子**：下一回呼吸时从会话、回忆卷、回忆块和备份里一起抹掉（只认一字不差的；换了说法的抹不到）。
>
> 上一版 0.2.45 —— 可以让呼吸**一开始就先告诉你**（`reach_start_cmd`），并在**不等你就往下走之前打一通电话**（`reach_call_cmd`），撞线再快也不会跳过。两个缺省都不开。
>
> 上一版 0.2.44 —— “定过的数”那一栏不再因为标签里的数字（比如版本号 4.5）判红、让整回呼吸停掉；引号里的原话照旧逐字核。
>
> 上一版 0.2.43 —— 归档卷编目录那一步不再被安全闸连着拦：①重写的纸条不再把上一回的回话贴回去；②回话里的 thinking 标签先剥掉再核；③几回都被拦就只为这一步换个模型试一回。
>
> 上一版 0.2.42 —— ①接回后的"开场包"不再低估：认同一门牌上一回的实测，没有记录按 9 万保底。②回忆块超顶时自动把最老的归档卷再收一档（只留没办完的和目录，原卷不动），不再只报"请本人看"。
>
> 上一版 0.2.41 —— ①新模型要更新的 Claude Code 才认时，写卷程序会自己找本机最新的、不认就换下一个，都不认才换备用模型；`doctor` 能查认不认。②呼吸补跑时已经过了兜底线，也先叫窗找对方一次、等几分钟再兜底。③可选 `fail_cmd`：呼吸没成时通知你（缺省不开）。
>
> 上一版 0.2.40 —— 回忆块可选加一节〔挂在心里的〕（`keep_in_mind_path`，缺省不开）：指向一个 jsonl 小账，一条一行、最多 8 条，身子安全类的永远摆，只读不写。
>
> 0.2.39 —— ①接回时核出的漏记，确定没办完的**直接补进滚动单表格**，纸条只说新补了哪几行（拿不准的照旧记进漏记那一处）；②`breath todo-view --new` 只列上回出表以后新加的行；③终端窄样式 `--narrow`。表格能不能左右滑着看，取决于你用什么页面看：网页聊天页一般可以，终端里会折行，在终端看的人可用窄样式（`todo_view_style: "narrow"`）。
>
> 上一版 0.2.38 —— **老待办本自动升成滚动本**：不用手工换。呼吸开工、整理待办之前，插件认出还没有"滚动单"的待办本就自己升：原本整份备份（同目录 `.bak_<日期>`），一条一张卡摆进滚动单，原文一字不改整段接到末尾【附录】，出一张对照表说清每一条去了哪；对不上账就不换，并在纸条里告诉你原因。事件和钩子照抄原行，不编；原本没记日期的标明。"做到哪/下一步"那一行和规矩速查节会抄到新本子最上面；不带年份的日期按离当天最近（最多晚 60 天）的年份认，将来的记成期限。开关 `todo_automigrate`（缺省开）。另修 `todo-view --session` 给门牌名时排错本子。
>
> 上一版 0.2.37 —— **待办滚动表**：新命令 `breath todo-view` 把待办本里"滚动单"排成一张表，一件一行，最新的在上，列是 编号｜日期（头一回记，年-月-日 周几 时:分）｜事件（一句话说清是什么事、为什么做）｜备注（等谁、卡在哪）｜钩子（她的原话片段+时刻，或卷号段号，凭它能翻回原话）。给对方看的表只摆**做到一半、①近一周（标起止日期）、②近两周逾期（第 8–14 天没办完）**，**③三周以上（第 15 天起）只留一句件数**；表头写各块件数，并跟上一回出表比（清掉几件、新加几件）。每回呼吸前、接回后都先出这张表：呼吸前的纸条先叫窗拿这一程对话自己把①②一件件过、说过做完的当场挪完结本，再报"整理好了"并把表原样贴给对方；接回后窗自己看表、一句话说各块件数、照表带对方往下走。**滚法由程序管**（`breath todo-roll`）：周三、周六表末尾提醒窗跟对方核②，每回处理 5 件（办掉／定期限／作废）；**处理满 5 件，程序每回从③里挑最老的 5 件滚进②**，②一圈一圈转；新状态"挂着·等谁"（`mark --how hold --who X`，等的人回了 `--how unhold`），挑件和自动滚都跳过它；每月月底提醒窗把③整块过一遍，每件要么提到①②、要么作废（挪进完结本，写"她 某日 作废"），要有说法。没有滚动单的窗不排、不提醒。
>
> 上一版 0.2.36 —— **核账兵照"滚动单"干活**：待办本里有一节标题含"滚动单"（表格行以 `| T-0001 |` 这样的编号开头）时，核账兵补漏只往表格里加一行（取下一个编号），不再往本子顶上塞散行；加之前先**去重**（滚动单、完结本里有同一件，换了说法也算，就只改那一行的"最近动静"）、先**判还成不成立**（会话里看得到已办完、已答过、对方已说不要的不加，拿不准的进"拿不准"清单）；进度流水之类的**过程性内容不进滚动单**，该留的接在待办本的"附录"里；能确定做完的整行原文挪进完结本。交回纸条第一行不变，后面多一行"去重并了 X 条｜判不成立没加 Y 条"，窗里的交回提示也会带上这两个数。没有滚动单的窗，核账兵一字不变。
>
> 再上一版 0.2.35 —— **接回时可以按一份人工名单删**：把会话里指定的几轮（连同里头的工具调用和读图）换成一行存根，从窗的脑子里真拿掉；回忆卷里也不写这几轮的原话。名单只能人工写，缺省没有名单文件就什么都不做（见下面"接回时按名单删"一节）。
>
> 更早 0.2.34 —— 五样：①**盖日期**：窗报"待办整理好了"时，程序在待办本最上面（标题之后、第一条之前）盖一行"理账·年月日 周几 时:分 呼吸那回理的（卷 N）；这一行以上是之后新记的"，一回只盖一次，只加一行别处不动（开关 `todo_stamp`，写法 `lang`）。②**月记/季记/年记**：周记之上再往上收——一个月过去满 14 天、那个月的周记都在，就收成月记；季、年同理；回忆块里被收的周记只剩一行"在月记 X 里"，引号逐字核对原卷，原卷不动（开关 `monthly_rollup`/`quarterly_rollup`/`yearly_rollup`）。③**背书考不出被周记收走的卷的题**：那些卷已经收成周记，考官原来还会从里面出题、考不出来；现在跳过。④**老事收一句**（配置 `todo_cleared_at`，缺省不收）：设了日子（如 "2026-12-21"，她清过待办的日子），回忆块里早于这个日子的归档卷、待办正本里对不上的旧事，每卷收成一行"另有 N 件老卷旧事，待办已清，不再摆（原文在原卷）"，原卷和待办本不动。⑤**接回报真用量**：接回后头一次真请求一来，屏上的核对结果第一行写"这回接回真用量 X 万（开工估 Y 万）"，并补一张【呼吸·接回用量】纸条随下一次钩子带进窗，叫窗下一句先告诉对方这个数（【呼吸·完成】纸条递出时真请求还没发生，数拿不到，所以放在核完之后补）。
>
> 0.2.33 —— 两处小修：①接回瘦身时，原件是备份拍下之后才写进会话的大工具结果不再换存根（备份里没有它，存根指空，核对必停），原样留着；切点估量也只数备份范围内的；核存根遇到这种明说。②纸条话术：核账兵交回那张写明"只认你问了'同意吗'以后对方亲口说的同意，呼吸开始前说过的话不算，没得到同意前别说我去接线了"；15/30 分钟找人两张写明用网页语音或短信找，别用电话线拨对方本人的号。
> 
> 0.2.32 —— 回忆块封顶：回忆块越写越大，现在有顶了（缺省按窗口大小的 8%，1m 窗 8 万 token）。超顶时程序先把能收的收了：①归档卷里没办完的事，在待办正本里对得硬的换成一行"→ 正本「原行开头…」"指针（`open_items_pointer`）；②老归档卷（整卷原文已不在眼前、满 3 天）按周收成周记，回忆块里只剩一行指到周记，周记收成时记 sha、下回开工校验被动过就报（`weekly_rollup`）；还超就只记岔路账，不自动砍。另有：程序每走一回不是正路的路记一行到卷册目录 `detours.jsonl`，接回时有就在【呼吸·完成】前面递一段【呼吸·岔路】，一次都没有不递（`detour_report`）；小本子——自己写给自己的一个 md，原文一字不碰摆在回忆块最前面（`always_note_path`，缺省指 `~/.claude/volume-breath/always/note.md`，**文件不存在就静默跳过，不报错**，所以没写小本子的人什么都不会变）；`keep_raw` / `graft_cap` / `cut_band` 缺省按窗口大小比例出，配置里自己写了的不动（`size_by_window`）。**这一版这些新开关缺省都开**（`detour_report`、`always_note_path`、`open_items_pointer`、`weekly_rollup`、`size_by_window`），连同 0.2.31 的 `note_via_hook`、`token_estimator`("cjk")、`think_deduct`("tokens")、`verify_usage`("first") 也改成缺省开；不想要哪个，配置里写回老值即可退回（`open_items_pointer`/`weekly_rollup`/`size_by_window`/`note_via_hook` = false、`always_note_path` = null、`token_estimator` = "flat"、`think_deduct` = "share"、`verify_usage` = "latest"）。周记原卷一字不改、引号里的原话一字不收；写周记的说明书在 `words/weekly_words.md`（`weekly_words` 可换）。`tools/weekly_backfill.py` 一次追平积压的周。
> 
> 0.2.31 —— ①纸条递不进窗不再丢：窗一直在忙或输入框里有字时，纸条不再试满次数就放过，而是放进待递队列，下一次钩子醒来（每个工具之后 / 对方下一句话 / 一轮结束）把它带进模型那一轮，开关 `note_via_hook`（0.2.32 起缺省开）；②接回后总量估得更准：回忆块按字符种类折 token、扣思考块按它自己的 token、体检取接回后头一次真请求的用量，三个开关 `token_estimator` / `think_deduct` / `verify_usage`（0.2.32 起缺省开新口径）；0.2.30 —— 回忆块可以选择瘦身（老卷目录每卷留几行、路径缩短、情感地标优先留最新），缺省都不变；0.2.29 —— 接回时大段工具输出可选换成短存根；0.2.28 —— 修了编号撞号时把新事误当成办完。每一版改了什么，全写在 [CHANGELOG.md](CHANGELOG.md)。

长会话越聊越长，Claude Code 自带的自动压缩会把前面的事一把揉成一段摘要：规矩、答应过的事、对方的原话、定过的数，都可能在里面走样。
这个插件换一种办法：**会话快满时，把最老的一段原话，用同一个模型直接写成一"卷"（五栏：规矩 / 答应的事 / 按天发生了什么 / 对方的原话 / 对方定过的数），程序逐字核对原话和数字；旧卷一字不改；然后把"回忆块"接回会话，让窗口降下来。** 一次叫一次"呼吸"。

> **必须在 tmux 里运行 Claude Code。** 不在 tmux 里，插件不会呼吸（只在开窗时和 `/volume-breath:doctor` 里说一句）。起法：
>
> ```bash
> tmux new -s work    # 然后在里面运行：claude
> ```

> 0.2.0：能装能跑，已在 Claude Code 2.1.281、2.1.329 和 2.1.332 上各跑通呼吸（写卷 → 接回 → 上下文下降 → 背书考）；0.2.0 新增的"呼吸前派兵查漏 / 自动建待办本"在全新空白安装的 2.1.281 上从头装起跑通过；0.2.3 又在真 tmux 窗里（全新空白安装、独立 tmux 套接字）走通了"窗报整理好了 → 起兵 → 兵的纸条递进窗 → 接回"，0.2.4 又在 2.1.332（提示建议开着）和 2.1.281 的真 tmux 窗里各整条走通一回，"看动静"兜底起兵走通过；0.2.5 起只留 tmux 一种用法；0.2.6 把 tmux 里的整条流程改成"放行了才接回"（见下面"一程呼吸，一步一步"），在 2.1.281 和 2.1.332 的真 tmux 窗里各跑过两遍（详见 `CHANGELOG.md`）。查漏兵的权限收窄（只带读写类工具、`dontAsk` 加放行规则、只能改两本账）只在全新空白安装、默认权限的 2.1.281 上实测过，其他版本没测。0.2.7 到 0.2.24 的改动（流程次序、找人、兜底、撞墙兜底等）逐条见 `CHANGELOG.md`；0.2.19 起的整轮检查见下面"撞墙兜底和 Claude Code 升级兼容"。下面"一程呼吸，一步一步"按 0.2.24 的代码现状写。限制见文末"已知坑"。

## 它做什么

| 部件 | 作用 |
|---|---|
| 哨兵（Stop / PostToolUse 钩子） | 每轮看一眼会话用量，到触发线就在后台叫起写卷 |
| 写卷 | 直调 `claude -p --no-session-persistence --tools ""`，带"摘要词 v1.5"（`words/summary_words.md`）。程序核：字数上限、禁词、④⑤逐字对原话、来源标签、取代标记、更正账、"最近我们怎么样"一行；遇到接口拒绝自动重试 |
| 卷册 | 新卷追加，最老的卷在超出门槛时整卷归档；旧卷不改 |
| 接回 | 备份 → 核对前缀 sha → 往会话文件末尾追加两行（分界线 + 回忆块）→ 整份重新解析核对，不对就截回 → 重新读档 |
| 背书考 | 一个没有任何记忆的无头 Sonnet 只读回忆块，答 8 道题（逐字对）；过线 6/8（题少时线 = 可出题数，少于 3 道不判） |
| 待办核对（P11） | 可选：新卷②里没办完的事跟待办本逐条对，对不上的记到卷册目录的 `gap_pending.md`。用你配的 `todo_book`；没配、而 `audit` 开着（缺省）时，第一回呼吸会自动建两本，**从第二回呼吸起**就拿自动建的那本来对；第一回（本子还没建）、或 `audit: false` 且没配时，静默跳过 |
| 老式卷 | 会话里已有的 CC 自带压缩摘要，第一次呼吸时原样收成"老式卷"，不丢 |

## 安装

需要：Claude Code（测过 2.1.281、2.1.329、2.1.332 和 2.1.346）、`python3`（测过 3.10，无第三方依赖）、可用的登录或 API key。

```bash
claude plugin marketplace add /path/to/breath_plugin
claude plugin install volume-breath@volume-breath-local
```

装完**重开一个会话**，第一次启动时会自动体检一次（见"体检"）。不装也可以直接试：`claude --plugin-dir /path/to/breath_plugin`。

## 推荐配置（全自动呼吸）

想让呼吸全自动、会话里不被别的压缩抢先，建议这样配：

1. **关掉空闲自动压缩**（必做）：在 `~/.claude/settings.json` 里设 `"idleCompaction": false`。空闲压缩会在你离开时把会话压成老式摘要，绕过呼吸。
2. **在 tmux 里开 Claude Code**（必须）：回忆写好、待办对完、对方说"可以接了"并放行后，由插件在窗口空闲时自动接回。不在 tmux 里不会呼吸。
3. **自动压缩（autoCompactEnabled）开着也行，当保险**：把 `trigger_tokens` 设在自动压缩线之前（缺省 88 万，适合 1M 窗口；200K 窗口建议开始线约 15–16 万、兜底不超过 17.6 万，见下），先呼吸、压缩就用不上；万一撞上，老式摘要会在下一次呼吸里原样收成一卷。体检（`doctor`）在它开着时会报一条 **[注意]**，那是提示、不是配错；想彻底只用呼吸，在 `/config` 里关掉 Auto-compact。
4. **`block_auto_compact`（缺省 `false`，不改）**：它是什么——设成 `true` 后，会话里 Claude Code 自己触发的"自动压缩"会在 PreCompact 钩子里被拦下（手动 `/compact` 不拦），上下文只由呼吸来管。好处——官方自动压缩不会抢在呼吸前面把原话揉成一段摘要，回忆卷里的原话和数字不会被它先动。风险——如果写卷失败、或一直没写成，而自动压缩又被拦着，会话就会涨到上限撞墙，没有退路。所以缺省不拦；只有你盯得住呼吸、愿意担这个风险时才开。

## 配置

一个 JSON：`<配置目录>/volume-breath/config.json`（配置目录 = `$CLAUDE_CONFIG_DIR` 或 `~/.claude`；也可用环境变量 `VOLUME_BREATH_CONFIG` 指到别处，`VOLUME_BREATH_HOME` 改整个数据目录）。缺的键用缺省。常用：

```json
{
  "trigger_tokens": 880000,
  "fallback_tokens": 900000,
  "keep_raw": 300000,
  "persona_files": ["<config>/CLAUDE.md", "<cwd>/CLAUDE.md"],
  "banned_words": [],
  "todo_book": null,
  "quiz": true
}
```

| 键 | 缺省 | 含义 |
|---|---|---|
| `trigger_tokens` | 880000 | 最近一轮的用量到这个数就呼吸（0.2.11 起用量按 CC 的算法：送入的 + 那一轮写出来的；测试可用 70000） |
| `fallback_tokens` | 900000 | 兜底线：用量到这儿、还没放行，再递一张兜底纸条叫窗把待办自己捋全、没问题就放行；0 = 不发 |
| `force_tokens` | 同 `fallback_tokens` | 0.2.11 强制线：回忆写好以后用量到这儿，或窗里出现 `Context limit reached`（撞墙了，窗说不了话也放不了行），就不再等放行和核账兵，直接接回；核账兵照跑，交回后照递给窗。0 = 不按用量强制，只看撞墙 |
| `keep_raw` | 300000 | 切点之后保留多少 token 的原话（估值） |
| `defer_extras` | true | 0.2.56：情感地标（重挑、这回归档卷挑的那几行）、周记、月/季/年记挪到接回以后在后台补，写进卷册、下回呼吸起用上；接回只等新卷写好、核对过、归档。实测这几步在小模型上要五六分钟，挪走以后写回忆期间少长一大截。false = 老样子 |
| `trigger_auto_reserve` | true | 0.2.56：开始线自动往前挪：墙（约窗口×0.92）减去"上回开始到接回又长了多少"×1.5（最多留窗口三成），比 `trigger_tokens` 低才用它；还没量过就照 `trigger_tokens`。1M 窗缺省几乎不动，200K 窗会提前开。false = 只认 `trigger_tokens` |
| `preflight_first` | true | 0.2.58：卷册一卷没有（首回呼吸）时，开工前现场体检一回（同 `breath preflight`，不算切点）；会话一条都读不出、写卷程序找不到就不开，发"没成"通知说为什么。墙余量不够只报不拦 |
| `preflight_targets` | [] | 0.2.58：`breath preflight --all` 额外体检的会话（钩子见不到的，比如别的程序自己管呼吸的窗）：`[{"name", "path", "sid"?, "volumes_dir"?, "window_tokens"?, "trigger_tokens"?, "plan"?}]` |
| `reach_text_s` / `reach_call_s` | 900 / 900 | 找人两步：窗报了"整理好了"（没配核账兵的从开始纸条算）后，对方这么多秒没在会话里说话递第一张纸条；再这么多秒再递第二张。程序只递纸条，不发短信不打电话 |
| `note_via_hook` / `note_hook_stop` / `note_hook_ttl_s` | true / "context" / 1800 | 0.2.31 加、0.2.32 起缺省开：纸条递不进输入框（窗在忙、框里有草稿）时，不再试满次数就放过，而是放进待递队列（`<数据目录>/state/<会话号>.mailbox/`），下一次钩子醒来——每个工具之后（PostToolUse）、对方下一句话（UserPromptSubmit）、一轮结束（Stop）——把它当 `additionalContext` 带进模型那一轮，屏上同时说一句【呼吸·补递】。窗空闲时仍是老路（往输入框打字），两条路同一张纸条只递一回。`note_hook_stop`：`"context"` = Stop 钩子用 `hookSpecificOutput.additionalContext`（新版 CC，不当错误显示）；`"block"` = `decision:block`+`reason`（老版 CC 也认，屏上显示成钩子拦截）；`"off"` = 一轮结束时不带。`note_hook_ttl_s`：队里的纸条最多等这么久，过了作废（移进 `expired/`，不删）。`note_via_hook: false` = 完全退回老样子 |
| `token_estimator` | "cjk" | 0.2.32 起缺省 `"cjk"`（0.2.31 加）：回忆块/新卷怎么估 token。`"flat"` = 老样子字数×0.8；`"cjk"` = 按字符种类折（汉字 1.28、英数 0.37、ASCII 标点 0.88、空白 0、其他 4.0），实测回忆块误差 <1%。同时管归档门槛里"现役卷合计"的估法 |
| `think_deduct` | "tokens" | 0.2.32 起缺省 `"tokens"`（0.2.31 加）：接回时"留下的原话"里扣思考块怎么扣。`"share"` = 老样子按字数占比；`"tokens"` = 按思考块自己的字符构成折 token（思考块多是英文，按占比会多扣）。开了 `count_thinking` 时不起作用 |
| `verify_usage` | "first" | 0.2.32 起缺省 `"first"`（0.2.31 加）：接回后核对用量（成败核对、固定量校正、体检【用量】）取哪一次。`"latest"` = 老样子取此刻最新一次；`"first"` = 取分界线之后头一次真请求（不含窗接回后自己干活长出来的部分） |
| `wait_reply_s` | 240 | 接回后递"完成"纸条，最多等窗自己开口多久 |
| `persona_files` | 见上 | 写卷时带上的规矩/人设文件（只读，一个都没有也能写）；`<config>` `<cwd>` 会替换 |
| `persona_max_chars` | 40000 | 0.2.13：人设最多带多少字（原来 6000 会把人设截掉，写出来不像本人） |
| `persona_sections` / `persona_anchor` | [] / null | 0.2.13：只取人设文件里这几个 `## 标题` 小节的整节原文（如 `["我是谁","我们的关系"]`）；`persona_anchor` 给了就从那一行往下找。空 = 整个文件 |
| `human_label` | "对方" | 0.2.13：怎么称呼对方——填名字、"他"、"她"或对方指定的称呼，填什么写什么；卷里、纸条里、核账兵的提示词里都跟着换。不填就是"对方"，不预设性别和关系 |
| `core_consts` | {} | 0.2.13 进阶：内核里几个顶层常数（栏目名等）整条换成你给的写法；只有旧卷按另一套栏目名写的才需要 |
| `todo_net_min` | 5 | 兜底网"看动静"的安静分钟数（见下面"呼吸前派兵查漏"）；**0 = 关掉兜底网**（只等窗自己报整理好了，不提醒、不替窗起兵）；没配 = 5 |
| `archive_max` | 2 | 0.2.25：一回呼吸最多归档几卷；归档被卡过、现役卷攒了一堆要追平时可以临时调大 |
| `archive_toc_keep` | 0 | 0.2.30（未发版）：回忆块里只有最近这么多个归档卷摆「一行一件事的目录」，更老的卷目录行换成一行「卷 X–Y 的目录在 <卷册>/archive/，要翻去读原卷」（②没办完的照留，卷头和整卷原文路径照留）；只数归档卷、现役卷不占名额；**0 = 每个归档卷都摆，跟以前字节一样**；改回 0 即退回 |
| `archive_toc_old_lines` | 0 | 0.2.30（未发版）：**需要 `archive_toc_keep`>0**。设 K 时，更老的归档卷不整卷拿掉目录，而是每卷最多留 K 行（带★的先留，不够再按段号均匀取），末尾写「这一卷目录共 n 行，其余在 archive/vol_NNNN.idx.md」；行数 ≤ K 的卷原样。0 = 老行为（整卷拿掉）。只在拼回忆块时挑，文件不动 |
| `archive_path_short` | false | 0.2.30（未发版）：true = 回忆块里归档卷卷头「整卷原文：<绝对路径>」只有第一个写全，第二个起写「同上目录/archive/vol_NNNN.md」 |
| `detour_report` | true | 0.2.32：岔路账。程序每走一回不是正路的路（纸条被丢/改走钩子、归档跳过/卡住、核对放过、估量差超一成、背书考没过、核账兵没跑成、周记写坏、指针对得软、小本子超长、块超顶……）记一行到 `<卷册>/detours.jsonl`；接回时有就在【呼吸·完成】前面递一段【呼吸·岔路】；一次都没有不递。false = 不递（照样记账） |
| `always_note_path` | `~/.claude/volume-breath/always/note.md` | 0.2.32：小本子，一个 md 文件，内容原文一字不碰摆在回忆块最前面。超 1500 字不摆、记一笔岔路账；**文件不存在 = 静默不摆（不报错、不记账）**；null 或 "" = 关。家里各窗可按窗另指各自的文件 |
| `open_items_pointer` | true | 0.2.32：回忆块里归档卷②没办完的事，在待办正本里对得硬的换成"→ 正本「原行开头…」"指针（程序生成；原卷、待办本不动）；对得软的原样留着、记岔路账。false = 不换 |
| `weekly_rollup` / `weekly_words` | true / null | 0.2.32：老归档卷（整卷原文已不在眼前、满 3 天）按周收成周记（一回一段、整周满 3 天才收，写完记 sha 进 `weekly_index.jsonl`，下回开工校验），回忆块里只剩一行指到周记；被动过的周记不用、记岔路账。`weekly_words` = 写周记的说明书，null = 插件自带 `words/weekly_words.md`。false = 不收 |
| `todo_automigrate` | true | 0.2.38：呼吸开工时把还没有"滚动单"的待办本自动升成滚动本（先备份、原文进附录、出对照表，对不上账不换）；false = 不动本子 |
| `keep_in_mind_path` | 空（不加） | 0.2.40：jsonl 小账路径，一行一条 `{"text","kind": safety/promise/care,"status": open/released,"touched","expires","until","her"}`；回忆块靠前摆一节〔挂在心里的〕，最多 8 条（safety 永远摆），只读不写 |
| `gap_to_table` | true | 0.2.39：接回时核出的漏记，确定没办完的直接补进滚动单表格；false = 全记进漏记那一处 |
| `todo_view_style` | "table" | 0.2.39：`breath todo-view` 的样子。"narrow" = 窄样式（事件截短、备注和钩子换行缩进），给没有网页、只在终端看的人；命令行 `--narrow` / `--wide` 临时切 |
| `todo_stamp` / `lang` | true / "zh" | 0.2.34：窗报待办整理好了时，在待办本最上面盖一行理账日期（一回一次）；`lang` 管那一行的写法（zh 中文星期 / en 英文） |
| `monthly_rollup` / `quarterly_rollup` / `yearly_rollup` | true | 0.2.34：周记之上收月记 / 季记 / 年记；没有周记时自然不触发 |
| `todo_cleared_at` | null | 0.2.34：待办被清过的日子（如 "2026-12-21"）；设了就把回忆块里早于这个日子的归档卷、待办正本里对不上的旧事每卷收成一行 |
| `size_by_window` / `window_tokens` / `block_cap_tokens` | true / null / null | 0.2.32：true = `block_cap_tokens`（回忆块顶）缺省取窗口×8%，`keep_raw`/`graft_cap`/`cut_band` 配置里没写才按窗口比例出（1m 窗 = 24 万/37 万/[0.5,1.1]）；窗口大小 `window_tokens` null = `trigger_tokens`÷0.88。超顶只收（指针→周记），还超只记岔路账，不自动砍。false = 不设顶、不改这几项 |
| `landmark_budget` / `landmark_mode` | null / "fill" | 0.2.30（未发版）：情感地标总字数预算（null = 用 `landmark_chars`，现值 2500）；`fill` = 满了就不再加新地标（现状），`recent` = 预算内优先留最新的，老的挤出去时原样追加进 `<卷册>/archive/landmarks_overflow.md`，一行不丢 |
| `archive_hold_on_missing` | false | 0.2.25：要归档的卷里有没办完的②在待办上找不到时——`false`：卷照样归档，那几件记进漏记、接回纸条点名请窗归位；`true`：老规矩，这一回整回不归档 |
| `health_check` | true | 0.2.25 体检：每回接回程序自己比一比，不对劲就在【呼吸·完成】前面写一段【呼吸·体检】点名（见下面"体检"）；`false` = 不查 |
| `count_thinking` | false | 0.2.27：估"留下的原话接回后占多少"时算不算思考块。重新读档后 Claude Code 不再把旧的思考块送进请求，缺省不算（同样的 `keep_raw` / `graft_cap` 下留下的真原话比以前多一成上下）；`true` = 老口径 |
| `health_archive_fail_runs` / `health_active_max` / `health_usage_over` / `health_think_share` | 2 / null / 0.10 / 0.10 | 体检的四个阈值：归档连续几回没归成；现役卷（不算老式卷）多过几卷（null = `archive_full_keep` + 3）；接回后真用量比估的多出多少比例；留下的原话里思考块占多少比例。各自设 0 = 那一样不查 |
| `fix_rounds` | 2 | 新卷核对不过时，照原话改几回（第一卷最长，1 回常不够） |
| `graft_settle_s` | 25 | 放行后、窗空闲了，接回前多等几秒让窗里那一轮说完；另外接回前 `grace_s`（缺省 3.5）秒会话文件还在长就不接 |
| `banned_words` | [] | 新卷里不许出现的词，出现就重写；缺省空 |
| `todo_book` / `todo_done` | null | 可选的待办文件。不配：`audit` 开着（缺省）就自动建两本（见下面"呼吸前派兵查漏"），待办核对从第二回呼吸起用自动建的那本；`audit: false` 且没配就跳过待办核对 |
| `book_key` | null | 可选的本子名：自动建的两本放 `<数据目录>/books/<book_key>/`；不设 = 照旧按项目目录。环境变量 `VOLUME_BREATH_BOOK_KEY` 优先。见下面"同一个目录开好几个会话" |
| `model` / `write_effort` / `index_effort` | 会话模型 / high / medium | 写卷用的模型和力度 |
| `open_pack_floor` | 90000 | 没有实测记录时开场包至少按这么多算（小窗口按窗口 9%）；0 = 不保底 |
| `block_cap_demote` | true | 回忆块超顶时自动把最老的归档卷再收一档 |
| `idx_fallback_model` | claude-sonnet-5-5 | 归档卷编目录几回都被拦时，只这一步换这个模型试一回；null = 不换 |
| `claude_bin` | 本机版本最高的 claude | 写卷调的可执行文件；写了就用它（0.2.41 起没写会自己找最新的） |
| `claude_search` | 几处常见安装位置 | 除 PATH 外还到哪里找 claude（通配路径列表） |
| `fallback_reach_wait_s` | 300 | 一上来就过了兜底线且还没找过人：先叫窗找对方，等这么久再兜底；0 = 不等 |
| `fallback_hard_tokens` | 自动 | 用量到这儿就不等了；缺省 = 兜底线到窗口顶的三成处 |
| `fail_cmd` | 不开 | 呼吸没成时跑的命令（列表，`{text}` `{why}` `{label}` 会替换） |
| `fail_cmd_gap_s` | 3600 | 同一会话多久内只跑一次 `fail_cmd` |
| `reach_start_cmd` | 不开 | 开始呼吸那一刻跑一次（比如发短信） |
| `reach_call_cmd` | 不开 | 不等对方就往下走之前，对方一句没回就跑一次（比如打电话） |
| `reach_call_after_s` | 240 | 起呼吸后至少过这么久才跑电话那条（快到硬顶不等） |
| `todo_card_cmd` | 不开 | 程序自己把待办表发给你（`{file}` = 表的文件） |
| `graft_wait_max_s` | 180 | 接回前等窗说完的上限（秒） |
| `graft_hard_tokens` | 窗口 90% | 用量到这儿就不再等 |
| `archive_threshold` 等 | 见 `lib/config.py` | 归档门槛、日界/换话题间隔、字数上限、重试等，全部可调 |

用 200K 窗口的人（估值，请按你自己窗里实际撞墙的数调）：Claude Code 的墙大约在窗口的九成二上下（窗口减去给输出留的那一截；我们在一个 262144 的窗上实测在 243061 撞墙），所以 200K 窗建议开始线 `trigger_tokens` 约 15–16 万（取 160000 即窗口八成）、兜底 `fallback_tokens` 和 `force_tokens` 不超过 17.6 万（176000，窗口八成八，给写卷期间的涨幅留出余量）、`keep_raw` 约 60000；千万别把兜底配到窗口的九成，可能还没到线就先撞墙。这组数来自我们在复制件上的实测（我们自己的呼吸流程：17 万开始能接回、背书 8/8；18.5 万开始也能接回，但写卷期间涨到约 19.6 万就说不了话），插件原版在 200K 窗上没单独测过，请先在复制件上试一回再定。1M 窗用缺省的 88 万 / 90 万，离墙有好几万的余量。

0.2.56 起写回忆期间撞墙这件事插件自己兜三层：①不影响接回内容的几步（情感地标、周记、月记）挪到接回以后补，接回只等新卷，等的时间短了一半以上；②开始线按上回实测"写回忆期间又长了多少"自动往前挪（`trigger_auto_reserve`，第一回没量过照你配的数）；③卷还没写好窗就撞墙（屏上出现 `Context limit reached`），发一声通知（配了 `notify_cmd` 的话）告诉对方窗这会儿说不了话，卷一写好不等放行直接接回。你配的开始线仍建议照上面留足余量。

## 接回瘦身（未发版，`stub_tool_results`，缺省关）

接回后太胖时的一条路：保留段里"他自己读过的大文件/大输出"和工具截图占得多，对方的话却很少。打开 `stub_tool_results` 后，接回时这些工具结果换成存根：头尾各约 300 token + 一行"原件在 <备份会话路径> 第 N 条"，图换一行说明。配置：`stub_threshold_tokens`（1500，下限 500）、`stub_head_tokens`、`stub_tail_tokens`、`stub_tool_images`。

- 不动的：对方打的字、我的话、对方发的图、`her_call_tools` 里通话工具的结果（里头有对方在电话里说的话）。
- 原话指纹仍按原件算：存根是会话文件里多出来的一份副本（带 `stubOf` 指回原件），卷里的 `raw_sha256` / 行号照原件；原件还在会话文件里，备份里也有。
- 切点模式 `stub_cut_mode`：`"shrink"`（缺省）= 切点照"没存根"的估量选（跟关着时同一个切点），选定后再换存根，接回后总量真降；`"more_raw"` = 切点按换后的估量选，同样的预算往前多留原话，总量几乎不降。`est_keep` 是换后的量，日志里另记不换存根是多少（`est_keep_nostub`）。
- 这是"动留原话的口径"，开之前先问对方；开之前先在临时会话上真 `/resume` 读一回带存根的接回。

## 接回时按名单删（0.2.35，`drop_list`，没名单 = 完全不动）

人工写一份名单 `<数据目录>/state/drop_list_<会话号>.json`（`{"drop": [{"uuid": …}, …], "stub_text": "〔…〕"}`；`tools/drop_list_make.py` 按你指定的行号范围出名单并打一份"行号/时刻/种类/头二十字"清单给人过目）。程序**不自己猜、不自己加**。
- 接回改写时，名单上落在保留段里的记录（连同它们的工具调用/工具结果）整份拿掉，换成**一条**存根（user 记录，带 `dropStub`，摆在名单第一条所在的位置，追加在分界线前面）。原件还在会话文件里，只是不在链上；原话指纹、切点照原件算。
- 全删或全不删：保留段第一条/最后一条不许删；名单上的工具调用跟工具结果必须成对都在名单里、名单外的邻居也不许连着它们；有一处对不上，整份这回不动，记一笔岔路（`detours.jsonl`）。名单上不在这回保留段里的（已处理过、或在更早被收进卷的部分）不算错，跳过。
- 回忆卷：**名单上的不写**——写新卷时，名单上的原话不进素材（也就不进卷、不进核对用的原话库）；卷的原话指纹和切点不受影响。
- 存根不算对方的话（`_is_human` 排除 `dropStub`）。名单用完不会自动删，下一回名单上的记录已不在保留段，自然跳过。
- 单测 `tests/test_drop_1221.py`（合成会话）；真会话复制件的跑法见施工记录。

## 三样东西别混

- **会话原始记录**（会话文件，`~/.claude/projects/…/<会话id>.jsonl`）：你和模型说过的每一句，原话一字不动。呼吸只往它末尾追加两行，接回前先备份，`undo` 能截回。
- **分卷**（卷册里的五栏回忆）：把最老一段原话收成的一卷，程序逐字核过原话和数字；它是"回忆"，不是原始记录，原话还在会话文件里。
- **模型此刻的上下文**（模型这一刻真正读到的）：接回后是"回忆块 + 保留的原话"。接回成没成、降了多少，要等接回后**下一次真请求**的用量才算数；会话文件里写了回忆块，不等于模型此刻已经读到。

## 一程呼吸，一步一步（tmux 里的流程）

整条流程只有"放行了才接回"一种：不再有"写好就自动接"、也不再有 `/volume-breath:go` 命令和 `confirm_before_graft` 开关。

1. **到线**：钩子看到最近一轮用量到了 `trigger_tokens`（缺省 88 万），在后台起一个工作进程（先把会话文件备份、算切点）。
2. **后台写新卷**：用你自己的模型写一卷新回忆（只写新的一卷，旧卷不动），写的是切点以前那一段；程序逐字核原话和数字。
3. **开始纸条**：同时往窗里递一张【呼吸·开始】纸条（窗忙就等它空；第一回刚自动建了两本时，先另递一张说两本放哪；同一周期里呼吸重来时，纸条最前面还会加一句"这是第几回、待办账对过没有、核账兵跑过没有"）。纸条先叫窗对对方说一句"我到呼吸点了，后台在写回忆，我先整理待办"，再做**四样**：①反思——把这一程的反思草稿（没有就往上翻对方原话）整理成一段写进自己的记忆：对方哪里不开心、你哪里没做好、下回怎么做，不许只追加一句；②这一程新立的规矩补进记忆（没有就跳过）；③把待办最上面那行"做到哪：…；下一步：…"重写成现在的样子，改后那一行原样贴在回话里，改了一半的代码先提交；④整理待办（补漏、办完的挪走），再跑 `breath todo-done --session <会话号>` 报"整理好了"。**这一张里不列单子、不问同意**——那是后面交回那一张的事。没派核账兵的版本（`audit: false`，或配的待办本不在）没有"报整理好了"这一句，其余一样。
4. **报了整理好了才起核账兵，兵交回时才跟对方对单子**：窗跑 `breath todo-done` 后，插件才起核账兵（后台 `claude -p`，只能改两本待办，程序追加过漏记文件时再多放那一份，见下）查漏；窗忘了报，兜底网看动静：回忆写好后待办本、窗、人都安静 `todo_net_min` 分钟 → 提醒一次，再安静同样久 → 程序替窗起兵（`todo_net_min` 配成 0 就关掉这张网）。兵交回（【系统·核账兵交回】）或没跑成（【系统·核账兵】）时，递的这一张才叫窗把话**一次说完、只说这一次**：待办一条条列给对方（每条一句大白话：是什么、到哪了、等谁；对方说过"回来就办"的标出来）；说兵补了几处、拿不准几条、打算怎么处理；问一句"待办有没有要补充的？没有我就去接回，十几秒就回来，同意吗？"，对方同意了才跑 `breath ready`，对方补充了就补完再问一遍。没派兵的，回忆一写好就递同样内容的一张（【系统·呼吸】）。
5. **找人**：从"报了整理好了"那一刻算（没有核账兵的从开始纸条算）。对方**一直没在会话里说话**：15 分钟递第一张纸条（"用你手里能联系对方的办法找一次；手里没有办法，就在窗里说一句你在等"），再过 15 分钟递第二张（"再找一次，能打电话就打电话；说完别再等：捋全待办，先对对方说'你没回，我先接线，十几秒回来'，再放行"）。核账兵交回得比第二张晚、对方还是没说话的，交回 60 秒后第二张会再递一回（只一回）。对方**回过话、但没说"可以接了"**：不再走上面两张；从对方最后一句起再安静 15 分钟，递一张"在窗里轻轻问一句现在能不能接"的纸条（不发短信、不打电话），最多再递 2 张。"说话"指会话文件里真人敲的输入（程序自己递的纸条、钩子和系统提醒不算）。**程序只递纸条，从不发短信、不打电话**，怎么联系对方是窗手里的办法。时间是 `reach_text_s` / `reach_call_s`。
6. **兜底线**：用量到了 `fallback_tokens`（缺省 90 万）还没放行，再递一张兜底纸条：对方还没回，自己把待办捋全，先对对方说"你没回，我先接线，十几秒回来"，再跑 `breath ready` 放行。
7. **放行**：窗跑 `breath ready --session <会话号>`，记一个时刻；只认"这一程开始以后"记下的（上一程剩下的旧信号不算）。
8. **接回的条件**：回忆写好 + 核账兵已交回 + 放行信号在 + 窗空闲。**没有等待上限**：没放行就一直等，只有窗压缩过、tmux 窗没了才停。**例外（0.2.11）**：回忆写好以后，用量到了 `force_tokens`（缺省同兜底线），或窗里出现 `Context limit reached`，就不等放行和核账兵，等窗空闲直接接回；核账兵照跑，交回后照递给窗——这种撞线接回的，交回那一张换了口径（0.2.19）：不再问"同意吗"、不再叫跑放行，改成"这回没跟对方对过待办，现在列给对方看、问有没有要补的"。
9. **接回前**：递一张【呼吸·接回】纸条请窗把这一轮说完停在空闲；放行后再等 `graft_settle_s`（缺省 25 秒），再看 `grace_s`（缺省 3.5 秒）内屏幕一直空闲、会话文件也没长，才动手。
10. **接回**：备份核对 → 在输入框打 `/resume <会话id>`（先不回车）→ 往会话文件末尾追加两行 → 整份重新解析核对（不对就截回）→ 回车，窗重新读档。
11. **接回后**：递一张【呼吸·完成】纸条，窗自己开口说一声（最多等 `wait_reply_s`，缺省 240 秒）。纸条**最前面一行**报这回写回忆用的是哪版摘要词（跟插件自带的版本不一样，再加一行警告，`breath doctor` 也会报）；然后叫窗先说"我回来了。"，接着办：翻呼吸前对过的那份待办，标了"回来就办"的当场办或派出去，再按原编号一条一句重新报一遍（办了 / 派出去了 / 在等谁、等什么）。接回后对账核出漏记的，另递一张【系统·呼吸核出漏记】。清掉放行信号；背书考的结果另外单独给你看。成没成由钩子在下一次真请求之后按真实用量核对（不往窗里敲 `/context`）。

**接回时的体检（0.2.25）**：程序每回接回自己比一比，下面任一样不对劲，就在【呼吸·完成】最前面加一段【呼吸·体检】，点名哪里不对、请窗去查并跟对方说一声——①归档连续 2 回没归成；②现役卷多过平常上限；③留下的原话里思考块占一成以上（估量算了它们，重新读档后多半不再送，实际留下的原话比估的少）；④归档时有没办完的②在待办上找不到（卷照样归，这几件记进漏记）。接回后头一次真请求的用量比估的多出一成以上、或超过 `graft_cap` 的，等窗回了话另递一张。体检只量只报：不改估量，不动留多少原话。阈值见上表；每回的记录在卷册目录 `health.jsonl`。 0.2.27 起估量缺省不算思考块，③那一样只在 `count_thinking: true` 时才会报；核用量时"估的总量"按接回那一刻真要接回去的回忆块算（不再用开工时照旧块估的数）。

程序自己从不跟对方说话，只往窗里递纸条；纸条文案在 `words/notes/`，一张一个文件。

**不在 tmux 里**（`TMUX` 和 `TMUX_PANE` 两个环境变量都得有，拿不准就算不在）：到线也不呼吸，不往会话文件里写任何东西；开窗时和 `/volume-breath:doctor` 里会明说一句"volume-breath 只在 tmux 里运行的 Claude Code 上工作；现在不在 tmux 里，不会呼吸"，每个会话只说一次。想用，就按开头那两行重开。

### 2.1.332 上要留神的几处

- **提示建议（Prompt suggestions）**：2.1.332 起默认开着，窗空闲时输入框里会冒出一句灰色的猜测输入。**建议在 `/config` 里把 Prompt suggestions 关掉**（或在 `settings.json` 里写 `"promptSuggestionEnabled": false`）。0.2.4 起插件能认出这种灰字、不再把它当成"有人正在打字"（只有带正常颜色的字才算有人在打）；但关掉更稳，也省得一条建议占着输入框。2.1.281 默认不开，判断没变。
- **交互窗的底子约 5 万 token**（2.1.332 实测：一句话没说就有约 5 万；`claude -p` 只有约 1.5 万）。`trigger_tokens` 要**明显高于它**，否则第一轮就触发。
- **模型名**：2.1.332 起 `sonnet` 直接就是 Sonnet 5.5，不用再用 `ANTHROPIC_DEFAULT_SONNET_MODEL` 去映射。
- **读工作目录外的文件会弹四个选项的许可框**：核账兵的纸条里带着它工地里的文件路径，窗里的模型去读时 Claude Code 会弹框，四个选项是：1 "Yes, and keep allowing any reads outside the working directories"（以后工作目录外的读都放行）、2 "No, and block reads outside the working directories from now on"（以后一律拒绝）、3 "No, and ask again next time"、4 "Yes, but ask again next time"。**别选 2**——它会把工作目录外的读永久封掉，后面纸条里的路径就读不了；只想放这一回就选 4，想以后都不再被问就选 1。2.1.281 上同一个框只有三个选项（没有"Yes, but ask again next time"）。框一直没人点，窗就一直停在那个框上，接回也就等着（接回只认放行）。

为什么要"重新读档"：官方没有任何钩子可以替换压缩摘要（PreCompact 只能拦下自动压缩或补一句说明；SessionEnd 只有 1.5 秒，来不及接回），所以接回只能是改会话文件 + 重新读档。详见 `docs/design.md`。

## 呼吸前派兵查漏 + 自动建待办本

回忆写好、接回之前，插件会派一个"核账兵"（后台 `claude -p`，默认订阅 Sonnet 5.5；`audit_model` 可换别的模型，**换了没测过**；0.2.9 起，旧版 CC 不认缺省的模型号时，兵会自动去掉映射、退到本版自带的 Sonnet 重起一回，纸条里会写明），把这一程对话里答应了没办完的记进待办本、办完的挪进完结本。兵的提示词是插件自带的（`words/audit_prompt.md`），最前面钉着"只许改这两本"（有漏记文件 `gap_pending.md` 时再多放那一份，只许在每条下面加一行"建议处置"的预判），只认这个窗的两本、漏记文件（有才放）和这个窗的会话文件。兵没收完不接回；收完交一张纸条（打进窗里）；兵没起成/超时只记一笔、交一张"没跑成"的纸条，不拦呼吸。

**兵能看什么、能改什么（请先读这段）**：
- **他会读这一程的会话**：为了查漏，兵要读这个窗的会话文件（里面是你和模型的对话，以及它所在项目目录里 Claude Code 默认能读的东西）。不想让模型再读一遍，就关掉（见下面"关掉"）。
- **他只能改这两本账（外加漏记文件，有才放）**：兵启动时只带 Read / Grep / Glob / Edit / Write 五样工具，**没有 Bash**，**不用 `bypassPermissions`**，用的是 Claude Code 原生权限（`--permission-mode dontAsk`）加事先写好的放行规则：读这个窗的会话文件和工地，读写待办本、完结本（程序追加过漏记文件 `gap_pending.md` 时，再放这一份读写，只许加"建议处置"行）。别的任何写入（项目文件、别的账、新建文件）一律被直接拒绝，**不会弹框，也不会停下来等人点头**——所以不需要你把 Claude Code 的权限放大，这个流程在默认最严的权限下也能自己跑完。
- **兵在自己的工地里跑**：兵的工作目录是它自己的工地（`<数据目录>/audit/…`），不是你会话所在的项目目录，所以你项目里的 `.claude/settings.json`、`settings.local.json` 里的放行规则、`.mcp.json` 都不会作用到兵；启动时还带了 `--strict-mcp-config` 和一份空的 MCP 配置，所以不管是项目里的、你全局配的还是账号上挂的 MCP 服务器，一个都不会为兵启动，兵手里没有任何 MCP 工具。
- 这是 Claude Code 权限规则在起作用，不只是提示词里的一句话；但它仍是一个会读你会话的模型，请按你自己的风险偏好决定要不要开。

- **没配 `todo_book`**：第一次呼吸时在 `<数据目录>/books/<项目名_哈希>/` 建「待办.md」「完结.md」两本（已有的不动），纸条告诉窗两本在哪、用自己的就在 config.json 里改 `todo_book` / `todo_done`，并让窗**跟你说一声**。自动建的两本跟你自己配的一样：开始纸条里也给了 `breath todo-done` 的完整命令和两本的位置，窗报了"整理好了"才起兵，忘了报一样走下面的兜底网。
- **配了 `todo_book`**：用你的两本，原样用，不改格式、不另建。窗先整理待办，整理完在终端跑 `breath todo-done --session <会话号>`（开始呼吸时纸条里给了完整命令）报一声，插件才起兵。窗忘了报：兜底网**只看时间**——回忆写好后待办本、窗、人都安静 `todo_net_min`（缺省 5）分钟 → 提醒一次；提醒后再安静这么久还没报 → 程序替窗起兵。待办本被改、窗在忙、有人说话，都让计时重来。`todo_net_min` 配成 0 就关掉兜底网（只等窗自己报；没配 = 5）。自动建的两本也走这张网，不特殊。
- **关掉**：config.json 里 `"audit": false`——只写回忆，不起兵、不建本子（`BREATH_AUDIT=off` 环境变量同效）。
- 呼吸重来（0.2.10）：同一周期里呼吸重跑，开始纸条会写"这是第几回、待办账对过没有、核账兵跑过没有"（凭记号文件，接回成功就清）；两样都做过就不再起核账兵。核账兵的拿不准清单每条带"倾向＋为什么"，并对漏记一节每条写一行"建议处置"预判，窗醒来只批字。
- 防连环呼吸（0.2.10）：`post_graft_quiet_s`（缺省 600）刚接回成功的这么多秒里不再触发同一窗；`graft_cap` 配到触发线的 80% 以上，体检会警告。
- 切点上限（0.2.10）：`graft_cap` = 接回后上下文的目标上限（留下的原话 + 回忆块 + 新贴的开场包）；不配就按 回忆块+开场包+1.25×`keep_raw` 推。切点只落在对方完整一句话的开头，日界 > 换话题处 > 离目标最近的一句话开头。
  `graft_cap` 是**估量的目标**，不是硬上限：回忆块和开场包是开工时估的；`graft_cap` 配得太小，可留原话的上限会被抬到切点带的下限（`keep_raw` × `CUT_BAND` 下限，原话至少留这么多）；配了钉点（`head_uuid`）或哪一档都找不到合适的一句话开头、走老兜底时，接回后可能越过目标，切点日志会写明。
- 相关配置：`audit_model` / `audit_model_id` / `audit_effort` / `audit_cmd`（自己指一条命令当兵）/ `audit_timeout`（缺省 3600 秒）/ `audit_root` / `audit_prompt` / `todo_net_min`。

## 同一个目录开好几个会话

**默认共用。** 自动建的两本（「待办.md」「完结.md」）是按**项目目录**算的，跟会话号无关：同一个目录里开几个会话、都用默认配置，它们共用同一对本子（各自的回忆卷还是分开的，只有待办本/完结本共用）。一个人陪一个 AI 的用法，这正是想要的——换了会话、换了壳，账还接得上。

**想让每个会话各记各的账**（比如同一个目录里几个分工不同的 Agent）：给每个会话起之前设不同的 `VOLUME_BREATH_BOOK_KEY`，例如

```bash
VOLUME_BREATH_BOOK_KEY=frontend claude
VOLUME_BREATH_BOOK_KEY=backend  claude
```

两本就分别放在 `<数据目录>/books/frontend/` 和 `<数据目录>/books/backend/`；权限放行、纸条、`/volume-breath:doctor` 都跟着认这个路径。也可以在 config.json 里写 `"book_key": "名字"`（但 config 是全机一份，所有会话读到同一个名字；要每个会话不同，还得配合 `VOLUME_BREATH_CONFIG` 各指一份配置）；或者用 `VOLUME_BREATH_CONFIG` / `VOLUME_BREATH_HOME` 把配置或整个数据目录分开。名字里只留字母、数字、下划线、横线，别的字符会换掉，写不到数据目录外面去。你自己配了 `todo_book` 的，用的就是你配的两本，`book_key` 不管它们。

**共用时有写入锁。** 起核账兵前，插件按兵实际要写的两本（待办本、完结本，各取真实路径；软链别名、两份配置共用同一本都算同一本）逐个拿文件锁，锁文件放在本子真实路径的旁边（`.<文件名>.breath.lock`），所以软链别名、不同数据目录指向同一本，拿的都是同一把锁。另一个会话的兵正在改这两本里的任何一本时，拿不全锁就不起，在会话里递一张纸条说"等它交回再起"，下一拍再试。锁交给兵本人握着：引擎先退出、兵还在写，锁就还在，兵退出才放（兵自己起的子进程也会接着握着，要等握着它的最后一个进程退出才真放）；兵交回、失败或超时都会放，进程死了锁自动释放。所以两个兵不会同时改同一本。等锁最多等 `audit_timeout`（缺省 3600 秒），再等不到这回就不查漏、不拦呼吸。锁文件开不了、锁不上时也是这回不查漏（递一张"没跑成"纸条），不会无锁起兵。锁只管插件起的兵，管不了你自己或别的程序同时手改这两本。

## 花多少

先说清楚：**平时哨兵（钩子）只看一眼会话文件的用量，不调模型；你每一轮的对话照常走提示缓存，和没装插件一样。** 一程呼吸里会花额度的有下面几处，都是后台的 `claude -p` 调用，用你自己的登录或 key：

1. **写回忆**（一程一次）：把最老的一段原话交给一个模型写成一卷（含这一卷的目录，目录核不过也会让它重写）。这是呼吸的主体，关不掉；想省，可以调高 `trigger_tokens`，让呼吸更少发生。
2. **查漏兵**（一程一次）：回忆写好、接回前，一个后台 Sonnet 把待办查漏补缺。关法：config.json 里 `"audit": false`（或环境变量 `BREATH_AUDIT=off`），关了就既不派兵也不自动建两本账。
3. **写完核对原话（背书考）**（接回后一次）：一个没有任何记忆的 Sonnet 只读回忆块，答若干道题，看原话和数字是不是都留住了。关法：`"quiz": false`（或 `BREATH_QUIZ=off`）。
4. **写坏了重写**（只在出问题时才有，可能再多一到几次）：新卷核对不过时，照原话重写，最多 `fix_rounds` 回（缺省 2）；接口拒绝或出错时按 `write_retries`（缺省 2）等 `retry_wait` 秒再试。想压住，把这两个数调小（调到 0 就是核对不过就不再重写、判红不接）。写回忆被接口拦下时（我们家撞过：Fable 写一个干活很多的窗，被安全过滤拦了），下一回自动换 `writer_fallback_model`（缺省 Opus 5.5）接着写，那一回按它的价钱算；不想换就设成 `null`。

我们家用的是 200 刀的订阅，这么跑下来没感觉到额度有明显变化。我们查漏补缺用的是 Sonnet 5.5，能满足设计目的、保证结果。这是我们家用下来的感受，不是保证；具体花多少取决于你的模型、套餐、对话长度和呼吸的次数，请以你自己账单上的实际用量为准，这里不报具体价钱。

流程是全自动的，目的是把对话高保真地留下来；你可以跟你家的 AI 商量，按需要关掉哪一环。

每一环都不是为了流程完美拍脑袋设计的，都是在真实相处里撞到问题、为解决那个问题才长出来的。

**没配待办本会自动建两本**：第一次呼吸时在 `<数据目录>/books/<项目名_哈希>/` 建「待办.md」「完结.md」，并在会话里提醒一次；用自己的两本，就在 config.json 里改 `todo_book` / `todo_done`。**一行配置就能关**：`"audit": false`（或环境变量 `BREATH_AUDIT=off`）——关了就只写回忆，不派兵、不建本子，也就没有这一项花费。

## 撞墙兜底和 Claude Code 升级兼容（0.2.19）

- **撞墙兜底**：窗要是直接撞了 Claude Code 的墙（屏底出现 `Context limit reached`），它说不了话，钩子多半也不响，到线起呼吸那一步就走不到。装一个定时任务每一两分钟跑一回 `breath wallwatch`：它看钩子最近一周见过的会话，屏底是 CC 原样的撞墙行、会话文件安静了、没在呼吸，就替它起一回呼吸（回忆写好后照撞线直接接回）。同一会话半小时内只起一回。systemd 例子：`ExecStart=/usr/bin/python3 <插件目录>/bin/breath wallwatch`，timer `OnUnitActiveSec=2min`。
- **测过的 Claude Code 版本**：2.1.281、2.1.329、2.1.332；0.2.19 的整轮复制件检查（含撞线直接接回）过了 2.1.281 和 2.1.346（2.1.346 上 Haiku 窗没照第二张找人纸条自己放行、工具替对方放行；Haiku 写卷没按五栏写、换 Sonnet 写过了——这两样是小模型的本事，不是 Claude Code 的事）。**名单外的版本先别升**：呼吸靠的是 CC 内部会话文件的写法，没写进官方文档，升级可能变。
- **自己验新版**：`python3 tools/cc_compat_check.py --latest`（建议每天定时跑一回）。它把 npm 上最新版装进工地自己的目录（不碰你正在用的 CC），在一个隔离配置目录里现造一个几万 token 的小会话，窗、写卷、核账兵都用 Haiku（最便宜），自动走一整轮：到线开始 → 写卷 → 报整理好了/核账兵 → 对方一直不回 → 两张找人纸条 → 窗先说一声再放行 → 接回 → 完成纸条；再跑一回撞线直接接回。结果写进 `<数据目录>/cc_compat.json`；没过可以用 `--on-fail-cmd <命令…>` 报一声（那句话当最后一个参数）。要 tmux、npm 和一份可用的登录（只拷访问令牌，不拷刷新令牌）。

## 斜杠命令（由钩子直接办，不花模型一轮）

- `/volume-breath:status`：当前阶段、最近一次呼吸的结果
- `/volume-breath:undo`：撤销最近一次接回（会话文件还没被写长时截回，卷册还原）

`undo`、`doctor`、`status` 这三条**只给人手敲**：命令文件里写了 `disable-model-invocation: true`，窗里的模型不能自己去调它们，兜底说明是"这个命令要你自己在输入框里敲，模型替你调看不到结果"（2.1.332 上见过模型接回成功后自己调了一次接回命令，没经过钩子，看到的是兜底说明，反过来告诉人"接回没成功"）。
- `/volume-breath:doctor`：体检（只读）

命令行（会话外或窗里让模型跑）：`bin/breath status|undo|doctor|preflight|config|todo-done|todo-view|todo-roll|ready|wallwatch|run`（`breath` 指 `<插件目录>/bin/breath`，不在 PATH 上，纸条里给的是完整命令）；`todo-done` 报"整理好了"，`ready` 放行接回，`wallwatch` 撞墙兜底（见上，一般交给定时任务跑），`preflight --session SID` 或 `preflight --all [--report 文件]` 只读体检（0.2.58，在复制件上空跑呼吸前半段，建议每晚定时跑一次，首回呼吸前尤其要过），`run --session SID --path 会话文件 --cwd 目录 --pane %N` 是钩子到线时起一程呼吸用的入口，平时不用手敲。

## 体检（doctor，只读）

检查：claude 版本；`autoCompactEnabled`；`idleCompaction`；settings 和其他插件里是否还挂着别的钩子（UserPromptSubmit / Stop / PreCompact 等，可能抢同一个时机）；在不在 tmux 里；触发线与保留量是否合理；人设文件在不在；待办本有没有。装完第一次启动会话时自动报一次。

## 用过一段时间的人中途装

- 会话里已有的 CC 自带压缩摘要（"老式摘要"）第一次呼吸时原样收成第 1 卷，不丢，新卷接着写。
- v0 只做"从现在起管"。"整个会话从头重新分卷"这版没做。
- 不碰你的 CLAUDE.md / 人设文件（只读）。
- 开窗时（tmux 里）钩子往模型上下文里给一小段说明（`words/intro.txt`，约两百字），让没有任何 CLAUDE.md 的全新窗认得【系统·呼吸】等纸条是装的插件递的、照做；只是附加说明，不写任何文件。

## 已知坑

- **空闲自动压缩必须关**（`idleCompaction: false`），见上。
- 上游 issue **#101181**（空闲压缩相关）。
- 会话里的读档靠在 tmux 窗里自动输入 `/resume`；不在 tmux 里不呼吸。
- 模型版本较新而 CC 尚不认得时会打一行 "unrecognized model" 警告，无害（2.1.281 上不认 claude-sonnet-5-5，核账兵 0.2.9 起会自动退到本版自带 Sonnet；2.1.332 起 `sonnet` 直接是 5.5，不用映射）。
- 窗开大一点更稳：窗只有 80×24 时长纸条会在输入框里折成很多行，0.2.8 起能递进去，但窗宽一点出错的机会更少。
- 用量的算法（0.2.11 起）：以前只加送入的 token，不算那一轮写出来的；长思考的窗一轮写一两万，插件算着"没到线"，其实已经撞了 Claude Code 的墙。现在跟 CC 一样，两样一起算。
- 写卷、等核账兵那十几分钟里窗还在聊，用量会一直涨；触发线和墙之间要留够这段路（200K 窗尤其要留，见上面的建议数）。
- 目前没有"从头重新分卷"；没有 Windows 支持（用了 `start_new_session`、tmux）。

## 许可

MIT，全文见 `LICENSE`（Copyright (c) 2026 volume-breath contributors）。

## 目录

```
.claude-plugin/{plugin.json,marketplace.json}
LICENSE                     MIT
hooks/hooks.json            SessionStart / UserPromptSubmit / PostToolUse / Stop / PreCompact
commands/{status,undo,doctor}.md
bin/breath                  命令行入口
lib/{core,engine,hook,config,doctor,quiz,vb_audit,vb_flow,vb_health,vb_notes,vb_session,vb_load,vb_imgsize}.py
words/summary_words.md      摘要词 v1.5（已去掉任何专有人名）
words/audit_prompt.md       核账兵的提示词
words/notes/               递给窗的纸条文案
CHANGELOG.md
docs/design.md             设计说明
```

## English (short)

**Recent update (0.2.58):** New read-only `breath preflight` dry-runs the first half of a breath on a copy (bad lines, cut, wall room, writer binary, tmux pane); before a session's first breath the engine runs the same check and does not start if the session is unreadable or no writer is found.

**Earlier (0.2.56):** Fixes "hitting the context wall while the recall volume is being written": landmarks and weekly/monthly roll-ups now run after the graft, the trigger line moves earlier automatically based on window size and measured growth, and if the window hits the wall before the volume is ready you get a notification and the graft happens as soon as it is written. Safe for 200K windows.

**Earlier (0.2.54):** Typing during a graft no longer corrupts `/resume`; an unsent draft in the box is cleared.

**Earlier (0.2.53):** Messages delivered during the graft no longer get appended to `/resume`.

**Earlier (0.2.52):** The graft ceiling default is now 90% of the window.

**0.2.51:** Start a breath by hand with `/volume-breath:breathe` or `breath breathe`; refused when still far from the trigger.

**0.2.50:** The cut reserves room for what the window grows while waiting to graft.

**0.2.49:** Posts typed in by other processes no longer count as you replying, and windows made mostly of posts now cut near the target.

**0.2.48:** The todo card is sent as soon as the window reports the list tidied, without waiting for the audit.

**0.2.47:** Grafting no longer waits forever on a window that keeps talking; optional `todo_card_cmd` sends the todo table itself; empty todo books get a rolling list; the fallback note no longer claims you have not replied when you have.

**0.2.46:** The drop list now accepts sentences: at the next breath they are blanked from the session file, recall volumes, recall block and backups (verbatim matches only).

**0.2.45:** Optional `reach_start_cmd` (runs as a breath starts) and `reach_call_cmd` (runs once before the breath proceeds without you, if you have not replied), so a breath that hits the line quickly no longer skips contacting you. Both off by default.

**0.2.44:** A digit in a label of the "numbers they set" column no longer stops a whole breath; quotes are still matched verbatim.

**0.2.43:** The table-of-contents step for archived volumes no longer gets blocked repeatedly: the retry prompt no longer quotes the rejected reply, thinking tags are stripped before checking, and a blocked step is tried once on another model (`idx_fallback_model`).

**0.2.42:** The opening pack re-added after a graft is no longer under-estimated (last real measurement for the same window name, else a 90k floor capped at 9% of the window). When the recall block is over its cap, the oldest archived volumes are folded one step further instead of only asking you to look.

**0.2.41:** The volume writer picks a Claude Code binary that knows your model (newest found, or your `claude_bin`), switching to a newer one on "does not support this model" before falling back to another model; `doctor` checks this. A breath that starts already past the fallback line now asks the window to reach you once and waits a few minutes first. Optional `fail_cmd` notifies you when a breath stops half-way.

**0.2.40:** optional `keep_in_mind_path` (off by default) adds a short "on my mind" section to the recall block, read from a jsonl ledger (one line each, up to 8, safety items always shown, read-only).

**Previous update (0.2.39):** items found missing at graft time are added straight into the rolling to-do table when clearly still open, and the note lists just the new rows (unsure ones still go to the gap list; `gap_to_table`). `breath todo-view --new` lists rows added since the last view. Whether the table can be scrolled sideways depends on where you read it (web chat pages usually can); in a terminal it wraps, so use the narrow layout: `--narrow` or `todo_view_style: "narrow"`.

**Previous update (0.2.38):** Old to-do books upgrade themselves. Before the tidy-up step of a breath, a book with no rolling list (a heading containing "滚动单") is converted automatically: the whole original is backed up next to it (`.bak_<date>`), each item becomes one card in the rolling list, the original text is kept word for word in an appendix at the end, and a cross-reference table records where every item went. If the counts do not reconcile, or no items can be recognised, the book is not touched and the start note says why. Event text and hooks are copied from the original lines; items with no date are marked as such. The "where we are / next step" line and rules sections are also copied to the top of the new book; dates without a year resolve to the nearest year (at most 60 days ahead), and future dates are recorded as due dates. Recognised: bullet and numbered lists, checkboxes, table rows; struck-through or ticked items and done/rules/appendix sections get no card. Switch: `todo_automigrate` (default on). Also fixed: `todo-view --session <tmux session name>` could show another book.

**Previous update (0.2.37):** Rolling to-do table. New command `breath todo-view` lays the book's "滚动单" (rolling list) out as one table, one item per row, newest on top: id | date (first noted, yyyy-mm-dd weekday hh:mm) | event (one plain sentence: what and why) | note (waiting on whom, where it is stuck) | hook (a fragment of the person's own words + time, or volume/segment numbers, enough to find the original). The table shown to the other person has only **in-progress, (1) last week (with its date range) and (2) overdue 8–14 days**; **(3) three weeks and older (day 15 on) is a single count line**; the header gives each block's count and compares with the previous table (cleared N, added M). The table is produced before each breath and after each graft: the start note first tells the window to go through (1) and (2) itself from this stretch of conversation and move what was said to be done into the done book, then report "tidy done" and paste the table verbatim; after the graft the window reads the table itself, says the block counts in one sentence and walks the other person through it. **The rolling is done by the program** (`breath todo-roll`): on Wednesday and Saturday the table ends with a reminder to go through (2) with the person, 5 items per round (done / set a deadline / void); **once 5 are handled, the program rolls the 5 oldest items of (3) into (2)** (once a day), so (2) keeps turning; a new state "on hold, waiting for X" (`mark --how hold --who X`, `--how unhold` when they reply) is skipped by picking and by the automatic roll; in the last three days of a month the table asks to go through all of (3): each item is either lifted to (1)/(2) or voided (moved to the done book as "voided by her on <date>"), always with a reason. Windows without a rolling list get no table and no reminders. See CHANGELOG.md.

**Previous update (0.2.36):** The audit worker now follows the "rolling list". If the todo book has a section whose heading contains "滚动单" (table rows start with an id such as `| T-0001 |`), the worker only adds new items as one row in that table (next free id) and never as loose lines at the top of the book. Before adding it de-duplicates (same item already in the list or the done book, even reworded: update that row's "latest activity" instead) and checks the item still stands (already done, already answered, or the other person said no: not added; unsure goes to the "unsure" list). Process notes (progress logs, how something was done) stay out of the list and go under the book's appendix section. Rows that are surely done move to the done book verbatim. The hand-back keeps its first line and adds one more: `去重并了 X 条｜判不成立没加 Y 条` (merged / not added), which also appears in the note shown to the window. Windows without a rolling list: the worker is byte-for-byte unchanged.

**Earlier update (0.2.35):** Graft-time drop list. If a hand-written list `state/drop_list_<session id>.json` exists, the graft replaces the listed turns (with their tool calls, tool results and images) by a single stub line, so they are really gone from the window's context; the recall volume does not write them either. The list is only ever written by a person; with no list file nothing changes at all (byte-identical to 0.2.34). All-or-nothing: tool call/result pairs must both be on the list, the first and last kept record cannot be dropped, and any mismatch leaves the whole list untouched (logged as a detour). The original session file keeps every record; they are just off the chain.

**Earlier (0.2.34):** Five things. (1) Todo-book date stamp: when the window reports the todo book tidied, one line ("tidied on YYYY-MM-DD weekday HH:MM, volume N; everything above this line was added after") is stamped at the top of the book, once per breath, nothing else touched (`todo_stamp`, `lang`). (2) Monthly / quarterly / yearly roll-ups above the weekly notes: once a month is 14 days past and all its weekly notes exist, they are folded into a monthly note (same for quarters and years); the recall block keeps one line per folded weekly note; quotes are checked verbatim against the original volumes, which stay untouched (`monthly_rollup`, `quarterly_rollup`, `yearly_rollup`). (3) The memorization quiz no longer draws questions from volumes already folded into weekly notes. (4) New config `todo_cleared_at` (default off): set it to the day the todo book was cleared, and in archived volumes older than that day, column-2 items with no hard pointer in the todo book are folded to one line per volume ("N old items, todo already cleared, not listed here; originals stay in the volume"); volumes and the todo book are untouched. (5) After a graft, the first real request's usage is reported: the on-screen check starts with "real usage after this graft: X0k (estimated at start: Y0k)", and a short note is queued through the hook so the window tells the person that number in its next sentence (the graft-done note goes out before any real request exists, so the number can only come after).

**Previous update (0.2.33):** Two small fixes. (1) Graft slimming no longer replaces a large tool result with a stub when the original was written to the session *after* the backup was taken (the backup does not contain it, so the stub's "original in backup" pointer would be empty and the post-graft check would stop and roll back); such records are left as they are, the cut-point estimate `stub_n_est` counts only records inside the backup, and the stub check now says so plainly. (2) Note wording: the "audit returned" note says only a consent given after the "do you agree?" question counts (anything said before the breath began does not), and not to say "I'm going to reconnect" before consent; the 15/30-minute reach-out notes say to use web voice or SMS, not to dial the person's own number over the phone line. See CHANGELOG.md.

**Previous update (0.2.32):** Memory-block cap. The recall block now has a ceiling (default 8% of the window, i.e. 80k tokens on a 1M window). When it is over, the program first folds what it can: open items in archived volumes that match the to-do master list become one-line pointers (`open_items_pointer`), and old archived volumes (3+ days, full text no longer in view) are rolled up into weekly digests whose sha is recorded and re-checked next run (`weekly_rollup`); if still over it only logs a detour, never auto-trims. Also: a detour ledger (`detours.jsonl`, reported as a `【呼吸·岔路】` note only when non-empty, `detour_report`); an optional always-first note file (`always_note_path`, default `~/.claude/volume-breath/always/note.md`, **silently skipped if the file does not exist**, so nothing changes unless you write one); `keep_raw`/`graft_cap`/`cut_band` scale with window size unless set explicitly (`size_by_window`). **In this version these switches default ON**: `detour_report`, `always_note_path`, `open_items_pointer`, `weekly_rollup`, `size_by_window`, plus 0.2.31's `note_via_hook`, `token_estimator: "cjk"`, `think_deduct: "tokens"`, `verify_usage: "first"`. To go back, set them to false/null/"flat"/"share"/"latest" in your config. See CHANGELOG.md.

**Previous (0.2.31):** (1) Notes no longer get dropped when the window is busy: if a note cannot be typed into the input box (window busy or draft in the box), it goes into a pending queue and the next hook (after any tool / the other party's next message / end of turn) delivers it to the model as `additionalContext`; `note_via_hook: false` restores the old behaviour. (2) Better post-graft token accounting, three opt-in switches (defaults unchanged): `token_estimator: "cjk"`, `think_deduct: "tokens"`, `verify_usage: "first"`. See CHANGELOG.md.

volume-breath replaces Claude Code's lossy auto-compaction with "volumes": when the context nears a configurable threshold, a background worker writes the oldest segment as a structured, program-verified volume (rules / promises / day-by-day / verbatim quotes / stated numbers) using the same model, appends a compaction boundary plus the memory block to the session file (verified, undoable), and the session re-reads it automatically. **Claude Code must run inside tmux** (`tmux new -s work`, then `claude`); outside tmux the plugin does not breathe (it says so once per session at start-up and in `/volume-breath:doctor`, and writes nothing). Install: `claude plugin marketplace add <path>` then `claude plugin install volume-breath@volume-breath-local`. Recommended: turn off idle compaction (`idleCompaction: false`) and run Claude Code inside tmux (required). Claude Code's own auto-compact (`autoCompactEnabled`) may stay on as a safety net as long as `trigger_tokens` sits below its line (`breath doctor` reports a notice while it is on; turn it off in `/config` if you want breathing only). 0.2.24 flow: at `trigger_tokens` (880000) a background worker writes the new volume while a start note goes into the window (it first says one line to the other party, then four things: write a reflection into memory, add newly set rules to memory, rewrite the top line of the to-do book ("where I am / next step") and paste it in the reply, tidy the to-dos and run `breath todo-done`; the start note does not list the items or ask for consent); the audit worker starts only after `todo-done` (if the window forgets, a quiet-time safety net reminds once and then starts the worker itself; `todo_net_min`, default 5, and `0` turns the net off; auto-created books go through the same net), and it is the note delivered when the worker hands back (or fails; or, with no audit worker, once the volume is written) that tells the window to list every item to the other party once, ask "anything to add? if not I will graft, back in about ten seconds, OK?", and run `breath ready` only after an explicit yes; if the other party has never spoken since `todo-done`, two notes at 15 / 30 minutes tell the window to try reaching them (the second says: say "you did not answer, I am connecting the line, back in ten seconds", then release); if they spoke but did not say go ahead, up to two gentle "can I graft now?" notes follow, 15 minutes after their last line (the program only delivers notes — it never sends a message or places a call); at `fallback_tokens` (900000) a fallback note is delivered (tidy the to-dos, say the same one-liner, then release); the graft happens only when the volume is written, the audit worker is back, `breath ready` was given for this breath and the window is idle (no time cap; `force_tokens` or the wall skips the wait); afterwards a completion note (first line: which version of the summary words wrote the recall) lets the window say it is back, handle the "do on return" items and re-report the list under the original numbering. The command-line entry points are `breath status|undo|doctor|config|todo-done|ready|wallwatch|run`. Without a configured `todo_book` and with `audit` on, two books are auto-created at the first breath, and the to-do check (P11) uses them from the second breath on. The old `confirm_before_graft` / `graft_wait_s` keys and `/volume-breath:go` are gone (since 0.2.6). The audit worker can only edit the two books (plus the gap-pending file, when there is one, where it may only add a "suggested action" line). `block_auto_compact` (default `false`, unchanged) blocks Claude Code's own auto-compaction so only breathing manages the context; the cost is that if a volume write fails while auto-compaction is blocked, the session can run into the context limit, so it is off by default. Keep three things apart: the session transcript (your original words, untouched), the volumes (verified five-column recall), and the model's context right now (recall block plus kept raw text; a graft only counts once the next real request's usage shows it). All thresholds are in `<config dir>/volume-breath/config.json`. 0.2.11: usage now counts input plus the last turn's output, the way Claude Code itself does, and a new `force_tokens` (default: same as `fallback_tokens`) grafts as soon as the volume is written once usage reaches it or the window shows `Context limit reached`, without waiting for release or the audit worker (the audit result is still delivered after the graft). For 200K windows the wall is roughly 92% of the window (measured 243061 on a 262144 window); suggested start line `trigger_tokens` about 150000–160000, `fallback_tokens`/`force_tokens` no higher than 176000 (leaves room for growth while the volume is being written) — an estimate. These numbers come from our own measurements on a copy (our in-house breathing flow: starting at 170k reconnected fine; starting at 185k also reconnected, but the window grew to about 196k while the volume was written and could no longer speak); the plugin itself has not been tested separately on a 200K window, so try it on a copy first, then decide. 0.2.x: tested on 2.1.281, 2.1.329 and 2.1.332; 0.2.5 removed the manual (non-tmux) mode; 0.2.6 makes the tmux flow release-only (see below). On 2.1.332: Prompt suggestions are on by default and put grey guess text in the input box; 0.2.4 recognises it (only normally coloured text counts as someone typing) but turning it off in `/config` is more robust; the interactive window starts at about 50k tokens of base context (`claude -p` about 15k), so keep `trigger_tokens` well above that; `sonnet` is Sonnet 5.5 directly, no `ANTHROPIC_DEFAULT_SONNET_MODEL` mapping needed; reading a file outside the working directories pops a four-option permission box (do not pick "No, and block reads outside the working directories from now on", it blocks the worker's hand-off note path for good); all three slash commands (`undo`, `doctor`, `status`) carry `disable-model-invocation: true` and are for hands only. Cost: the hook only looks at the file size and never calls a model, and your normal turns keep using the prompt cache. Per breath, background `claude -p` calls that spend quota are: writing the volume (once, plus a directory call; rewrites if its checks fail), the pre-graft audit worker (once; `"audit": false`), the recall quiz after the graft (once; `"quiz": false`), and retries/rewrites when something goes wrong (`fix_rounds`, `write_retries`). On our own 200-dollar plan we have not noticed a clear change in quota; that is our experience, not a guarantee — actual usage depends on your model, plan and conversation length, so go by your own usage. The audit worker uses Sonnet 5.5, which is what we run and what the design is tested with. The audit worker reads the session transcript and can only edit the two to-do books (plus the optional gap-pending file, see above): it runs with Read/Grep/Glob/Edit/Write only (no Bash, no `bypassPermissions`), under `--permission-mode dontAsk` with path-scoped allow rules, so any other write is simply denied without a prompt. It runs with its own work directory as cwd (so the project's `.claude/settings*.json` allow rules and `.mcp.json` do not apply) and with `--strict-mcp-config` plus an empty MCP config, so no MCP server is started for it. If no to-do book is configured, two are auto-created; `"audit": false` turns the worker and the auto books off. Several sessions in one directory (0.2.1): by default they share one pair of books (keyed by project directory); to give each session its own pair, set a different `VOLUME_BREATH_BOOK_KEY` per session (or `book_key` in config.json, or separate `VOLUME_BREATH_CONFIG` / `VOLUME_BREATH_HOME`) - the books then live in `<data dir>/books/<key>/`. When sessions do share a pair, the plugin takes a file lock (`flock`, lock file next to the to-do book) before starting the audit worker: if another session's worker is editing those books it waits and retries on the next tick, and the lock is released when the worker hands back, fails or times out (or the process dies), so two workers never edit the same books at once. The lock does not cover you or other programs editing the books by hand. MIT licensed (see `LICENSE`). See CHANGELOG.md.
