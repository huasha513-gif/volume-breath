# Changelog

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
