# Changelog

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
