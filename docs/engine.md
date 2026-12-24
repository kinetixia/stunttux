# The engine

`cli/stunttux` works on its own in a terminal and is also what the Claude Code plugin calls.
Python 3.10 or newer, no other libraries.

## How a change travels

1. **Copy.** An overlay is laid over the running system, so nothing is really copied: only what changes takes space.
   The layers are in `/var/lib/stunttux/copies/`, readable by root only.
2. **Boot.** `systemd-nspawn` starts the copy with its own services. Home folders are empty there. The copy has its own
   empty network. Commands you run get web access through a small proxy, services do not, so a bot or mailer that
   starts in the copy can't act twice. Display managers, network managers, Docker and hardware services stay asleep.
3. **Review.** The copy is restarted. Services and ports that worked before must work again, packages must be complete.
4. **Apply.** The same `.deb` files are installed on the real system, then settings and files are written. Text files
   in `/etc` that you edited meanwhile are merged. If the same lines were changed, nothing is touched. If a service that
   worked stops working, everything is put back. A running service whose settings or code
   changed is restarted, because that is how it was checked in the copy.
5. **Undo.** Settings, files and the previous packages are kept in `/var/lib/stunttux/changes/`,
   readable by root only, for the newest 10 changes.

`apply` and `undo` work in a unit of their own, so closing the window does not leave the system half done.
After a power failure in the middle, `stunttux undo` puts everything back.

## Commands for programs

Add `--json` to every command except `run`. The answer is one object with `ok`. Errors look like
`{"ok": false, "error": {"code": "...", "message": "..."}}`.

| Command | Answer |
| --- | --- |
| `doctor` | `problems`, `version` |
| `status` | `open`, `id`, `started_at`, `commands`, `changed`, `reviewed`. Fast, no password |
| `run [--cwd DIR] -- CMD...` | Opens a copy when none is open. Passes input, output and the exit code. 125 is an engine error |
| `put SRC DST` | Copies your file into the copy, read with your own rights |
| `review [--cached] [--no-reboot] [--http URL] [--port N] [--command "..."]` | `fingerprint`, `passed`, `empty`, `checks`, `packages`, `files`, `services`, `users`, `groups`, `members`, `marks`, `left_behind`, `warnings` |
| `apply [--expect FINGERPRINT]` | `change_id` |
| `discard`, `history`, `undo [ID]` | `discarded`, `changes`, `change_id` and `kept` |

Error codes: `needs_root`, `no_copy`, `not_yours`, `copy_died`, `boot_failed`, `missing_tool`, `not_reviewed`,
`changed`, `conflict` (with `conflicts`), `missing_packages`, `nothing`, `rolled_back`, `interrupted`, `busy`, `nothing_to_undo`, `usage`,
`internal`, and what `doctor` finds: `unsupported_system`, `no_systemd`, `no_dbus`, `no_diff3`, `no_overlay`, `bad_disk`,
`disk_full`.

## Limits

- The copy runs on the kernel you use now. Kernel, driver and graphics changes can't be tested in it.
- It protects against mistakes, not against software built to attack you. Root inside the copy is still root.
- Data that programs make in the copy (`/var/lib/...`, databases) stays in the copy.
- Changes to existing accounts, removed accounts and home folders are not carried over.
- If the real system changes a lot while the copy is open, the copy can see a mix of old and new files. Throw it away
  and start again.

## Tests

`tests/engine/test_engine.py` boots whole stand-in systems and runs every scenario on them. See `tests/engine/host.py`
for how to make one. `tests/engine/test_words.py` checks that every sentence has a Polish version.
