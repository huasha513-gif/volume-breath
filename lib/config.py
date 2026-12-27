#!/usr/bin/env python3
"""volume-breath 配置: 一个 JSON 文件, 缺的键用缺省. 全部阈值都能改(测试用低阈值, 如 trigger_tokens=60000)."""
import json
import os
import shutil
import sys

PLUGIN_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

DEFAULTS = {
    "trigger_tokens": 880000,        # 会话上下文(最近一轮实际送入的 token + 那一轮写出来的 token, 0.2.11 起跟 CC 一样算)到这个数就开始呼吸
    "fallback_tokens": 900000,       # 兜底线: 用量到这儿、对方还没放行, 再递一张兜底纸条(窗自己把待办捋全、没问题就放行); 设成 0 = 不发
    "force_tokens": None,            # 0.2.11: 强制线: 回忆写好后用量到这儿(或窗里出现 "Context limit reached"), 不再等放行和核账兵, 直接接回(核账兵照跑, 交回照递); None = 跟 fallback_tokens 一样; 0 = 不设(只看撞墙)
    "graft_cap": None,               # 0.2.10: 接回后上下文的目标上限(留下的原话 + 回忆块 + 新贴的开场包); None = 回忆块+开场包+1.25×keep_raw 自动推
    "post_graft_quiet_s": 600,       # 0.2.10: 刚接回成功的这么多秒里, 钩子不再触发同一窗的呼吸(0 = 不设); 接回后用量仍在触发线附近时防连环呼吸
    "keep_raw": 300000,              # 切点之后原话保留多少 token(换算后的估值)
    "model": None,                   # 写卷用的模型; None=用会话文件里最近一次的模型
    "write_effort": "high",
    "index_effort": "medium",
    "claude_bin": None,              # claude 可执行文件; 写了就用它; None=开局在本机找版本最高的(见 claude_search)
    "claude_search": ["~/.claude/local/claude", "~/.local/bin/claude", "~/.local/share/claude/versions/*",
                      "~/.local/opt/cc/*/node_modules/.bin/claude", "~/.npm-global/bin/claude", "~/.nvm/versions/node/*/bin/claude"],   # 0.2.41: claude_bin 没指定时, 除 PATH 外还到这些地方找, 取版本最高的; 可以换成自己的
    "fallback_reach_wait_s": 300,    # 0.2.41: 一上来就过了兜底线、还一次没找过人: 先递纸条叫窗去找, 等这么多秒再走兜底; 0 = 不等(老样子)
    "fallback_hard_tokens": None,    # 0.2.41: 用量到这儿就不等了直接兜底; None = 兜底线到窗口顶之间的三成处(force_tokens 配得比兜底线高时取两者里低的)
    "todo_card_cmd": None,           # 0.2.48: 窗一报"整理好了"就发(不等核账兵; 没报就在接回前), 程序自己把待办表发给对方: 命令列表, "{file}" = 表的文件, "{label}" = 会话称呼; None = 不发(靠窗自己贴)
    "manual_min_tokens": None,       # 0.2.51: 手动开呼吸(/volume-breath:breathe 或 breath breathe)至少要到这个用量; None = 触发线的八成(88 万触发 = 70 万出头); 离得远就拒
    "growth_reserve_max": 40000,     # 0.2.50: 切点时按这个窗上一回"切点到接回之间又长了多少"先扣掉目标上限, 最多扣这么多; 0 = 不留
    "defer_extras": True,            # 0.2.56: True = 情感地标(重挑、这回归档卷挑的那几行)、周记、月/季/年记挪到接回以后在后台补(写进卷册, 下回呼吸起用上), 接回只等新卷写好+核对+归档; False = 老样子(全写完才接回)
    "trigger_auto_reserve": True,    # 0.2.56: True = 开始线按窗口大小和这个窗上一回实测"写回忆期间又长了多少"×1.5 自动往前挪(只往前不往后; 墙(约窗口×0.92)到开始线至少留这么多, 最多留窗口的三成); 小窗写回忆期间就不会顶到模型自己的墙. False = 只认 trigger_tokens
    "graft_wait_max_s": 180,         # 0.2.47: 放行后等窗说完最多等这么久; 到了就递一句"停一下"、这一轮一收立刻接回; 0 = 不设(一直等静下来)
    "graft_hard_tokens": None,       # 0.2.47: 用量到这儿也立刻走上面那条; None = 窗口的 90%(1M 窗实测 CC 自动压缩记录最低 93.4 万)
    "reach_start_cmd": None,         # 0.2.45: 开始呼吸那一刻就跑的命令(列表; "{label}" = 会话称呼), 用来先告诉对方一声(比如发短信); None = 不跑(缺省)
    "reach_call_cmd": None,          # 0.2.45: 要兜底/强制/不等对方就往下走之前, 对方从开始到现在一句没回时跑一次(比如打电话), 跑完照常往下走; None = 不跑(缺省)
    "reach_call_after_s": 240,       # 0.2.45: 起呼吸后至少过这么多秒才打那通电话(让对方有工夫先回开始那条); 用量到硬顶就不等
    "reach_cmd_gap_s": 3600,         # 0.2.45: 同一会话这么多秒里每条只跑一次(没成自动重试时不连着吵)
    "hold_cmd": None,                # 0.2.53: 接回那几秒扣住递话口子的命令(列表), 约定 acquire/release/drain; 环境变量 VOLUME_BREATH_HOLD_CMD 也行; None = 没有这一步
    "fail_cmd": None,                # 0.2.41: 呼吸没成时跑的命令(列表; "{text}" 一句话, "{why}" 缘由, "{label}" 会话称呼), 用来通知人; None = 不跑(缺省)
    "fail_cmd_gap_s": 3600,          # 0.2.41: 同一个会话这么多秒里只跑一次 fail_cmd(没成会自动重试, 免得连着吵)
    "words": None,                   # 摘要词文件; None=插件自带 words/summary_words.md
    "persona_files": ["<config>/CLAUDE.md", "<cwd>/CLAUDE.md"],   # 写卷时带上的人设/规矩文件(只读); 一个都没有也能写
    "persona_max_chars": 40000,      # 0.2.13: 原来 6000 会把人设截掉(写出来不像本人); 放大到一般不截, 真超了才截
    "persona_sections": [],          # 0.2.13: 只取人设文件里这几个 "## 标题" 小节(整节原文); 空 = 整个文件。例: ["我是谁", "我们的关系"]
    "persona_anchor": None,          # 0.2.13: 配了 persona_sections 时, 从文件里这一行字往下找那几节(文件里有好几处同名标题时用); None = 从头找
    "human_label": "对方",           # 0.2.13: 怎么称呼对方(卷里、纸条里、兵的提示词里都用它): 填名字、"他"、"她"或对方指定的称呼, 填什么写什么; 没填 = "对方"
    "core_consts": {},               # 0.2.13 进阶: 内核顶层常数整条换成这里的表达式源码(栏目名等; 已有旧卷按另一套栏目名写的才用), 见 lib/vb_load.py
    "max_chars": 20000,              # 新卷字数上限
    "archive_threshold": 50000,      # 现役卷合计超过这么多 token, 最老的卷整卷归档
    "archive_full_keep": 2,
    "old_items_chars": 40000,
    "landmark_chars": 2500,
    "landmark_budget": None,         # 0.2.30: 情感地标总字数预算; None(缺省) = 用 landmark_chars(现值 2500); 设了数 > 0 就用它
    "landmark_mode": "fill",         # 0.2.30: "fill"(缺省, 老样子: 满了就不再加新地标) / "recent"(预算内优先留最新的; 老的挤出去时原样存进 <卷册>/archive/landmarks_overflow.md, 一行不丢)
    "no_landmarks": False,
    "reseed_landmarks": False,
    "day_gap_h": 4.0,
    "night_span_max_h": 24.0,        # 同一夜从头到尾最长几个钟头, 超了切开
    "topic_gap_min": 20.0,
    "cut_band": [0.5, 1.5],
    "day_band": [0.4, 1.5],
    "write_retries": 2,
    "retry_wait": 120,
    "writer_fallback_model": "claude-opus-5-5",   # 写回忆被 API 拦下时, 下一回换这个模型接着写(原模型带 [1m] 就也带上); None = 不换, 照旧同一个模型重试
    "idx_fallback_model": "claude-sonnet-5-5",   # 0.2.43: 归档卷编目录那一步几回都被拦时换这个模型试一回(只这一步换); None = 不换(退回程序生成的目录)
    "fix_rounds": 2,                # 核对不过照原话改几回(第一卷最长, 1 回常不够)
    "banned_words": [],              # 禁词表: 新卷里出现就判红
    "todo_book": None,               # 可选: 你的待办文件(md); 没有就静默跳过 P11 待办核对
    "todo_done": None,               # 可选: 已办完的条目文件
    "book_key": None,                # 可选: 自动建的两本放 <数据目录>/books/<book_key>/(None=照旧按项目目录算); 环境变量 VOLUME_BREATH_BOOK_KEY 优先; 同一目录开多个会话想各记各的账就给每个会话设不同的值
    "gap_to_table": True,            # 0.2.39: 接回时程序核出的漏记, 确定没办完的直接补进滚动单表格; 拿不准的照旧记进漏记那一处; False = 全记进漏记那一处
    "todo_view_style": "table",      # 0.2.39: 待办表样子: "table"(缺省, 表格) / "narrow"(窄样式, 给终端看: 事件截短, 备注钩子换行缩进)
    "todo_stamp": True,              # 0.2.34: 窗报"整理好了"时, 在待办本最上面(标题之后、第一条之前)盖一行"理账日期"(年月日 星期 时:分); 同一回呼吸只盖一次; False = 不盖
    "todo_automigrate": True,        # 0.2.38: 呼吸开工时, 待办本还没有"滚动单"节就自动升成滚动本(原本整份备份, 原文整段进附录, 出对照表; 对不上账就不换); False = 不动本子
    "lang": "zh",                    # 0.2.34: 理账日期那行的写法: "zh" = 中文星期, "en" = 英文
    "audit": True,                   # 呼吸前派兵查漏、没有待办本时自动建两本; False = 只写回忆, 什么兵都不起、什么本子都不建
    "audit_model": "sonnet",         # 核账兵的模型(默认订阅 Sonnet 5.5); 可换别的模型, 换了没测过
    "audit_model_id": "claude-sonnet-5-5",   # audit_model 是 "sonnet" 时, 把 sonnet 别名指到这个模型号(设成 None = 用你本机 sonnet 别名原本指的)
    "audit_effort": "high",
    "audit_cmd": None,               # 自己指一条命令来当兵(列表, 提示词从标准输入进、交回单从标准输出出); 缺省按上面几项自己拼
    "audit_timeout": 3600,           # 兵最多跑多久(秒); 超了停掉、交一张"没跑成"的纸条、接着呼吸
    "audit_root": None,              # 兵的工地(备份、提示词、交回单); None = <数据目录>/audit
    "audit_prompt": None,            # 兵的提示词模板; None = 插件自带 words/audit_prompt.md
    "todo_net_min": 5,               # 兜底网"看动静": 回忆写好后, 待办本、窗、人都安静这么多分钟还没报整理好 → 提醒; 提醒后再安静这么久 → 程序替窗起兵; 0 = 关掉兜底网(只等窗自己报), 没配 = 5
    "quiz": True,
    "quiz_model": "sonnet",
    "quiz_n": 8,
    "quiz_min": 6,
    "grace_s": 3.5,                  # 窗空闲后再等几秒确认没有半路上的字
    "graft_settle_s": 25,            # 递完【呼吸·要接了】后先等几秒让窗里那一轮说完, 再看空闲接回(这几秒里会话文件长了都不接)
    "wait_reply_s": 240,             # 接回后最多等窗回话多久(拿第一次真实用量)
    "reach_text_s": 900,             # 找人第一步: 报整理好了后对方这么多秒没在会话里说话, 递一张纸条叫窗联系对方(15 分钟)
    "reach_call_s": 900,             # 找人第二步: 第一步纸条后再这么多秒还没说话, 再递一张(能打电话就打; 30 分钟)
    "graft_check": "expect",         # 接回成没成怎么核(下一次真请求的用量): "expect"=老尺没过再看预计该降多少; "ratio"=只用老尺(降到九成以下)
    "drop_open_pack": True,          # 保留段里的会话开场包(重开时系统贴的设置/技能单/工具名清单)不进保留名单: 接回后系统会重新贴一份, 留着就是两份
    "drop_probe": True,              # 保留段里 /context 的输出也不留
    "cut_tiers": True,               # 选不出理想切点时的四档兜底(多留不超 1.5 倍 → 少留不低于 0.4 倍 → 多留到 2.5 倍 → 停)
    "image_count": "fixed",          # 图怎么估: "fixed"=一张固定 4000 字; "by_size"=按宽高
    "human_lines_stamped": False,    # True: 只有行首带 [年-月-日 时:分] 的才算人的话(别的进程也往这个窗里打字、而人的话都带这个头的环境用)
    "her_names": [],                 # 0.2.11: 群帖送进窗时, 发帖人写的显示名是这些的才算对方的话(去掉抬头/mid/回帖命令); 空 = 不特别认
    "her_call_tools": [],            # 0.2.11: 对方在电话里说的话来自哪些工具的结果(写法 "服务名/工具名", 如 "ringback-video/vc_converse"; 结果里 User replied:/She said: "…" 引号那段算对方的话); 空 = 不认
    "notify_cmd": None,              # 0.2.13: 每回呼吸三步(开始 / 回忆写好 / 接回成功或没成)各跑一次这条命令(列表, 其中 "{text}" 换成一句话: 哪个会话、哪一步、run 目录; 后台线程跑, 不拖呼吸, 出错只记日志); None = 不跑
    "notify_label": None,            # notify_cmd 那句话里怎么称呼这个会话; None = 会话号前 8 位
    "archive_max": 2,                # 0.2.25: 一回呼吸最多归档几卷(以前写死 2); 归档被卡过、现役卷攒了一堆要追平时可以临时调大
    "archive_hold_on_missing": False,  # 0.2.25: 要归档的卷里有没办完的②在待办上找不到时怎么办。False(缺省) = 卷照样归档, 那几件记进漏记、接回纸条点名请窗归位;
                                     # True = 老规矩(0.2.24 及以前): 有一件找不到, 这一回整回不归档
    "health_check": True,            # 0.2.25 体检: 每回接回程序自己比一比, 不对劲就在【呼吸·完成】前面写一段【呼吸·体检】点名; False = 不查
    "health_archive_fail_runs": 2,   # 体检: 归档连续这么多回没归成就报; 0 = 这一样不查
    "health_active_max": None,       # 体检: 现役卷(不算老式卷)多过这么多卷就报; None = archive_full_keep + 3; 0 = 这一样不查
    "health_usage_over": 0.10,       # 体检: 接回后头一次真请求的用量比估的多出这个比例就报(超过 graft_cap 也报); 0 = 只看 graft_cap
    "health_think_share": 0.10,      # 体检: 只在 count_thinking=true 时有用——留下的原话里思考块占到这个比例就报(估量算了它们, 重新读档后不再送); 0 = 这一样不查
    "think_deduct": "tokens",         # 0.2.31(分支): 估保留量扣思考块的口径. "tokens"(0.2.32 起缺省) = 按思考块自己折的 token 扣; "share"(老样子) = 按字数占比扣(思考块多是英文, 占比法多扣约一半). count_thinking 关着时才有用
    "token_estimator": "cjk",       # 0.2.31(分支): 回忆块/新卷折 token 的算法. "flat"(老样子) = 字数×0.8; "cjk"(0.2.32 起缺省) = 按汉字/英数/标点分别折(2026-12-21 实测: 回忆块字数×0.8 少估 15% 上下, 这个误差 <1%)
    "verify_usage": "first",        # 0.2.31(分支): 接回后拿哪一次真请求的用量去核/校固定量/体检. "latest"(老样子) = 当时会话文件里最后一次; "first"(0.2.32 起缺省) = 分界线之后头一次(窗接回后头一轮自己干的活不算进去)
    "count_thinking": False,         # 0.2.27: 估"留下的原话接回后占多少"时算不算思考块; 重新读档后 Claude Code 不再送旧的思考块, 缺省不算(留下的真原话会比以前多一成上下, 总量更贴近 keep_raw / graft_cap); True = 老口径
    "archive_toc_keep": 0,           # 0.2.30: 回忆块里只有最近这么多个归档卷摆"一行一事的目录", 更老的卷目录行换成一行"卷 X–Y 的目录在 <archive 路径>, 要翻去读原卷"(②没办完的照留); 0(缺省) = 每个归档卷都摆, 跟以前字节一样; 改回 0 即退回
    "archive_toc_old_lines": 0,      # 0.2.30 甲案: 需要 archive_toc_keep>0 才有效. >0 时, 最近 archive_toc_keep 个归档卷目录照旧全摆, 更老的卷每卷最多留这么多行目录(带★的先留, 不够再按段号均匀取; 末尾一行写"这一卷目录共 n 行, 其余在 archive/vol_NNNN.idx.md"); 目录行数 <= 这个数的卷原样; 0(缺省) = 更老的卷整卷拿掉目录(archive_toc_keep 原行为)
    "archive_path_short": False,     # 0.2.30 丙案: True = 回忆块里归档卷卷头"整卷原文: <绝对路径>"只有第一个写全, 第二个起写"同上目录/archive/vol_NNNN.md"; False(缺省) = 每卷写全
    "stub_tool_results": False,      # 0.2.29 接回瘦身: True = 接回时保留段里估超过 stub_threshold_tokens 的工具结果换成存根(头 stub_head_tokens + 尾 stub_tail_tokens token + 一行"原件在备份第 N 条"), 切点估量也按换后的量算; 对方的话、我的话、对方发的图、通话工具的结果一字不动; False(缺省) = 跟以前一样
    "stub_threshold_tokens": 1500,   # 一个工具结果正文估出来超过这么多 token 才换(下限 500)
    "stub_head_tokens": 300,
    "stub_tail_tokens": 300,
    "stub_cut_mode": "shrink",       # 0.2.29: 开了 stub_tool_results 时切点怎么算. "shrink"(缺省) = 切点照没存根的估量选(跟关着时同一个切点), 选定后再换存根, 接回后总量真降; "more_raw" = 切点按换后的估量选, 同样的预算往前多留原话(总量几乎不降)
    "stub_tool_images": True,        # stub_tool_results 开着时, 工具结果里的图也换成一行说明(对方自己发的图不动)
    "note_via_hook": True,          # 0.2.31: 纸条递不进输入框(窗在忙/框里有草稿)时放进待递队列, 下一次钩子醒来(每个工具之后/对方下一句话/一轮结束)把它当 additionalContext 带进模型那一轮; False = 老样子(只往输入框打字, 试满放过); 0.2.32 起缺省 True
    "note_hook_stop": "context",     # 0.2.31: 一轮结束(Stop 钩子)时怎么带: "context" = hookSpecificOutput.additionalContext(新版 CC, 不当错误显示); "block" = decision:block + reason(老版 CC 也认, 屏上会显示成钩子拦截); "off" = 一轮结束时不带(只在每个工具之后/对方下一句话时带)
    "note_hook_ttl_s": 1800,         # 0.2.31: 待递队列里的纸条最多等多少秒, 过了就作废(移进 expired/, 不删)
    "detour_report": True,           # 0.2.32: 岔路账: 程序每走一回不是正路的路记一行到 <卷册>/detours.jsonl, 接回时有就在【呼吸·完成】前面递一段【呼吸·岔路】; 一次都没有不递; False = 不递(照样记账)
    "always_note_path": "~/.claude/volume-breath/always/note.md",        # 0.2.32: 小本子(md 文件): 文件在就把它原文一字不碰摆在回忆块最前面(超 1500 字不摆、记岔路账); 文件不存在 = 静默不摆(不报错、不记账); None 或 "" = 关; 缺省指 ~/.claude/volume-breath/always/note.md
    "keep_in_mind_path": None,       # 挂在心里的事: jsonl 小账的路径; 配了就在回忆块靠前(小本子后面)摆一节〔挂在心里的〕, 最多 8 条一条一行(身子安全的永远摆), 只读不写; 缺省空 = 不加
    "open_items_pointer": True,     # 0.2.32: True = 回忆块里归档卷②没办完的事, 在待办正本里对得硬的换成"→ 正本「原行开头…」"指针(程序生成; 原卷、待办本不动); False = 不换 〔0.2.32 起缺省 True〕
    "todo_cleared_at": None,         # 0.2.34: 她清过待办的日子("2026-12-21"); 设了就把回忆块里"早于这个日子的归档卷、②里在待办正本对不上硬指针"的件, 每卷收成一行"另有 N 件老卷旧事，待办已清，不再摆"(原卷不动); None = 不收
    "weekly_rollup": True,          # 0.2.32: True = 老归档卷(整卷原文已不在眼前、满 3 天)按周收成周记, 回忆块里只剩一行指到周记; False = 不收 〔0.2.32 起缺省 True〕
    "weekly_words": None,            # 0.2.32: 写周记的说明书; None = 插件自带 words/weekly_words.md
    "monthly_rollup": True,         # 0.2.34: True = 一个自然月过去满 14 天、那个月有卷的周周记都在 → 收成月记(月记里没有原卷以外的话, 引号逐字核); 回忆块里那几段周记只剩一行"在月记 X 里"; False = 不收 〔缺省 True, 没周记时自然不触发〕
    "quarterly_rollup": True,       # 0.2.34: True = 一季里各月月记都在、季末过去满 30 天 → 收成季记; False = 不收
    "yearly_rollup": True,          # 0.2.34: True = 一年里各季季记都在、年末过去满 30 天 → 收成年记; False = 不收
    "monthly_words": None,           # 0.2.34: 写月记的说明书; None = 插件自带 words/monthly_words.md (季/年同: quarterly_words / yearly_words)
    "quarterly_words": None,
    "yearly_words": None,
    "month_overrides": {"2026-11": 2},   # 0.2.34: 某个月/季/年写出来的字数上限乘几倍(缺省月记 2000/季记 2600/年记 3200 字); 缺省把十一月放宽一倍
    "rollup_settle_days": None,      # 0.2.34: {"monthly": 14, "quarterly": 30, "yearly": 30} 的覆盖; None = 缺省
    "size_by_window": True,         # 0.2.32: True = block_cap_tokens / keep_raw / graft_cap / cut_band 缺省按窗口大小比例出(配置里自己写了的不动), 见 window_tokens 〔0.2.32 起缺省 True〕
    "window_tokens": None,           # 0.2.32: 这个窗的上下文大小; None = trigger_tokens / 0.88
    "preflight_first": True,        # 0.2.58: 首回呼吸(卷册一卷没有)开工前现场体检, 会话读不出/写卷程序找不到就不开; 体检命令 breath preflight
    "preflight_targets": [],        # 0.2.58: breath preflight --all 额外体检的会话(钩子见不到的, 比如别的程序自己管呼吸的窗): [{name, path, sid?, volumes_dir?, window_tokens?, trigger_tokens?, plan?}]
    "block_cap_tokens": None,        # 0.2.32: 回忆块顶(token, 按 token_estimator 估); None = size_by_window 开着时取窗口×8%, 否则不设顶. 超了只收(指针→周记)、还超只记岔路账, 不自动砍
    "open_pack_floor": 90000,        # 0.2.42: 这个窗(门牌)还没按真用量校过时, 接回后"开场包+系统提示"至少按这么多 token 算(窗口小的按窗口 9% 封顶); 0 = 不保底(老样子)
    "block_cap_demote": True,        # 0.2.42: 回忆块超过 block_cap_tokens 时, 从最老的带①④⑤的归档卷起一档档降成"只留没办完的②和目录"; False = 只记岔路账请本人看(老样子)
    "block_auto_compact": False,     # True: 有呼吸在管的会话里, 拦下 CC 自己的自动压缩(PreCompact 钩子; 写卷失败时可能撞墙, 默认不拦)
}


def data_dir():
    """状态/卷册/配置放哪: <配置目录>/volume-breath(会话内的钩子和会话外的命令行算出同一处; 可用 VOLUME_BREATH_HOME 改).
    不用 CLAUDE_PLUGIN_DATA: 它只在钩子里有, 命令行里没有, 两边会对不上."""
    d = os.environ.get("VOLUME_BREATH_HOME")
    if not d:
        base = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")
        d = os.path.join(base, "volume-breath")
    os.makedirs(d, exist_ok=True)
    return d


def load(cwd=None):
    cfg = dict(DEFAULTS)
    p = os.environ.get("VOLUME_BREATH_CONFIG") or os.path.join(data_dir(), "config.json")
    try:
        with open(p, encoding="utf-8") as f:
            user = json.load(f)
        cfg.update({k: v for k, v in user.items() if k in DEFAULTS})
        cfg["_user_keys"] = sorted(user)
        cfg["_old_mode"] = "mode" in user
        cfg["_unknown"] = sorted(set(user) - set(DEFAULTS) - {"mode"})
    except FileNotFoundError:
        pass
    except ValueError as ex:
        cfg["_error"] = f"配置文件读不懂: {p}: {ex}"
    cfg["_path"] = p
    cfg.setdefault("_user_keys", [])
    try:
        import vb_cap
        for k, v in vb_cap.resolve_sizes(cfg, cfg["_user_keys"]).items():
            cfg[k] = v
    except ImportError:
        pass
    cfg["words"] = cfg["words"] or os.path.join(PLUGIN_ROOT, "words", "summary_words.md")
    cfg["claude_bin"] = cfg["claude_bin"] or os.environ.get("VOLUME_BREATH_CLAUDE") or os.environ.get("CLAUDE_CODE_EXECPATH") or shutil.which("claude") or "claude"
    files = []
    base = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")
    for f in cfg["persona_files"]:
        f = f.replace("<config>", base)
        files.append(f.replace("<cwd>", cwd) if "<cwd>" in f and cwd else f) if ("<cwd>" not in f or cwd) else None
    cfg["persona_files"] = files
    return cfg


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "init":
        p = os.path.join(data_dir(), "config.json")
        if os.path.exists(p):
            print("已有配置:", p)
        else:
            with open(p, "w", encoding="utf-8") as f:
                json.dump({k: v for k, v in DEFAULTS.items() if k in ("trigger_tokens", "fallback_tokens", "keep_raw")},
                          f, ensure_ascii=False, indent=2)
            print("写了缺省配置:", p)
        return 0
    print(json.dumps({k: v for k, v in load().items()}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
