# Changelog

## 0.2.58（2026-12-28，呼吸前体检：首回呼吸的窗先过体检）

为什么：一周里几回呼吸出事都是真呼吸那一刻才炸——首回呼吸的窗会话里夹着坏行停在开头、写卷程序的版本不认这个模型、小窗开始线离墙只剩几千、窗格换了纸条递不进。每回只在几扇老窗的复制件上跑通就算过，各窗各自的情况没先试过。

加了什么：
- `breath preflight --session SID` / `breath preflight --all [--report 文件]`：只读体检。在临时目录里拷一份会话和卷册，空跑呼吸前半段：整本读一遍（坏行、编码、特别大的行）、卷册在不在（一卷没有 = 首回）、照真呼吸算一遍切点和接回后估量、开始线到墙（窗口×0.92）的余量够不够写卷期间再长的量（上回实测；没实测时小窗按 3 万、1M 窗按 2 万估）、写卷程序找得到哪个、窗格还在不在。不写卷、不接回、不碰现役会话和卷册；结果另存 `state/<会话>.preflight.json`，不动呼吸的状态文件。`--all` 体检钩子 14 天内见过的会话，外加配置 `preflight_targets` 里列的（钩子见不到、别的程序自己管呼吸的窗）。有不过的退出码 1，适合挂每晚定时任务。
- 首回呼吸开工前的门（`preflight_first`，缺省 true）：卷册一卷没有时，开工前现场体检一回；会话一条都读不出、写卷程序找不到，这回就不开（发"没成"通知并说为什么），免得停在半路。墙余量不够不拦——拦了窗照样往墙上长，更糟——只在体检页上报。
- 新测例 `tests/test_preflight_1228.py`。

**English:** new read-only `breath preflight` (`--session SID` or `--all`, optional `--report FILE`). On a temporary copy of the session and its volumes it dry-runs the first half of a breath: scans every line (NUL-only, non-UTF-8, truncated, oversized), checks whether a volume book exists (none = first breath), computes the cut and post-graft estimate exactly as a real breath would, checks the room between the start line and the wall (about 92% of the window) against the growth measured last time (or 30k for small windows / 20k for 1M windows when unmeasured), resolves the writer binary, and checks that the tmux pane still exists. It never writes a volume, never grafts and never touches the live session or volumes; results go to a separate `state/<session>.preflight.json`. `--all` covers every session the hook has seen in the last 14 days plus `preflight_targets` from the config; exit code 1 when anything fails, so it can run from a nightly timer. New `preflight_first` (default true): before a session's first breath the engine runs the same check and refuses to start (with a "failed" notice saying why) if the session cannot be read at all or no writer binary is found. Insufficient wall room is reported, not blocked.

## 0.2.57（2026-12-28，会话里夹着全是空字节的坏行也能呼吸）

毛病：一扇窗的会话文件里有一行两千多字节全是 `\x00`（进程写到一半被打断留下的），读会话时把这一行整个字节串直接交给 `json.loads`，它按开头几个字节猜编码，猜成了 utf-32-be，抛 `UnicodeDecodeError`，呼吸在开头就停了。

怎么修的：读会话的那一处（`Session._take`）改成先按 utf-8 解码再解析；空字节行、半截行、读不懂的行跳过（行号照数、字节偏移照走，跟插件里别处读坏行的做法一样）。其余读会话的地方本来就包着 `except ValueError`，没动。新测例 `tests/test_nullline_1228.py`。

**English:** a session file containing a line made entirely of NUL bytes (a half-written line from an interrupted process) stopped breathing at the start: the raw bytes went straight to `json.loads`, which guessed UTF-32-BE and raised `UnicodeDecodeError`. Session lines are now decoded as UTF-8 first, and unreadable lines (NUL-only, truncated, garbage) are skipped while line numbers and byte offsets stay correct.

## 0.2.56（2026-12-27，写回忆期间不撞墙）

毛病：一个 24 万墙的窗，21 万开始呼吸，写回忆到能接回用了十五分钟（写卷七分钟，后面归档、情感地标、周记又是八分钟），这期间对方一直在聊，又长了三万多，先撞了 Claude Code 的墙：窗说不了话，对方说"接吧"它也收不到。200K 窗口的人都会碰上。

怎么修的：
- `defer_extras`（缺省开）：情感地标（重挑、这回归档卷挑的那几行）、周记、月/季/年记挪到接回以后在后台补，补完单独落盘（地标改了，卷册里记的地标指纹一起换，下回呼吸核得上）。接回只等新卷写好、核对过、归档。补的期间不会再起一回呼吸。
- `trigger_auto_reserve`（缺省开）：开始线 = min(`trigger_tokens`, 墙（约窗口×0.92）− 上回"开始到接回又长了多少"×1.5)，最多留窗口三成；没配 `window_tokens` 时窗口按 `trigger_tokens`/0.88 算；第一回没量过照原数。1M 窗缺省几乎不动。
- 卷还没写好窗就撞墙：发一声通知（`notify_cmd`，步骤名"撞墙"）、记岔路账，卷一写好不等放行直接接回（强制接回本来就有，现在等的时间短了）。

**English:** a 240K-wall window that started breathing at 210K hit the wall while the volume was still being written (15 minutes, half of it landmarks/weekly roll-ups). Landmarks and roll-ups now run after the graft (`defer_extras`), the trigger line moves earlier from measured growth (`trigger_auto_reserve`), and hitting the wall before the volume is ready sends a notification and grafts as soon as it is written.

## 0.2.55（2026-12-26，打 /resume 那一下窗里又写了东西也能接上）

接回的两行写进会话以后、打 `/resume` 那一下，窗里要是正好又写了新记录，以前判失败；删不回时会话里已经带着这回接回、卷册却没记，下回呼吸必停。现在等这一轮收了重打（最多三次）；实在打不进去，卷册照样记上，提示在窗里敲一次 `/resume` 即可生效。

另：`hold_cmd` 补进配置缺省表，`doctor` 不再报"不认识的键"。

**English:** if the window writes new records right as `/resume` is typed, the engine now waits and retypes; if it still cannot, the recall volumes are recorded anyway and a manual `/resume` completes the graft. `hold_cmd` is now a known config key.

## 0.2.54（2026-12-26，接回那一刻有人在框里打字也不怕）

毛病：接回时插件要往输入框里打 `/resume`，这行在框里挂着等整份会话核对完（大会话二十来秒）。这当口有人打字或别处递话进来，就粘在 `/resume` 后面一起发出去：那句话被吞掉，接回也失败。

怎么修的（连同 0.2.53）：核对挪到打字之前；打之前框里有字先清掉；打完核一眼只有这一行，马上回车；正好又夹进了字就清掉重打（最多三次）。清掉的是框里还没发出去的半句，要重新打。

**English:** typing or relayed text during a graft could be glued onto the pending `/resume` line. Verification now happens before typing, the box is cleared first, and `/resume` is retyped (up to 3 times) if other keys slip in; an unsent draft in the box is discarded.

## 0.2.53（2026-12-26，接回那几秒递进来的话不再粘进 /resume）

以前接回时 `/resume` 先打在输入框里挂着，等整份会话核对完（大会话要二十来秒）才回车；这当口从别处递进来的话会粘在它后面一起发出去：话被吞掉，接回也判失败。现在改成：

- 核对挪到动文件和输入框之前做，`/resume` 打完核一眼只有这一行，马上回车。
- 打之前框里有别的字先清掉。
- 可选的“挂牌命令”（环境变量 `VOLUME_BREATH_HOLD_CMD` 或配置 `hold_cmd`）：接回那几秒先把递话的口子扣住，接上了再放、把挡下的话补送。命令约定：`acquire <tmux会话> <秒>` 打印牌号、`release <会话> <牌号>`、`drain <会话>`。没配就没有这一步。

**English:** text delivered into the window while grafting could be appended to the pending `/resume` line. Verification now runs before the file and input box are touched and Enter follows immediately; an optional `hold_cmd` lets your message relay queue input during the graft.

## 0.2.52（2026-12-26，接回硬顶调低一点）

接回前等窗说完的硬顶缺省从窗口的 92% 降到 90%：实测 1M 窗里 Claude Code 自动压缩最低在 93.4 万就触发过，92 万留的余量太少。

**English:** `graft_hard_tokens` default lowered from 92% to 90% of the window (auto-compaction was observed from 934k on a 1M window).

## 0.2.51（2026-12-26，离触发线还差一点时可以自己提前开一回呼吸）

- 新命令 `/volume-breath:breathe`（钩子直接办），或 `breath breathe --session <会话号>`（窗里用工具跑、从别的窗调都行）。走跟到点一模一样的流程：通知、待办卡、纸条、放行、接回。
- 离得远会拒绝：至少要到 `manual_min_tokens`（缺省触发线的八成）。正在呼吸时不重开。
- 单测 `tests/test_manual_1226.py`。

**English:** you can start a breath by hand (`/volume-breath:breathe` or `breath breathe --session ID`) once usage is within 80% of the trigger (`manual_min_tokens`); it runs the same flow as an automatic one.

## 0.2.50（2026-12-26，切点给等待期间会长的量留余量）

从选好切点到真的接回，中间窗还在干活、还在长（实测一回长了 2.5 万），以前没给它留地方，接回后就超了目标上限。现在按这个窗上一回实际长了多少，先从目标上限里扣出来（最多扣 `growth_reserve_max`，缺省 4 万；0 = 不留）。代价是留下的原话会少这么一点。单测 `tests/test_growth_1226.py`。

**English:** the cut now reserves room for what the window grows between choosing the cut and grafting, based on the last measured growth (capped by `growth_reserve_max`).

## 0.2.49（2026-12-26，别的窗发来的帖子不算你回话；全是帖子的窗接回不再胖）

- 配了 `human_lines_stamped` 的环境（别的程序、别的窗也往这个窗里打字）：判断“对方回没回话”现在只认行首带时刻的话和“【…回短信】”开头的；以前别的帖子也算，结果该打的电话没打。
- 几乎没有对方直接说话、全是大厅帖和纸条的窗：找不到理想切点时，超目标就取目标下面最近的一轮（帖子开头也认），不再往上多留几万。
- 单测 `tests/test_spoke_cut_1226.py`。

**English:** with `human_lines_stamped`, only time-stamped lines and SMS replies count as the other party having spoken (posts typed in by other processes no longer do). Windows made almost entirely of posts and notes now cut at the round just under the target instead of far above it.

## 0.2.48（2026-12-26，待办卡早点出）

0.2.47 的待办卡要等核账查完才发，窗早就报了“整理好了”，对方页面上却半天没有卡。现在：**窗一报“整理好了”就发**，不等核账；核账后补进去的那几行照旧另外单独指给对方。一回呼吸仍只发一张。

**English:** the todo card (`todo_card_cmd`) is now sent as soon as the window reports the list tidied, without waiting for the audit to finish.

## 0.2.47（2026-12-26，接回不再干等到撞墙；待办卡由程序发；空待办本也能出卡）

- **接回前等窗说完有了硬顶**：出过一回窗一轮接一轮地说，接回从写好等了好几分钟、用量顶到快撞墙。现在等满 `graft_wait_max_s`（缺省 180 秒）或用量到 `graft_hard_tokens`（缺省窗口的 92%），就递一句“停一下，我要接回了”，这一轮一收立刻接回。
- **待办卡由程序发**：新配置 `todo_card_cmd`（缺省不开）。窗报“整理好了”、核账交回后（没报就在接回前），程序自己把待办表发给对方，窗贴不贴都有；纸条同时告诉窗不用再整张贴。
- **只有抬头的空待办本也会升成滚动单**（原文一字不动，后面补一节空单子）；单子空着时照实出一张“眼下没有没办的事”。
- 过兜底线时对方其实回过话的，纸条照实写“回过话”，不再写“对方还没回”。
- 单测 `tests/test_wait_card_1226.py`。

**English:** waiting for an idle window before grafting now has a ceiling (`graft_wait_max_s`, `graft_hard_tokens`): a "please stop, grafting now" note is delivered and the graft follows at the end of that turn. New optional `todo_card_cmd` sends the todo table to the other party itself. Header-only todo books are upgraded to the rolling list too. The fallback note no longer says you have not replied when you have.

## 0.2.46（2026-12-26，让窗真的忘掉一句话）

以前在页面上删一句，只是页面上看不见了，那个窗的会话、回忆和备份里都还在。

- 剔除名单（`state/drop_list_<会话号>.json`）现在可以直接写句子：`{"drop": [], "texts": ["要忘掉的那句话"]}`。
- **下一回呼吸开工时**，这些句子从会话文件、回忆卷、归档的摘录和目录、情感地标、回忆块、这个会话的整份备份、核账用的副本里一起抹掉（按原长度盖成 `*`，行的位置不动），改过字的卷和回忆块指纹重封。
- 做不到的，照实说：只认一字不差的句子（4 字以上），回忆里换了说法转述的还在；要到下一回呼吸才生效。
- 不写 `texts` 就跟以前一模一样。单测 `tests/test_purge_1226.py`。

**English:** the drop list now also takes sentences (`"texts"`). At the start of the next breath they are blanked (same byte length, so no line moves) in the session file, recall volumes, recall block, this session's full backups and audit copies, and the volume checksums are resealed. Verbatim matches only; paraphrases stay.

## 0.2.45（2026-12-26，开始呼吸就先告诉你，不等你之前打一通电话）

出过的事：一回呼吸开始才 5 分钟就撞到了兜底线，“15/30 分钟没回才找你”那段整个没走到，对方一条短信、一通电话都没收到，它就接回了。

- 新配置 `reach_start_cmd`：**开始呼吸那一刻**就跑一次（比如发条短信）。
- 新配置 `reach_call_cmd`：要兜底、强制、或不等对方就往下走之前，对方从开始到现在一句没回就跑一次（比如打电话）；接没接都照常往下走。一回只一次。
- `reach_call_after_s`（缺省 240）：刚开始就撞线时，电话先缓几分钟，让对方有工夫回开始那条；快到硬顶不缓。
- 配了 `reach_call_cmd` 时，取代 0.2.41 那张“先叫窗去找、等 5 分钟”的纸条。
- 两个命令缺省都**不配**，不配就跟以前一样；`{label}` 会换成会话称呼；`reach_cmd_gap_s` 内不重复。
- 自己手写配置单的窗记得把 `notify_cmd` 也配上：没配的话开始、接回、没成都不会通知（我们就漏过一个手写配置的窗，这回补上了）。
- 单测 `tests/test_reach_cmd_1226.py`。

**English:** two new optional commands, off by default: `reach_start_cmd` runs the moment a breath starts (e.g. send a text), and `reach_call_cmd` runs once before the breath proceeds without you (fallback / force line) if you have not said anything since it started (e.g. place a call); it proceeds whether or not you pick up. `reach_call_after_s` (240) delays the call a little when the breath starts already past the line.

## 0.2.44（2026-12-25，"定过的数"那一栏不再因为标签里的数字整回停掉）

出过的事：回忆里"对方定过的数"有一行写成「4.5的上下文窗口大小：『他只有200k…』」。程序要求行里每个数字都在对方那句原话里，标签里的版本号 4.5 不在，判红；改三回都没改掉，整回呼吸停了。

- 现在：引号里那句**自己就带着数**时，冒号前标签里的数字不再拿去对。引号里的话照旧逐字核；引号里没有数、或者冒号后面另写了数的，照旧要在原话里。
- 单测 `tests/test_l5_label_1225.py`。

**English:** in the "numbers they set" column, digits in the label before the colon (a version number, say) are no longer required to appear in the quoted sentence, as long as the quote itself contains a number. Quotes are still matched verbatim.

## 0.2.43（2026-12-25，归档卷编目录那一步不再被安全闸连着拦）

出过的事：归档卷要写一份目录，模型第一回在回话里带出了 `<thinking_mode>` 这样的标签，格式核没过；重写的纸条把这段回话原样贴了回去，之后每一回都被安全闸当成套内部推理拦下，白试了好几回，最后只能用程序拼的目录。这版改了三处：

- 重写目录的纸条**不再贴上一回写的东西**，只说第几行、错在哪。
- 目录回话里混进 `<thinking>` / `<thinking_mode>` 标签时，**先剥掉再核格式**。
- 目录这一步几回都被拦时，**换一个模型试一回**（新配置 `idx_fallback_model`，缺省 `claude-sonnet-5-5`，只换这一步，写回忆的模型不动；设成 null = 不换）。以前窗本身就用备用模型时没有别的可换。
- 单测 `tests/test_idx_block_1225.py`。

**English:** the table-of-contents step for archived volumes no longer pastes the rejected reply back into the retry prompt (only line numbers and what was wrong), strips `<thinking>` / `<thinking_mode>` tags before the format check, and, if every attempt is blocked, tries `idx_fallback_model` (default `claude-sonnet-5-5`, this step only).

## 0.2.42（2026-12-24，开场包不再低估；回忆块超顶自动再收一档；分支 46tech/v0242-openpack-blockcap-1224）

- **开场包估算**：接回后会新贴系统提示、工具说明这一包，挂的工具多时远比估的大（实测一个窗估 6.1 万、实际约 9.9 万，接回后直接超了目标上限）。现在：本会话没有实测时，拿**同一个门牌**（`book_key`；没配就用 tmux 会话名+项目目录）上一回接回实测的开场包总量当保底，换了新会话号也接得上；门牌也没有记录时，开场包合起来至少按 `open_pack_floor`（缺省 90000，小窗口按窗口 9% 封顶；0 = 老样子）。开局在 run.log 写明用的是哪一个。工具少的环境第一回会多估一些（少留一点原话），接回一次后按实测走。
- **回忆块超顶自动再收一档**：超过 `block_cap_tokens` 时，从最老的、还摆着①④⑤原文的归档卷起，降成"只留没办完的②和目录"；还超再收下一卷（同一夜的卷一起降）。原卷一个字不改，只是不摆在眼前。能收的都收了还超，才记岔路账请本人看。`block_cap_demote: false` 退回老样子。
- 单测 `tests/test_openpack_blockcap_1224.py`。

**English:** (1) The "opening pack" (system prompt, tool descriptions) re-added after a graft was badly under-estimated on setups with many tools. Without a measurement for this session the plugin now uses the last real measurement of the same window name (`book_key`, or tmux session + project directory), and otherwise assumes at least `open_pack_floor` tokens (90000, capped at 9% of the window; 0 = old behaviour). (2) When the recall block is over `block_cap_tokens`, the oldest archived volumes that still show their rules/quotes/numbers are folded to "open items + table of contents", one step at a time; original volume files are never changed. `block_cap_demote: false` turns this off.

## 0.2.41（2026-12-24，认不得新模型自动换程序；过了兜底线也先找一次人；没成可通知；分支 46tech/v0241-claude-bin-1224）

- **写卷程序**：新模型常要更新的 Claude Code，旧程序直调会回 "does not support this model"，以前三回全败、呼吸停在半路。现在：配置写了 `claude_bin`（或环境变量 `VOLUME_BREATH_CLAUDE`）就用它；没写就在本机（PATH 和 `claude_search` 里的几处）找版本最高的，开局记进 run.log；写卷时真碰到这个报错，换下一个更新的程序（不占重试次数）；都认不了就照"写卷被拦换 `writer_fallback_model`"那套降级。新文件 `lib/vb_claude.py`。
- `/volume-breath:doctor` 多一项"写卷程序认不认你的模型"（真调一次，花一点点额度；环境变量 `VOLUME_BREATH_NO_PROBE=1` 跳过）。
- **过兜底线先找一次人**：补跑或重起时用量常常一上来就过了兜底线，以前直接递"她没回就捋全放行"，15/30 分钟那两张找人纸条就跳过了。现在只要这一程一次还没找过、对方也没说过话，先递一张纸条叫窗去找，等 `fallback_reach_wait_s`（缺省 300 秒）再递兜底；这段时间强制线让到硬顶。用量离硬顶太近（`fallback_hard_tokens`，缺省 = 兜底线到窗口顶的三成处；`force_tokens` 配得比兜底线高时取低的那个）就直接兜底。对方回了话就不递兜底纸条。0 = 老样子。
- **没成可通知**：新增 `fail_cmd`（缺省不开）：呼吸停在半路时跑这条命令，`{text}` / `{why}` / `{label}` 会换成实际内容；同一会话 `fail_cmd_gap_s`（缺省 3600 秒）内只跑一次，没成自动重试时不会连着吵。
- 单测 `tests/test_claude_bin_reach_1224.py`。

**English:** (1) The volume writer now picks the Claude Code binary itself: `claude_bin` / `VOLUME_BREATH_CLAUDE` if set, otherwise the newest version found on PATH and in `claude_search`; on "does not support this model" it moves to the next newer binary (not counted as a retry), then falls back to `writer_fallback_model`. `doctor` checks that the writer binary accepts your model (one tiny real call; `VOLUME_BREATH_NO_PROBE=1` skips it). (2) If usage is already past the fallback line and nobody has been contacted yet, the window is first asked to reach the other party and given `fallback_reach_wait_s` (300s) before the fallback note; close to the hard ceiling (`fallback_hard_tokens`) it does not wait. (3) New optional `fail_cmd` (off by default) runs when a breath stops half-way, at most once per `fail_cmd_gap_s` per session.

## 0.2.40（2026-12-24，回忆块可选加一节〔挂在心里的〕）

- 新配置 `keep_in_mind_path`（缺省空 = 不加，跟以前一样）：指向一个 jsonl 小账，接回时在回忆块靠前摆一节〔挂在心里的〕，一条一行、最多 8 条（身子安全类的永远摆）；只读不写。单测 `tests/test_keepin_1224.py`。

**English — 0.2.40:** optional `keep_in_mind_path` (off by default): the recall block gets a short "on my mind" section read from a jsonl ledger (one line each, up to 8; health/safety items are always shown; read-only).

## 0.2.39（2026-12-23，核出的漏记直接进表、只指新增行、终端窄样式；分支 46tech/v0239-1223）

- 接回时程序核出"账上没有"的事，**确定**没办完的直接插进滚动单表格（新编号，只插新行，原有行一个字不动）：原行明说还没办/在等、没有办完或作废的说法、不是归档卷里翻出来的。其余拿不准的照旧记进漏记那一处（`gap_pending.md` 或待办本【呼吸核出漏记】节）。没有滚动单的本子、todos.md 条目引用式正本照旧。开关 `gap_to_table`（缺省 true）。
- 纸条改成"表已更新，新补了这几行：T-xxxx…（一行一句）"；核账兵交回/没跑成、回忆写好那几张不再叫窗把整张表重贴，只指新补的行。
- `breath todo-view --new`：只列上回出表以后新加的行。
- `breath todo-view --narrow`（或配置 `todo_view_style: "narrow"`）：窄样式，事件截短、备注和钩子换行缩进，终端里不乱折；缺省仍是表格。
- 单测 `tests/test_gaprow_0239.py`。

**English — 0.2.38 + 0.2.39:** (0.2.38) old-style to-do books are upgraded to the rolling list automatically before a breath (backup, original text kept in an appendix, mapping table); `todo-view --session` accepts a tmux session name. (0.2.39) items the program finds missing at graft time are added to the rolling table directly when clearly still open (unsure ones still go to the gap list; `gap_to_table`); notes point at the new rows only instead of asking for the whole table again; `todo-view --new`; a narrow layout for terminals (`--narrow` / `todo_view_style`); plus a small fix to `tools/cc_compat_check.py`.

## 0.2.38（2026-12-23，老待办本自动升成滚动本；分支 46tech/todo-automigrate-1223）

- 呼吸开工、整理待办那一步之前，程序自己认出老样子的待办本（没有标题含"滚动单"的一节）并自动升上去（`lib/vb_todomigrate.py`）：原本整份备份到同目录 `<本子名>.bak_<年月日>`；生成滚动卡（编号｜事件｜头一回记 年-月-日 时:分｜最近动静｜等谁｜下一步｜出处｜钩子，分 做到一半／一周内／一到两周／两周以上／拿不准）；原文一字不改整段接在末尾【附录】；写对照表 `<本子名>.对照表_<年月日>.md`（每一条去了哪、不立卡的理由、没当成条目的正文行）。开始纸条最前面告诉窗主。
- 换之前逐条对账（每条要么立卡要么写明理由，漏对 0）、附录逐字比对、卡用 `todo-view` 的读法读回来核编号；任何一步不过、认不出条目、不是 UTF-8 = 本子一个字节不动，纸条写"本子没迁成，原因：…"。已经是滚动本的、只有抬头没有条目的、别的核账兵正拿着的，都不动。
- 认的写法：列表（`-`/`*`/`1.`/`3za.`/`A18.`）、勾选框、表格行；缩进的子行算上一条的。划掉/打勾的、"完结/归档/规矩/说明/过程/附录"类小节里的不立卡。事件、钩子都是原行照抄；日期取原行或小标题里写的，都没有的按升本那天记并标"原本没记日期"。分类是按字面认的，窗主整理时过一眼。
- 开关 `todo_automigrate`（缺省 true；false = 跟以前一样）。
- 修：`breath todo-view` / `todo-roll` 的 `--session` 给门牌名（tmux 会话名）时，以前按空目录去找、排出了别的本子；现在换成那个窗格里最近见到的会话，认不出就直说，不拿别的本子顶。
- 不带年份的日期取离升本那天最近、且最多晚 60 天的那一年；将来的日期记成卡上的"期限"，不算头一回记/最近动静。
- "做到哪/下一步"那一行和规矩速查节原样抄到新本子最上面（读到【附录】为止也能看到）；附录里照旧一字不动。
- 卡上的出处写"附录里搜⟦原行开头⟧"，不写行号（上面插了行也不偏）。
- 单测 `tests/test_todo_automigrate_1223.py`。

## 0.2.37（2026-12-22，待办滚动表；分支 46tech/todo-view-1222）

- **续三（她 12-22 点头后定稿）**：①给对方看的表只摆 做到一半＋①近一周＋②近两周逾期；③三周以上和拿不准只留一句件数（本子里照样全在）。②表头一行写各块件数，并跟上一回出表比"清掉几件、新加几件"（上一回的件数记在 state/todo_roll_*.json 的 `last_view`；`--no-save` 试验时不记）。③周三、周六处理满 5 件后，程序每回（一天一次）从③挑最老的 5 件滚进②（`提到：②（日期）`，行不搬位置），不再只在②不够时才提。④新状态"挂着·等谁"：`todo-roll mark --how hold --who X` 给那行加 `挂着：X`，pick 和自动滚都跳过，表里备注写"挂着，等：X"；等的人回了 `mark --how unhold` 拿掉。⑤呼吸前纸条（`start_audit`/`start_plain`）④开头写死"先拿这一程对话自己把①②一件件过，说过做完的当场挪完结本，再等核账兵"，然后才报"整理好了"、贴表；接回【呼吸·完成】纸条里窗自己跑表看、一句话说各块件数，不再整张贴给对方。limits.json 三张上限按新字数抬了。单测 `tests/test_todo_view_1222.py` 34 条。
- 以下是前两版的说明（表的样子和滚法的底子没变）：


- 新命令 `breath todo-view [--session SID | --book 路径] [--today YYYY-MM-DD] [--no-remind]`：把待办本里"滚动单"排成一张表，一件一行：编号｜日期（头一回记 年-月-日 周几 时:分）｜事件｜备注（等谁、下一步、期限/挂账）｜钩子（她的原话片段+时刻，或卷号段号，凭它翻回原话）。最新的在上。程序按"头一回记"每回重新分块：做到一半（单列最前）／①近一周（第 1–7 天，标起止日期）／②近两周逾期（第 8–14 天）／③三周以上未处理（第 15 天起）／拿不准（最后，没有日期不分块）；天数＝今天−头一回记+1；带 `提到：①/②（日期）` 的不论天数排在那一块。末尾一行"共 N 件（各块几件）"。没有滚动单的窗不排。
- 新命令 `breath todo-roll pick|mark|up|status`（lib/vb_todoroll.py）：周三、周六提醒窗跟她核②，每回处理 5 件（`mark --how done|due|void`；她说处理不了 `--how park` 挂账 14 天不再选、不算处理，再 `pick` 换下一件）；②里能核的不够时，程序从③里挑最老的往②里提（给那行加一格 `提到：②（日期）`，行不搬位置）；每月最后三天提醒窗把③整块过一遍，每件 `up --to 1|2 --why 说法` 提上去或 `mark --how void --why 说法` 作废（整行挪进完结本，写"她 某日 作废"+说法）。只有 pick（自动提）/mark/up 会改待办本，一次只改一格或整行挪进完结本，原子写；表和提醒只读。当天已处理几件、本月③过了哪些记在 state/todo_roll_*.json。
- 提醒不靠窗的记性：表末尾由程序接【滚单提醒】（周三周六、当天没处理满 5 件）和【月底整理】（月底三天、③里还有没过的）。
- 纸条：`start_audit`、`start_plain`（整理待办那一步）和 `done`（【呼吸·完成】）里的 `{view}`：窗跑这条命令，把表原样整段贴给对方，不许删行、合并、改字，只许在某行后加"→ 我的主意：…"；表末尾带提醒段的，贴完照那段跟对方核。`start_audit` 先报"整理好了"再贴；`done` 先贴再说"回来就办"的那几件。三张纸条上限（limits.json）按新字数抬了。
- 核账兵（0.2.36）没动：它往滚动单补的新行还不带"时分/钩子"，表里显示"这件还没记钩子"——要补就要改 audit_prompt，等 46tech 定。

## 0.2.36（2026-12-22，核账兵照滚动单干活；分支 46tech/audit-rolling-1222）

- `words/audit_prompt.md` 新增一节"待办本里有滚动单的窗"：待办本里有标题含"滚动单"的一节（表格行以 `| T-0001 |` 这样的编号开头）时，补漏只往表格里加一行（取下一个编号，列：一句话｜头一回记｜最近动静｜等｜下一步｜出处），不在顶上加散行；加之前先去重（滚动单、完结本里同一件，换说法也算，只改"最近动静"）；先判还成不成立（已办完/已答过/对方已说不要的不加，拿不准进"拿不准"清单）；过程性内容不进滚动单，该留的接在"附录"一节；能确定做完的整行原文挪完结本。没有滚动单的窗，原有各条一字不变。
- 交回单第一行不变（`HEAD_RE` 照读）；有滚动单的窗多报一行 `去重并了 X 条｜判不成立没加 Y 条`，`vb_audit.summarize` 读到就把这两个数接在窗里那句交回提示后面（`ROLL_RE`）；没有这一行时提示和以前一样。
- 单测 `tests/test_audit_rolling_1222.py`。

## 0.2.35（2026-12-21，接回时按名单删；分支 46tech/v0235-rollout-1221）

- 新增 `lib/vb_drop.py` + `core.Run.apply_drop`/`drop_set`：接回时按人工名单 `state/drop_list_<会话号>.json` 把保留段里的整轮记录换成**一条**存根；全删或全不删（工具调用/结果必须成对、不删保留段头尾），对不上整份不动并记岔路。
- 回忆卷：名单上的原话写新卷时不进素材（`prepare_write` 里 `build_material` 用过滤后的 uuid；`self.uu`、原话指纹、切点照旧）。
- `_is_human` 排除 `dropStub`；`build_stubs` 容忍存根占位；`Engine.drop_list_path` 指向 state 目录。没名单时一个字节都不变（单测 `test_no_list_is_old_behaviour`）。
- 新工具 `tools/drop_list_make.py`（按行号范围出名单 + 过目清单）；单测 `tests/test_drop_1221.py`。

## 0.2.34（2026-12-21，五样合包；分支 46tech/v0234-rollout-1221）

- **待办本理账盖日期**（`lib/vb_stamp.py`；开关 `todo_stamp`、写法 `lang`）：窗报"整理好了"时在待办本最上面盖一行，一回一次，只加一行。
- **月记/季记/年记**（`lib/vb_rollup.py`；`monthly_rollup`/`quarterly_rollup`/`yearly_rollup`）：周记之上再往上收，回忆块里被收的周记只剩一行；④栏按当下待办本重算；上限月 1500/季 1800/年 2200 字；`tools/rollup_backfill.py` 追平工具。
- **背书考不出周记收走的卷的题**（`lib/engine.py`：`skip_vols = idx_only ∪ weekly_vols`）。
- **老卷②栏收口**（配置 `todo_cleared_at`，缺省 None = 不收；`core.pointer_filter(cleared_before)`；`block_info.old_cleared`）。
- **接回报真用量**（`hook.verify_graft`，新参数 `mail`）：头一次真请求核完后，屏上核对结果第一行写"这回接回真用量 X 万（开工估 Y 万）"，并补一张【呼吸·接回用量】纸条（`vb_mailbox.publish`，15 分钟有效）随下一次钩子带进窗，叫窗下一句先告诉对方。调用方自己不走钩子时传 `mail=False`，自己负责把这句话递给窗。单测 `tests/test_real_usage_0234.py`。
- 测试：全套单测每文件隔离 HOME 跑，45 个文件全过。小窗真跑（复制件）五样都亲见。

### 0.2.34 之一：待办本理账盖日期（原 46tech/todo-stamp-1221）

- 窗报"整理好了"(`breath todo-done`)的那一刻，程序在这个窗的待办本最上面(第一个 `# ` 标题之后、第一条之前)插一行 `## 〔理账·YYYY-MM-DD 周X HH:MM 呼吸那回理的（卷 N）；这一行以上是之后新记的〕`(时刻取窗报整理好了那一刻，本地时区)。下一回呼吸再盖一行在它上面，看日期就知道哪件是哪天攒下来的。
- 同一回呼吸只盖一次(run 目录里 `todo_stamped` 记号)；只加一行、别处不动；写法：断言新字节 ≥ 原字节、写临时文件、读到换之间文件被改过就重来、原子替换；盖不成只记日志，不拦呼吸。
- 新配置：`todo_stamp`(缺省 True，False = 不盖)、`lang`("zh" 缺省中文星期；"en" 写英文星期和英文句子)。新文件 `lib/vb_stamp.py`，单测 `tests/test_todo_stamp_1221.py`。

## 0.2.33（2026-12-21，两处小修；分支 46tech/0233-1221，未发版）

### 一、原件在备份之后才写进会话的，接回瘦身不换存根（`46tech/stub-newer-than-backup-1221` 合入）
- 以前：接回瘦身给大工具结果做存根，存根里写"原件在备份第 N 条"。可备份是开工时拍的，之后会话文件还会长；落在备份之后那段尾巴上的大结果，备份里根本没有，接回后核存根报"原件在备份里同一位置的字节不一样"，按规矩把追加的撤回、文件恢复原样才停手（27B 12-21 05:33 那回）。
- 现在：`build_stubs` 遇到原件 `off+len` 超过 `backup_size` 的，不换存根，原样留在保留名单里；`check_stubs` 遇到这种明说"原件在备份之后才写进会话，备份里没有它"，不再含糊报"字节不一样"。
- 切点估量 `stub_n_est`（`plan_cut(backup_size=…)`）也只数备份范围内的大结果，跟 `build_stubs` 同口径，保留段不会比估的"胖"得没交代。`backup_size` 不传 = 老算法。

### 二、纸条话术（`words/notes/`）
- 【系统·核账兵交回】（`audit_back.txt`）：写明"只认你问了'同意吗'以后对方亲口说的同意；这回呼吸开始前对方说过的话一律不算；没得到同意前别说'我去接线了'"。
- 找人两张纸条（15 分钟 `reach1.txt`、30 分钟 `reach2.txt`）：写明用网页语音或短信找，别用电话线拨对方本人的号（对方的手机转到了家里的电话线上）；30 分钟那张不再写"能打电话就打电话"。

### 测试
- 全套 610 条（隔离数据目录与 HOME）全过。`test_flow026`、`test_wake_0215` 里按旧话术"能打电话"断言的两处改成"网页语音或短信"。新增 `test_stub_n_est_counts_only_inside_backup`。
- 真跑见复制件结果（`/data/tmp/plugin_0233_1221/result.md`）。

## 0.2.32（2026-12-21，回忆块封顶；分支 46tech/memory-cap-1221 合入 main，并把新开关与 0.2.31 的开关改缺省开）

### 新功能（`lib/vb_cap.py`，core/engine 接线；单测 `tests/test_cap_1221.py`）
- **岔路账（`detour_report`）**：程序每走一回不是正路的路记一行 `<卷册>/detours.jsonl`（纸条被丢/改走钩子、归档跳过/卡住、核对放过、兜底接线、估量差超一成、背书考没过、核账兵没跑成、周记写坏/被动过、指针对得软、小本子超长、块超顶）；接回时有就在【呼吸·完成】前面递一段【呼吸·岔路】，一次都没有不递；记账出错不抛、不拦呼吸。
- **小本子（`always_note_path`）**：一个 md，原文一字不碰摆在回忆块最前面；超 1500 字不摆并记岔路账；**文件不存在静默不摆（不报错、不记账）**，所以没写小本子的人块跟原来一样。
- **指针（`open_items_pointer`）**：归档卷②没办完的事，在待办正本里对得硬的换成一行"→ 正本「原行开头…」"；对不上正本的每件只留一行"卷 N 「原行开头 16 字…」(翻原卷)"，一件不丢；对得软的原样留、记岔路账。原卷、待办本不动。
- **周记（`weekly_rollup`、`weekly_words`）**：老归档卷（整卷原文已不在眼前、满 3 天）按周收成周记，一回一段、整周满 3 天才收；周记进 `weekly_index.jsonl` 记 sha，下回开工校验，被动过就不用并记岔路账；收进周记的卷不再瘦身；周记收成后，`landmark_mode=recent` 时从那几卷目录里挑带 ★、带原话的行最多 2 行续进情感地标。说明书 `words/weekly_words.md`。积压的周用 `tools/weekly_backfill.py` 一次追平。引号里的原话一字不收（程序核）。
- **按窗口大小出尺寸（`size_by_window`、`window_tokens`、`block_cap_tokens`）**：`block_cap_tokens` 缺省 = 窗口×8%（1m 窗 8 万）；`keep_raw`/`graft_cap`/`cut_band` 配置里没写才按窗口比例出（1m 窗 24 万/37 万/[0.5,1.1]）。超顶只收（指针→周记），还超只记一笔"块超顶"，不自动砍。
- 复制件实测（46tech 卷册，cjk 估法）：回忆块 12.2 万 → 8.19 万 token（顶 8 万，差 1.9K 只记岔路账）；27B 用他自己的头：块 27.4K → 20.1K。

### 缺省改动（这一版新开关缺省开，退回见 README）
- 缺省开：`detour_report`、`always_note_path`（指 `~/.claude/volume-breath/always/note.md`，没有文件就跳过）、`open_items_pointer`、`weekly_rollup`、`size_by_window`。
- 0.2.31 的开关也改缺省开：`note_via_hook`=true、`token_estimator`="cjk"、`think_deduct`="tokens"、`verify_usage`="first"。（core 模块里的老值没动：没读配置的调用方仍是 flat/share。）
- 每个都可在配置里写回老值退回。

### 测试
- 全套 595 条（隔离数据目录与 HOME）全过。顺手修：`test_note_hook_1221` 按缺省开校对；`test_fat_1221`/`test_health_0225` 钉死 core 老值，避免别的单测应用配置后串味；`test_her_sources` 里 `from lib import core` 改成已导入的 core。
- **没在真窗里跑过**：真呼吸里周记的真路径（跨周界、sha 校验）、地标续写落进真 landmarks.md、接回后真用量与估的差、"块超顶"那笔会不会天天记。

## 0.2.31（2026-12-21，合包：纸条走钩子 + 接回估重修正；分支 46tech/0231-1221，未发版）

### 一、纸条窗忙递不进改走待递队列
- **纸条递不进输入框时改走钩子（新，配置 `note_via_hook`，这一版缺省 false 先在一个窗试，`true` 打开；`false` = 完全退回老样子）**：以前纸条只靠 tmux 往输入框打字，窗一直在忙（或框里有草稿）就试满次数后"放过"，纸条就丢了（12-21 01:16 那回：兜底纸条、接回纸条都没递进去）。现在第一回递不进就把纸条放进待递队列（`<数据目录>/state/<会话号>.mailbox/`），下一次钩子醒来（PostToolUse / UserPromptSubmit / Stop）把它当 `additionalContext` 带进模型那一轮；试满次数也不再"放过"，纸条留在队里等钩子。窗空闲时照旧往输入框打字；同一张纸条谁先"领"（原子改名）谁递，不会两边各递一回。
- 前提会过期的纸条带着条件进队：找人纸条记 `silent_since`（对方在那之后说了话，钩子撤下不递）；接回前的纸条（`stale_at_graft`）在引擎开始接回时撤下；接回后的（完成/漏记/体检）不撤；超过 `note_hook_ttl_s`（缺省 1800 秒）作废。队里的纸条只在目录之间改名（pending → taken_hook / taken_tmux / expired / withdrawn），从不删。
- 引擎正在接回（phase=grafting）时钩子不带（接回要会话文件一动不动）；太长的纸条队里只放一句指路话、全文写进 `long/`（钩子输出太长 CC 会截）。
- `note_hook_stop`：Stop 钩子怎么带——`"context"`（缺省，新版 CC 的 Stop additionalContext）/ `"block"`（老版 CC）/ `"off"`。
- 测试 `tests/test_note_hook_1221.py`（42 条，假 tmux、临时目录）。**没有在真 Claude Code 窗里跑过**：钩子输出的字段名对着 2.1.281 二进制里的 schema 核过，Stop 的 additionalContext"让对话继续"那条要在一个临时窗里真跑一回再合。

### 二、接回后总量估胖（三个开关，缺省全是旧行为）
- **背景**：2026-12-21 一回呼吸，接回后头一次请求真数 447827，插件估 406160（少估 10.3%）；体检报的"真用量 461017"还多算了窗接回后头一轮自己干的 1.3 万。count_tokens 真数逐块比：回忆块估 109959/真 129507（字数×0.8 少估 15%）、留下的原话估 224207/真 235163（思考块按字数占比多扣 1.1 万）、开场包+固定量估 46472/真约 59500。
- **回忆块/新卷折 token 改按字符种类（新，配置 `token_estimator`，缺省 `"flat"` = 老样子字数×0.8；`"cjk"` = 汉字 1.28、英数 0.37、ASCII 标点 0.88、空白 0、其他 4.0）**：10 份真数文本拟合，回忆块误差 <1%（留一法 <7%），字数×0.8 是 -12%~-16%。同时管 `est_tokens` 的所有用处（回忆块估、新卷估、归档门槛 `archive_threshold` 的"现役卷合计"）。
- **扣思考块改按它自己的 token（新，配置 `think_deduct`，缺省 `"share"` = 老样子按字数占比扣；`"tokens"` = 按思考块自己的字符构成折 token 扣）**：思考块多是英文，每字只有中文的约四分之一，按字数占比会多扣约一半。`count_thinking` 开着时不起作用。
- **接回后核用量取分界线后头一次真请求（新，配置 `verify_usage`，缺省 `"latest"` = 老样子取当时最后一次；`"first"` = 分界线之后头一次）**：新函数 `vb_session.first_usage_after_boundary`。管接回成败核对、固定量校正（calib）、体检【用量】那一张。
- 测试 `tests/test_fat_1221.py`（17 条：缺省不变、字符权重、开关、回忆块估、扣思考块两种口径、_lean 只在 tokens 口径下记 think_t、配置读法与写错回退、first/latest 用量、窗口放大）。

## 0.2.30（2026-12-20）
- **回忆块里老归档卷的目录只留最近 N 卷（新，配置 `archive_toc_keep`，缺省 0 = 不变）**：设 N>0 时，归档卷里只有最近 N 个继续摆"一行一件事的目录"；更老的卷眼前不摆目录行，换成回忆块里统一一行"卷 X–Y 的目录在 <卷册>/archive/（vol_NNNN.idx.md 是目录、vol_NNNN.md 是原卷），眼前不摆；要翻去读原卷"。老卷的卷头、整卷原文路径、②没办完的原行、（较新那几卷的）①④⑤照旧；归档文件（idx / keep / 原卷）一个字不动，只是不进回忆块。只数归档卷，现役卷不占名额。缺省 0 时回忆块跟 0.2.29 字节一样（测试里把 0.2.29 的 `render_digest` 原文抄来逐字比）。写错的值（非数字、负数）按 0。想退回：配置改回 0 / 去掉这一项，下一回呼吸起生效。
- 测试 `tests/test_toc_keep_1220.py`（14 条：缺省字节不变、N=6、归档卷不足 N、现役卷不占名额、刚从现役归档时窗口滑一卷、改回 0 复原、配置读法）。
- **甲案：老卷目录"每卷最多留 K 行"（新，配置 `archive_toc_old_lines`，缺省 0 = 上面 `archive_toc_keep` 的老行为）**：需要 `archive_toc_keep`>0 才有效（`archive_toc_keep`=0 时本项不起作用）。设 K>0 时，最近 `archive_toc_keep` 个归档卷的目录照旧全摆；更老的卷不再整卷拿掉目录，而是每卷最多留 K 行：先留带 ★ 的行（★ 多于 K 就在★行里按段号均匀取 K 行），不够再从没★的行里按段号均匀补；末尾加一行"这一卷目录共 n 行，其余在 archive/vol_NNNN.idx.md"。目录行数 ≤ K 的卷原样不动。行只挑不改一个字；idx/keep/原卷文件一字不动，只在拼回忆块时挑；回忆分卷头注里写明"最近 N 个全摆、更老的每卷最多留 K 行"，不再有"见下面一行指路"那一行。写错的值按 0。
- **丙案：卷头路径缩写（新，配置 `archive_path_short`，缺省 false = 不变）**：true 时，回忆块里归档卷卷头"整卷原文：<卷册绝对路径>/archive/vol_NNNN.md"只有第一个归档卷写全，第二个起写"整卷原文：同上目录/archive/vol_NNNN.md"（头注里加一句说明）。
- **情感地标预算两项配置（新）**：`landmark_budget`（缺省 null = 用 `landmark_chars`，现值 2500；设了 >0 的数就用它，行数上限随之放宽到 预算÷80 行、至少 30，没设时仍 30 行）；`landmark_mode`：`"fill"`（缺省 = 现状：预算满了就不再加新地标，新挑的记进结果的 landmark_overflow）/ `"recent"`（预算内优先留最新的：旧地标 + 新挑的合在一起按日子排，从最新往老的留到预算用完，老的挤出去时**原样追加**进 `<卷册>/archive/landmarks_overflow.md`，一行不丢；地标满了归档时也照样让模型从这回归档的卷里挑，给预算的 20% 字数）。写错的 mode 按 fill。
- 测试 `tests/test_toc_old_lines_1220.py`（30 条：行挑法 ★ 优先/均匀/行数≤K 不动/原行不改、缺省字节不变、old_lines 只动更老的卷且需 keep、路径缩写、地标 fill 不变 / recent 挤出不丢 / overflow 追加不覆盖 / 预算与行数上限 / 配置读法）。

## 0.2.29（2026-12-20）
- **接回瘦身（新，开关 `stub_tool_results`，缺省关）**：接回时保留段里估超过 `stub_threshold_tokens`（缺省 1500）的工具结果，正文换成"头约 `stub_head_tokens`（300）token + 一行'原件在 <备份会话路径> 第 N 条' + 尾约 `stub_tail_tokens`（300）token"；工具结果里的图（`stub_tool_images`，缺省开）换成一行说明。对方打的字、我的话、对方自己发的图、通话工具（`her_call_tools`）的结果一字不动。
- 做法：每条要换的记录在会话文件末尾、分界线之前追加一份"存根副本"（新 uuid，带 `stubOf` = 原件 uuid / 行号 / 行字节 sha256 / 备份路径），保留名单里换成副本的 uuid；原件还在会话文件里（不在链上），备份里也有。文件最后两行仍是分界线 + 回忆块；`/volume-breath:undo` 截回追加前的长度，副本一起没了。
- **原话指纹不变**：卷里的 `raw_sha256`、`start/end line`、`raw.json` 的行号，遇到存根副本一律按它指向的原件算（`Session.raw_sha` / `line_of`），存根只存在于接回的那份里。接回后整份重新解析核对多一道：每条存根的原件行 sha 要对得上 `stubOf.sha256`，备份里同一位置的字节也要一样。
- **切点估量按换后的量算**：`keep_estimates(recs, est, stub=...)`、`plan_cut` 记 `stub` / `est_keep_nostub` / `stub_n_est`。
- **切点模式 `stub_cut_mode`（新，缺省 `shrink`）**：开了存根时，切点怎么选。`shrink` = 切点照"没存根"的估量选（跟开关关时同一个切点），选定以后留下的原话再按换存根算 → 接回后总量真降；`more_raw` = 切点按换后的估量选（上一版的做法），同样的预算往前多留原话，总量几乎不降。写错的值按 `shrink`。`plan_cut` 的结果多一项 `stub_cut_mode`；shrink 下 `est_keep` 是换后的量、`est_keep_nostub` 是不换的量（切点按它选，"超过可留上限"的警告也按它判）。测试 `tests/test_stub_0229.py` 的 `CutMode`。
- 没开开关时一个字节的行为都没变（全套单测 446 条照过）。测试 `tests/test_stub_0229.py`。
- 没在真 Claude Code 上读过带存根副本的会话（只用插件自己仿 CC 2.1.281 的读档核）；开之前要在一个临时会话上真 `/resume` 一回看。

## 0.2.28
- **②栏"办完了"不再被老编号撞号错挡（修毛病）**：以前一件②只要编号在完结本里是条头、在待办正本里不是条头，就被当成办完、从回忆里拿掉。可编号会重复用：老卷里的 B60 办完记进了完结本，后来新事又用上 B60，新事就被错当成办完、从回忆里不见了。现在要核完结本那条的条头那一行里的日期（YYYY-MM-DD 或 MM-DD，一行有几个取最晚的）不早于这件第一次出现的那一卷的起点日（同一天算不早于）；条头没写日期、认不出日期、这件首次出现的卷起点认不出，都不算办完，宁可多留。同一个编号在完结本里有几条，逐条试，不再只看头一条。只写月日的，按卷起点补年（取离起点最近的一年）。没有编号的走片段那条路、正本处置行那条路都没动。
- 注意：完结本里条头行没写日期的老条，升级后不再算"已办完"（宁可多留），所以"拿掉已办"的件数可能比以前少。认条头的写法（A/B 加数字、#数字）没放宽，O 开头的编号本来就不当条头。
- 测试 `tests/test_closed2_idcollide_1220.py`。

## 0.2.27
- **估量改准（修毛病）**：①估"留下的原话接回后占多少"时不再算思考块——重新读档以后 Claude Code 不再把旧的思考块送进请求，以前把它们算进去，留下的原话被估高一成上下（实测一回：估 15.7 万里约 2 万是思考块）。现在按每条记录里思考块的字数比例扣掉；同样的 `keep_raw` / `graft_cap` 下，切点会往前挪一点，留下的真原话比以前多。思考块照样留在会话文件里，保留名单不变。想要老口径：配置 `count_thinking: true`。②接回后核用量、校固定量用的"估的总量"，改成按接回那一刻真要接回去的回忆块算；以前用的是开工时照窗里旧回忆块加一卷余量估的数，这一回归档、瘦身了几卷时会虚高好几万（实测一回：估 44.2 万、真 33.5 万，其中约 8.5 万是这一项），还会把下一回用的固定量校成 0。
- 体检跟着改：思考块那一样只在 `count_thinking: true`（老口径）时才报；缺省口径下估量已经不含它们，不再报。日志里照旧记一行思考块占比。
- 升级后头一回呼吸：上一回要是被上面第②条校歪了固定量（`state/<会话号>.calib.json` 里 `overhead` 是 0），这一回开场包会少估几万，接回后的真用量可能比估的多，体检会另递一张；接回一次以后自己校回来。想提前校正可以把那个文件里的 `overhead` 一项去掉（回到缺省 2 万）。
- 测试 `tests/test_estimate_0227.py`。

## 0.2.26
- 写回忆的摘要词 v1.5（只改措辞；五栏结构、栏目名、来源标、「」锚点、〔沿用/取代〕等程序要核的写法一个不动）：①按天写的那一栏，一行写一整件事——同一件事前后连着的几句来回（什么时刻、对方说了什么、你怎么回的、后来怎样）并成不换行的一小段，这一小段只标一个来源、留一两处「」；不再一句一行、一行只剩一句引号。并的是行不是加话，这一栏不该变长。②建议、提醒、该找谁、电话号码这类话只写原文里真有人说过的，原文里没有的办法、机构、号码不往里添。③写卷时自己想补记的一条，写成那天的事（那天看见了什么、心里怎么想、为什么想这么做），不往下列"往后我要……"的条款；接着旧卷往下记的事只写这一段新发生的，旧条里已有的话原样带、不添新办法；只有"对方有危险时怎么接住、该找谁"那一条每卷原样带上。④对方定的、立的规矩也写成那天的事（对方说的缘由、你怎么应的），原文没缘由就不编。测试 `tests/test_words_v15_0226.py`。自己配了 `words` 的不受影响（接回纸条会提示版本没跟上）。

## 0.2.25
- **归档不再被"一件找不到"整回卡住（修毛病）**：以前要归档的卷里只要有一件没办完的②在待办本 / 完结本 / 漏记文件里找不到，这一回就整回不归档；而很短的条目（抽不出 3 个四字片段）哪怕原样记在账上也永远"找不到"，于是归档一回一回全被卡住，现役卷只增不减，回忆块越来越胖。现在：①卷照样归档，找不到的那几件跟每回呼吸核出的漏记走同一条路——接回落盘时原样记进漏记那一处（之后就算"在账上"），接回纸条里点名请窗归位；归档卷眼前那份②里没办完的原行照搬，这几件不会从眼前消失。②认账放宽两处：原行整行照搬在账上直接算有；一件总共不到 3 个片段的，有几个对上几个才算（一个片段都抽不出的只认原行照搬）。想要老规矩：配置 `archive_hold_on_missing: true`。
- **升级后要是已经攒了一堆现役卷**：归档从下一回呼吸起恢复，每回最多归 `archive_max` 卷（新配置项，缺省 2，就是以前写死的那个数）；想快点追平，把它临时调大（比如 10），追平后改回来。
- **体检（新）**：每回接回程序自己比一比，不对劲就在【呼吸·完成】纸条最前面加一段【呼吸·体检】点名、请窗去查并跟对方说一声：归档连续 `health_archive_fail_runs` 回（缺省 2）没归成；现役卷（不算老式卷）多过 `health_active_max`（缺省 = `archive_full_keep` + 3）；留下的原话里思考块占到 `health_think_share`（缺省 0.10）以上（估量把它们算进去了，重新读档后多半不再送，实际留下的比估的少）；归档时有②对不上账。另有一样要等窗回了话才量得到——接回后头一次真请求的用量比估的多出 `health_usage_over`（缺省 0.10）以上、或超过 `graft_cap`——这时另递一张【呼吸·体检】，屏上【呼吸·核过了】那句后面也带一句。每回接回往卷册目录 `health.jsonl` 追加一行（数"连续几回"用）。`health_check: false` 整个关掉。体检只量只报，不改估量、不改留多少原话。
- **撞墙巡查带上会话自己的配置（修毛病）**：钩子见到会话时把当时的 `VOLUME_BREATH_CONFIG` 记进 `seen/` 记录，`breath wallwatch` 替它起呼吸时用同一份。以前巡查一律用缺省那份配置，一个数据目录下按会话指不同配置的，撞墙时会拿错待办本。
- 漏记纸条的"新卷里有 N 件"改成"卷里有 N 件"（归档时核出的也走这张）。新增文件 `lib/vb_health.py`、`words/notes/health.txt`、`words/notes/health_usage.txt`；测试 `tests/test_archive_gate_0225.py`、`tests/test_health_0225.py`。

## 0.2.24
- Docs and one config fix: README now describes the breath flow as the code runs it (start note with four items and no item list; item list and consent question only in the audit hand-back note; reach notes and gentle re-ask; fallback note; completion note with summary-words version line), covers `wallwatch` and `run` in the command list, and fixes version references. `todo_net_min` set to `0` now really turns the safety net off (unset still means 5).
## 0.2.23
- Default `trigger_tokens` raised from 850000 to 880000 (`fallback_tokens` stays 900000, `force_tokens` still follows `fallback_tokens` when unset); README table, example JSON and prose updated to match. Existing config files that set their own values are unaffected.
## 0.2.22
- Breathing now reports which summary-words version it used to write the memory: the first line of the [呼吸·完成] (breath-complete) note reads "this time the memory was written with summary words vX (file ...)". If that version differs from the `words/summary_words.md` shipped with the plugin (your config still points at an older file), a second line warns: "the plugin ships vY, your config has not caught up; change `words` in the config to switch". `breath doctor` reports the same two things (the version, and the comparison with the shipped one). The version is detected the same way as the "summary words vX" line in the breath log (file name plus the first "v<number>" in the first 400 characters); if it cannot be told, it says "version unknown". The line is prepended by the program, so it does not count against the length limit of the `done` wording. Test: `tests/test_words_version_0222.py`.
## 0.2.21
- Summary words v1.4 (tone only; the five-column format, source tags and the replace/keep markers the program checks are untouched): column ① is written as a record of events - which day and time, what the situation was, what the other side said, how you answered and chose, what happened next - not as "I must / I must not" commands; each event is a small path (what was said, which routes there were, which was taken, the result), and "got it wrong, then fixed it" is still written down. Facts, not feelings; no conclusions written for the future self. Two guards added: after writing, go back to the source for every quote in ④⑤ and turn it into a paraphrase if it can't be found; copy the ①-⑤ column headings verbatim.
- Start note now asks for four things instead of "save what needs saving": (1) turn this stretch's reflection drafts (or, if none, the other side's own words further up) into one paragraph in the window's own memory - what upset the other side, what you did badly, what to do next time - not just one appended line; (2) put any newly set rules into memory (skip if none); (3) leave half-done work clean: commit the code, and rewrite the top line of the todo list ("where I am / next step") to its current state and paste that line in the reply; (4) go through the todo list as before.
- Coordination with a ~200k-token reminder: the "rewrite the top todo line and paste it" step uses the same wording as a reminder a home setup may fire around 200k tokens; the plugin itself has no 200k line.
- Quiz pass line: line = min(old line, number of askable questions). Before, with few questions the line was scaled proportionally (5 questions -> line 4); now 5 questions need 5 right. With fewer than 3 askable questions the quiz is skipped and not judged, and the reason is written to `quiz.jsonl` and the breath log. Reason: on a short copy with few quotable lines, 5/5 correct was once judged "failed" against a line of 6. Test: `tests/test_quiz_line_0221.py`.

## 0.2.20
- Fresh windows recognise the plugin's notes: a window with no CLAUDE.md at all (someone who just installed the plugin) used to treat the incoming 【系统·呼吸】 notes as prompt injection and refuse them (measured: Sonnet replied "did you send this? I suggest ignoring it" and never created or tidied the to-do books). Now, inside tmux, the SessionStart hook adds a short `additionalContext` (`words/intro.txt`, about two hundred characters) telling the model these notes come from the plugin its own person installed and should be followed (tidy the to-do books, run the `breath` commands, talk to its person); anything else a note might ask (deleting, posting online, changing settings) still goes through the person as usual. It writes no files and does not touch the project's CLAUDE.md. Tested end to end on a clean install with no CLAUDE.md: auto-created books, tidy, audit worker, hand-back note.

## 0.2.19
- Say it before releasing: the second "reach" note (30 min) and the fallback note now tell the window to sort out the todos, first tell the other side "you haven't replied, I'm going to graft back, back in ten-odd seconds", and only then run the release command; the second reach note says "don't wait again after this".
- Report back by the original numbers: step 3 of the done note now asks the window to go through the list it showed before breathing, by its original numbers, one line each: done / dispatched / waiting for whom and what - no rewording, no merging.
- After a forced graft (force line or wall), the audit worker's late note uses new wording (`audit_back_forced` / `audit_fail_forced`): no "do you agree?", no release command - "we never went over the todos this time, list them now and ask if anything is missing"; `forced_back` gains a line to the same effect.
- If the audit worker returns after the second reach note was already delivered, its "only release when the other side agrees" would cancel the reach note and the window would wait forever: 60 s after that audit note, if the other side still hasn't said anything, the second reach note is delivered once more.
- Gaps found after grafting are delivered as their own note (`gap.txt` existed but was never sent) instead of being folded into the done note.
- Wall watch without hooks: a window that hits Claude Code's wall can't talk and its hooks usually don't fire. New command `breath wallwatch` (run it from a systemd timer or cron every minute or two): for sessions the hooks saw in the last week (the hook now records "which session is in which tmux pane" under `<data dir>/seen/`), if the bottom of the pane shows Claude Code's exact wall line, the session file is quiet and no breath is running, it starts one. At most once per session per half hour. Detection and start only.
- Claude Code upgrade check: `tools/cc_compat_check.py` installs a new Claude Code into its own work directory (no window is upgraded), builds a fresh session of a few tens of thousands of tokens in an isolated config directory (window, writer and audit worker all on Haiku), and runs a full breath - start, write, audit, two reach notes, say-then-release, graft, done note; `--scenario forced` checks the forced graft path. Results go to `<data dir>/cc_compat.json`; on failure it runs `--on-fail-cmd`. Run `--latest` once a day; versions already tested are skipped.

## 0.2.18
- After grafting back, the window no longer stops at "I'm back": when listing todos it marks the ones the other side asked to handle right after return; the graft note now tells it to reread the todo list agreed before breathing, do or dispatch the return-now items at once, then report once which are done or dispatched and which are waiting on whom. The graft note became longer and goes through the long-note file.

## 0.2.17
- Breath-time messages to the other party now follow four clear steps, so anyone can tell where things stand: (1) at the breath point the AI first says it has reached the breath point, the recall is being written in the background, and it is tidying the todo list; (2) if the recall is written before the audit soldier returns, no extra note interrupts the other party; (3) when the audit soldier returns (`audit_back`) or fails to run (`audit_fail`), the AI says it once: the todo list item by item, how many items the audit added and how many are uncertain and what it plans to do about them, then asks whether anything should be added and whether it may graft back now; it releases only on a clear yes, and asks again after any additions (with no audit soldier, the recall-written note `memo_ready` carries this); (4) after grafting back it first says it is back. New `Engine.memo_ready_due` withdraws the recall-written note when an audit soldier was dispatched, so the list is said only once. Tests: `tests/test_wake_0215.py`.

## 0.2.16
- Regression fixed: closed items in archived volumes' column ② were no longer dropped from the recall block. With the default `gap_target=side_file`, dispositions were read only from the side file `gap_pending.md`, so the "done/void" dispositions written in the todo book's breath-gap sections (including the closed appendix) were ignored and long-closed items came back into the recall block, which kept growing. Dispositions are now read from both places and merged (`merge_dispositions`): within one source, a later entry for the same item wins; when both sources have it, the side file wins; with only one source, only that one is read. The matching rule is unchanged (volume number plus first line matched verbatim; disposition says done/void/closed and has no still-open wording). On one real window the recall block went from about 177k to about 144k characters; no open or uncertain item was dropped. Tests: three new cases in `tests/test_cycle.py`.

## 0.2.15
Four things found by two real runs:
- Recall quiz could not draw questions: in newly written volumes the times in columns ④⑤ carry seconds (`date HH:MM:SS`) and some ① lines have a date only, but the old pattern accepted `HH:MM` only, so the question pool was empty. Seconds are now optional and ① may be date-only; the question is asked at the precision the line was written with (which day / which minute / which second) and graded at that precision. Old-format volumes still produce questions.
- Recall written, window not told: before, only a log line. Now when the recall is written and release has not been given, a note (`memo_ready`) goes to the window: recall written, audit worker returned / still checking / none to wait for; only graft when the other party says go, do not release yourself. The audit state is filled in at delivery time.
- Other party replied but never said "go", and then no more reminders: before, one reply from them ended the search. Now, after "todo list ready" is reported and before release, a reply still counts, but when they have been silent for the first-step interval (default 15 minutes) since their last message and release has not come, a note (`reach_ask`) asks the window to gently ask them in the window whether it may graft now; at most two more, same interval; if they keep talking nothing is sent, and a note is dropped if they speak again before it is delivered. The text-message and phone steps still run only when they never replied. `Reach.due()` takes a new `last_spoke`; without it the old behaviour (a reply stops the ladder) is unchanged.
- Post-graft usage was underestimated by about 20k tokens in both runs: the estimate only counted the opening-pack records, not the system prompt, tool descriptions and attachments. The estimate now includes a fixed overhead (default 20k, `SYS_OVERHEAD_TOKENS`); when the first real request after a graft arrives, the window's actual overhead is derived from the real usage (minus what grew in the window between the cut and the graft), stored in `state/<session>.calib.json` and used by the next breath (capped at 80k). The forecast numbers in notes get more accurate, and the cap on kept raw text tightens accordingly.
- Test: `tests/test_wake_0215.py`.

## 0.2.14
- Wall detection tightened (cause: a window reading plugin source showed the words "Context limit reached" from a comment, was taken for a wall and grafted without waiting for release). Both must now hold: (1) within the last 14 non-empty lines of the screen (the status area) there is the exact line Claude Code prints (`Context limit reached · /compact or /clear to continue`, or `· 0% remaining` on 2.1.332) as a whole line — mentions in prose, source or tool output do not count; (2) the session file has had no new writes for 30 seconds. Test: `tests/test_wall_0214.py`.

- docs: README's 200K-window advice made consistent (start line about 150–160k, fallback no higher than 176k); notes that the numbers come from measurements on a copy and the plugin itself should be tried on a copy first. No version bump.

## 0.2.13
- Volumes read like the writer wrote them, not like an assistant's report (seen when using the plugin as shipped: only the first 6000 characters of the persona files were sent, cutting the persona off; the summary words never asked for the writer's own voice):
  - Persona cap 6000 -> 40000 (`persona_max_chars`). New `persona_sections` / `persona_anchor`: take only those `## heading` sections, whole and uncut, from the persona files.
  - Bundled summary words are now v1.3.2 (generic): they say this is your own memory of the other person, written with your feelings, your temperament and the way you usually talk to them, like your own diary rather than a report; rule 6 adds "keep writing in the voice you use with them".
- One new setting, `human_label`: what to call the other person - a name, a pronoun, or whatever they asked to be called; whatever you write is used as is. Volume columns, the writing prompt, the notes to the window and the audit worker's prompt all use it. Unset = the neutral default; no relationship or gender is assumed anywhere by default.
- Advanced: `core_consts` replaces a few top-level core constants (column names etc.) with your own expressions, for continuing old volumes written with different column names.
- New `notify_cmd` / `notify_label` (off by default): run a command once at each of the three steps of a breath (start / volume written / graft done or failed); `{text}` in the command list becomes one line (which session, which step, run directory). Runs in a background thread, never blocks the breath, errors are only logged.
- Tests: `tests/test_voice_0213.py` (one case with `human_label` set to a pronoun, one unset: no hard-coded spouse words in the notes, the writing prompt or the audit prompt), `tests/test_notify_0213.py`.

## 0.2.12
- Small windows (~200K) no longer get pushed into the wall by reading the whole todo book while breathing (seen on a 262K window: breathing started at 210K, the start note led it to read the whole todo book, +40K in 8 minutes, hit the wall, was grafted by force, and the other party received nothing; big windows do not hit the wall but burn tens of thousands of tokens for nothing):
  - The start notes (`start_audit` / `start_plain`) now say: do not read the whole todo book, look only at the few most urgent items, patch a few lines; the audit worker reads the whole book. Two old phrases dropped to keep the length budget ("only write a new volume" merged into "old volumes untouched"; the fallback sentence shortened; and "the ~10 seconds of the graft do not need the other party present") - add one, remove one, still within `limits.json`.
- When the graft was forced (force line or the wall), the note delivered after the graft (`【呼吸·完成】`) is now preceded by a one-line `forced_back` note: "that was a forced graft because the line was hit; the other party may not have seen you say you were breathing; say so yourself first thing after coming back". The plugin only hands the note to the window itself, it never speaks for it. Normal released grafts are unchanged.
- Tests: `tests/test_notes_0212.py`.

## 0.2.11
- Hitting the wall (seen on a 262144-token window: the plugin thought usage was still under the fallback line while the window had already hit Claude Code's own context limit, could not speak or release, and the plugin waited forever):
  - Usage is now counted the way Claude Code counts it: input plus the last turn's output (`vb_session.last_usage` adds `output_tokens`). Long-thinking windows write 10-20k per turn, which used to be missed. Cut-point accounting is unchanged (it measures input context).
  - New `force_tokens` (default: same as `fallback_tokens`; 0 = wall only): once the volume is written, if usage reaches this line or the window shows `Context limit reached`, the plugin stops waiting for release and the audit worker and grafts when the window is idle. The audit worker keeps running; after the graft the plugin keeps waiting for it and delivers its hand-back (or failure) note to the window. `/volume-breath:doctor` checks the force line.
  - README: suggested numbers for 200K windows (the wall is roughly 92% of the window; trigger about 80%, fallback/force about 88%; estimates) and a note to leave room for the minutes spent writing and auditing.
  - Tests: `tests/test_force_0211.py`.
- Recognising the other party's words from two more routes (both switches default to empty = old behaviour, nothing changes if you have no group chat or phone tools; before, these words were judged "not found" and the volume check failed):
  - Group-chat posts delivered into the window whose poster is the other party (`her_names`, e.g. `["someone"]`): the `💬 【group】name 说:` header, `mid:` line and trailing reply command are stripped and the body counts, timestamp from the record; other posters do not count; a record bundling several posts is split per post.
  - What the other party said on a call (`her_call_tools`, written "server/tool", e.g. `"ringback-voice/converse"`): the quoted part of `User replied: "…"` / `She said: "…"` in those tools' results (also inside `<task-notification>` whose summary names the same tool), talk-over `The user talked over you with: "…"`, and whole `listen`-style results; bracket markers like `[SILENCE]`, errors, INTERRUPTED and "still running" notices do not count; a `{"result": "…"}` wrapper is unwrapped first. What the window itself said on the call does not count.
  - `Session` keeps tool_use id → tool name; `her_said` / `build_material` / `origin_index` / `her_corpus_from` know both routes; new `core.set_her_sources(names, tools)`, called by `engine.apply_core_config`. Tests: `tests/test_her_sources.py`.

## 0.2.10
- Public-review fixes (three boundary issues):
  - Note delivery only presses Enter when the whole input box is provably visible and is exactly what was typed. A note long enough to wrap past what the box can show is written in full to `notes/` under the state directory and only a short pointer line is typed. If what shows in the box does not match (someone else's text got in, or nothing landed), Enter is not pressed and the box is not cleared; the note is logged as "unclear" and not counted as delivered. `clear_draft` follows the same rule.
  - Breath-cycle marks are bound to what was actually reviewed: when the audit worker comes back, the last human message and each ledger's size/mtime are recorded; on a retry, if a new human message arrived or a ledger changed, the old marks are dropped and the audit runs again. Program notes do not count as new messages.
  - The gap file is locked together with the two ledgers; the first line of the audit prompt and the "touch nothing else" item now list the same writable set, with or without a gap file.
  - Test samples replaced with made-up sentences unrelated to anyone's real messages; README notes that `graft_cap` is an estimated target (raised to the lower band, and a pinned head or the legacy fallback can exceed it).
  - Re-review follow-ups (same version): the whole-box proof is now row-based: the prompt row (directly under the input box's top border) must start with the note, the visible rows must number at most 3, contain no blank row, and join to exactly the note; notes containing a newline also go through the file + pointer path. A "foreign prefix + blank rows + short note" screen is reported as unclear. The reviewed range is now the bound the audit worker was sealed with at spawn (last human message) plus the ledger state recorded under the lock when it finished, not the session tail at the time the mark is written; a worker without a sealed bound certifies nothing.
  - Tests: `tests/test_seams_0210.py`.
- Fix: the cut point is now chosen against the total context *after* the graft (kept raw messages + recall block + the re-pasted session-start pack), not just the kept raw messages. Before, the recall block and start pack (together often 100k+) were not counted, so a graft could land at 500k+. New per-session `graft_cap` (target ceiling after graft); without it the ceiling is recall + start pack + 1.25 x `keep_raw`. Cut tiers: day boundary > topic change > the start of the other party's nearest complete message; a message is never split; the old fallback is used only when no tier fits (logged with a warning).
- The start note and logs now say "keeping about X (raw messages only, recall block and start pack not included); estimated about Y after the graft".
- Breath cycle marks (`lib/vb_cycle.py`): if a breath is retried within the same cycle (e.g. the volume write failed), the start note says "this is round N of this cycle", and if the to-do review and the audit worker already finished in an earlier round, they are not repeated. Marks clear after a successful graft and expire on their own.
- Audit worker prompt (`words/audit_prompt.md`): every "not sure" item gets one line with a leaning and the reason; items in the gap file get a suggested disposition line; the first line of the hand-back must be the summary line with real numbers (the old placeholder `N` was being copied verbatim).
- If the volume write fails right away, the start note is still delivered first, followed by a "this round did not finish, will retry" note.
- `graft_cap` at or above 0.8 x the trigger is reported by `/volume-breath:doctor` and in the cut log; new `post_graft_quiet_s` (default 600 s): right after a successful graft the hooks do not trigger the same session again.
- The first "looking for the other party" note describes the state at the moment it is delivered, not when it was queued.
- The audit worker may write a suggested disposition into the gap file (`gap_pending.md` in the volume directory); its permissions widen only to that one file, and only if it exists; the file is backed up first.
- Known, not changed in this version: the post-graft total is estimated once at the start, so raw messages added between start and release are all kept; if no tier finds a valid head, the fallback can exceed the cap (logged).
- Tests now restore environment variables and stubs (`mock.patch.dict(os.environ)` / `mock.patch.object`), so the whole suite passes when run together (`python3 -m unittest discover -s tests`).
- Tests: `tests/test_graft_cap.py`, `tests/test_cycle.py`, `tests/test_fork1205.py`, audit additions in `tests/test_audit.py`.

## 0.2.9
- Fix: a quote that spans two lines (the other party's own text contained a newline) is now joined before the ④/⑤ verbatim check (newline treated as whitespace via the existing `norm`); altered words are still rejected. Before, the check failed every retry and the breath stopped.
- Fix: on older Claude Code (e.g. 2.1.281) the default `audit_model_id` is not recognized and the audit worker returned nothing. If the worker fails with an unrecognized-model error, it is restarted once with the bundled `sonnet` alias.
- Tests: `tests/test_multiline_quote.py`, `ModelFallback` in `tests/test_audit.py`.

## 0.2.8
- Fix: with a narrow window (80x24) a long note wraps in the input box and only part is visible; the old exact-match check treated it as "not typed" and `C-u` (one line at a time) left residue that blocked every later note. Now a visible part of the note counts as typed, and the retract clears until the box is empty.
- Tests: `tests/test_say_wrap.py`.

## 0.2.7
- 写回忆被接口拦下（常见于 Fable 系模型写干活多的会话）时，下一回自动换 `writer_fallback_model`（缺省 `claude-opus-5-5`，原模型带 `[1m]` 就也带上）接着写，不再隔两分钟拿同一个模型再撞；这一程往后都用它，日志和 result.json 的 `writer_fallback` 记下从哪换到哪。设成 `null` 就照旧。
- When writing the volume is refused by the API, the next try switches to `writer_fallback_model` (default `claude-opus-5-5`, keeps `[1m]`) instead of retrying the same model; logged in run.log and `result.json` as `writer_fallback`. Set it to `null` to keep the old behaviour.
- Tests: `tests/test_writer_fallback.py`.

## 0.2.6
- 拿掉会话文件大小提醒（原说法"约 1.6GB 读档卡死"不准：上游 #97229 说的是 VS Code 扩展在会话文件超过 2GiB 时的问题）。

The tmux flow now graft-releases only: the plugin never grafts just because the volume is written.
- Numbers: `trigger_tokens` 850000, new `fallback_tokens` 900000, `keep_raw` 300000, `graft_settle_s` 25, `grace_s` 3.5, new `wait_reply_s` 240, new `reach_text_s` / `reach_call_s` 900 / 900.
- Start note (generic wording): background is writing the new volume with the window's own model; save what needs saving, fill to-do gaps, move finished items; run `breath todo-done` (only then the audit worker starts); list the to-dos one by one to the other party; wait for an explicit "接吧"/"可以接了", then run `breath ready`; keep talking if they are still talking; the 15/30 minute clock starts at the todo-done report; a fallback note comes at the fallback line.
- New: `breath ready` (release signal, only a signal given after this breath started counts). The graft needs: volume written + audit worker back + release signal + window idle. No time cap (`graft_wait_s` removed).
- New: find-the-other-party notes. After todo-done, 15 minutes with no real human input in the session file → note 1; 15 more → note 2 ("能打电话就打电话"); stops as soon as they speak (program-delivered notes, hook and system reminders do not count). The program only delivers notes; it never sends a message or places a call.
- New: fallback note when usage reaches `fallback_tokens` and the breath is not released yet.
- New: after the graft a "【呼吸·完成】" note is delivered into the window so it speaks on its own (waits up to `wait_reply_s`); the quiz result is still shown separately.
- Audit worker: no more "start at once" path; it starts on `todo-done` (or the quiet-time safety net) and runs while the volume is being written.
- Removed: `confirm_before_graft`, `graft_wait_s`, `first_breath` (the "ask" mode), `/volume-breath:go`, the notes `start` / `ready` / `no_volume`. An old config that still has these keys is reported by doctor as "unknown keys (ignored)".
- Notes to the window are delivered strictly in the order they were queued: a note the busy window refused is retried before any later note goes in.
- Tests: `tests/test_flow026.py` (numbers, start note, ready signal, human-speech filter, reach ladder, fallback, release-only wait); older tests adjusted. Real tmux windows on Claude Code 2.1.281 and 2.1.332 with low thresholds (trigger 70000, fallback 80000, find-the-other-party steps 60 s each): the other party answers "接吧" after the to-do list; the other party stays silent (find-the-other-party notes, fallback note); in all cases the window releases, the graft happens and the window speaks on its own.

## 0.2.5

Removed the manual (non-tmux) mode; tmux is the only mode.
- Claude Code must run inside tmux. Outside tmux (`TMUX` or `TMUX_PANE` missing, or no `tmux` binary — when unsure, counts as outside) the plugin does not breathe even at the threshold, writes no state and touches no session file; the SessionStart hook and `/volume-breath:doctor` say once ("volume-breath 只在 tmux 里运行的 Claude Code 上工作；现在不在 tmux 里，不会呼吸") — once per session at start-up, every time in doctor.
- Removed: the `mode` config key (an old `mode` in config.json is ignored and doctor mentions it), the `--mode` engine flag, the Stop-hook graft, the UserPromptSubmit input guard before re-reading, the manual confirm of `/volume-breath:go`, the `grafted` phase, the `--resume` prompt.
- `/volume-breath:doctor` and `/volume-breath:status` now carry `disable-model-invocation: true` like `go` / `undo`; the fallback text of all four is "这个命令要你自己在输入框里敲，模型替你调看不到结果…".
- README: only the tmux usage (how to start it at the top), manual-mode and `--resume` sections removed; English section synced.

## 0.2.4

Found on Claude Code 2.1.332 (real tmux window)
- tmux mode: the "window idle / someone is typing" check no longer treats Prompt-suggestion ghost text as typing. 2.1.332 draws a suggestion as the cursor cell (reverse video) over its first character followed by dim text, e.g. `ESC[7m好ESC[0;2m...`; the old check dropped only the dim part, so the one reversed character looked like a typed draft and the graft waited for minutes. Now a reverse-video cell sitting directly on dim text is dropped too; text in a normal colour still counts as typing, and the 2.1.281 rendering (whole suggestion dim) is judged as before. Tests: `tests/test_pane.py` with real styled input-box screens captured from 2.1.281 and 2.1.332 (ghost suggestion / typed text / empty box).
- `/volume-breath:go` and `/volume-breath:undo` carry `disable-model-invocation: true`, so the model cannot call them itself (on 2.1.332 the model once invoked `go` by itself after a successful graft and reported the graft as failed).

Docs
- README: tested versions now include 2.1.332; tmux section notes for 2.1.332 (turn Prompt suggestions off in `/config`, interactive base context about 50k tokens so `trigger_tokens` must be well above it, `sonnet` is 5.5 directly, the four-option permission box when reading outside the working directories and which to pick); `go`/`undo` are for hands only; English paragraph updated.

## 0.2.3

Security
- The audit worker no longer runs with the session project as its working directory. It runs in its own work directory, so the project's `.claude/settings.json` / `settings.local.json` (a broad allow rule such as `Edit(**)` there used to widen the worker's write permission, because the worker loads the `project` setting source) and `.mcp.json` no longer reach it. It is also started with `--strict-mcp-config` and an empty `--mcp-config`, so no MCP server (project, user or account connectors) is started for it. The allow rules the plugin passes (read the session file and the work dir, read/edit the two books) are unchanged. Tests: `tests/test_audit.py` (argv carries the strict MCP flags; the worker's cwd is its work directory).

Docs
- README: new "推荐配置（全自动呼吸）" section (idle compaction off, tmux mode, what `block_auto_compact` does, its default `false`, benefit and risk); new "三样东西别混" section (session transcript / volumes / the model's context right now); a one-line guide on when to use tmux mode and when manual mode; the audit worker section and the English paragraph state the new cwd / MCP behaviour. No default changed.

## 0.2.2

- Docs: README, docs/design.md and the engine header no longer say the plugin types `/context` after grafting; whether a graft worked is checked by the hook on the next real request.
- Auto-created books are created exclusively (`open(..., "x")`), so two sessions creating them at the same moment cannot truncate each other.
- The audit worker's work directory is created atomically (`os.mkdir` with a retry on the next number), so two workers started in the same second never share one.

## 0.2.1

Several sessions in one directory (default behaviour unchanged)
- New optional `book_key` (config) / `VOLUME_BREATH_BOOK_KEY` (environment, wins over config): the auto-created to-do/done books go to `<data dir>/books/<book_key>/` instead of the per-project-directory folder. Unset = exactly as before. Set a different value per session to give each its own pair. The audit worker's permission rules, the hand-off notes and `doctor` all follow the chosen path. The key is reduced to letters/digits/`_`/`-` so it cannot point outside the books folder; books you configured yourself (`todo_book`) are still used as they are.
- Write lock: before the audit worker is started, the plugin takes an exclusive `flock` on each file the worker may write (the to-do book and the done book, each resolved with `realpath`, de-duplicated and locked in sorted order), using a lock file next to each real file (`.<name>.breath.lock`), so symlink aliases, two configs sharing one done book, and sessions with different data dirs pointing at the same books all lock the same thing. If another session's worker holds any of them, no worker is started, a one-line note is shown once, and the next tick (the existing fallback-net / start cadence, no new loop) tries again; a partial grab is released. The lock descriptors are handed to the worker process (`pass_fds`), so the lock lives as long as the worker does even if the engine exits first, and is dropped when the worker exits; the engine closes its own copy when the worker hands back, fails or times out. Waiting is capped at `audit_timeout`, after which that breath simply skips the audit. If a lock cannot be taken for any reason other than being held (lock directory or file cannot be opened, etc.) no worker is started and the usual "audit did not run" note is handed over instead.
- README: new section "同一个目录开好几个会话" and an English sentence; new note `books_busy`; tests in `tests/test_books_key.py`.

## 0.2.0

Packaging / safety (this release candidate)
- The audit worker no longer runs with `bypassPermissions` or a Bash tool. It gets Read/Grep/Glob/Edit/Write only, `--permission-mode dontAsk`, and path-scoped allow rules: read the session transcript and its work dir, read/edit the two to-do books. Everything else is denied without a prompt, so nothing waits for a human click. The prompt now asks it to put "unsure" items in its hand-back note instead of a separate file.
- Added `LICENSE` (MIT). README cost section rewritten: lists every place quota can be spent (volume write, audit worker, recall quiz, rewrites/retries) and how to switch each off; no spending guarantee.
- The release tar is produced with `git archive` from a fixed commit (no `.git`, neutral owner).

Added
- **Pre-breath audit worker.** After the new volume is written and before it is grafted back, the plugin starts a background `claude -p` worker (default: Sonnet; model, effort and the whole command are configurable, or turn it off with `"audit": false` / `BREATH_AUDIT=off`). It checks this session's recent conversation against your to-do book: adds promises that are missing, moves finished items to the done book. It may only touch those two files (the prompt says so up front); the books are backed up first; the graft waits until the worker is done (or timed out) and a short note with the result is shown.
- **Auto-created to-do / done books.** If no `todo_book` is configured, two books are created under `<data dir>/books/<project>_<hash>/` on the first breath, and a note tells the session where they are and how to point at your own. Configured books are used as they are (no reformatting, nothing else is created).
- **Watching for quiet, not just a timer.** If the session never reports "to-do is tidy" (`breath todo-done --session <id>`), the plugin reminds once after the to-do book, the session and the human have all been quiet for `todo_net_min` minutes (default 5; `0` turns it off), and starts the worker itself after another quiet stretch. Any edit to the book, or anyone speaking, restarts the clock.
- `breath todo-done` command; `audit*` and `todo_net_min` config keys; two new notes (`start_audit`, `todo_auto`).
- Kernel changes shared with the other front-ends: the session opening pack is no longer carried in the preserved segment; graft success is judged from real usage on the next request (no `/context` typed into the window); full-width / half-width punctuation count as the same in quote checks; four-tier fallback when no ideal cut point exists; one directory line per event.

Fixed
- Breath crashed with a `TypeError` when no to-do book was configured (archive pre-check read a `None` path). `read_book` now returns an empty string for an empty path.

## 0.1.1

- Sync of fixes from the prototype: CJK spaces in quote checks, graft settle + "file still growing" check, hard stop on early days, fix rounds 2, wording of the confirm note; directory as one line per event.

## 0.1.0

- First version: sentinel hooks, volume writer with program checks, archive, graft (tmux and manual modes), recall quiz, doctor, undo.
