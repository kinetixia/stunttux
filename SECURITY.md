# Security

## What protects you

- **The real system changes only in `apply` and `undo`.** Everything else happens in a copy. Both ask for admin rights
  again, even when a copy is already open.
- **You approve exactly what you saw.** A review has a fingerprint of all planned changes. If the copy changes after the
  review, `apply` refuses.
- **The review names everything that will move:** programs, files with unusual rights or owners, services, accounts,
  groups and who joins them. A test compares the announced changes with what really happened.
- **Nothing is overwritten blindly.** If you changed the same thing on the real system in the meantime, `apply` stops
  before touching anything.
- **It goes back by itself** when a service that worked stops working after the move.
- **The copy is cut off.** It does not see your home folders, your disk devices or the programs on your computer. Services in it
  have no network at all. Commands started with `run` get web access, but not to your own computer and not to mail ports.
- **Other users of the computer** can't use, see or approve your copy.
- **In Claude Code,** the approval window appears in every permission mode, including the ones that skip questions. Your
  own deny rules are checked against the original command, before it is sent to the copy.

## What it does not protect against

- **It is a safety net for mistakes, not a jail for hostile software.** Commands run as root inside the copy, on the
  same kernel as your system. Don't use it to try out programs you believe to be malicious.
- **Installing a package runs its scripts as root on your real system,** as with any `apt install`. The copy shows you
  what they did there, not what they could do.
- **A program that calls `sudo` by itself,** for example from a Makefile, is not recognised by the Claude Code plugin and
  runs on the real system if `sudo` lets it.
- **Web access from the copy is real.** A command that posts something to a website does so for real. Machines in your
  local network can be reached the same way.
- **Kernel, drivers and graphics** can't be tested in the copy. The review warns about them.

## Where data is kept

| Place | What | Who can read it |
| --- | --- | --- |
| `/var/lib/stunttux/copies/` | Changes made in the open copy and a snapshot of `/etc`. Deleted when the copy is closed. A copy unused for 12 hours closes itself | root |
| `/var/lib/stunttux/changes/` | `/etc` before and after a move and the replaced packages, for undo. Newest 10 changes | root |
| `/var/lib/stunttux/history.json` | Names of moved packages and files | the user who moved them |
| `/run/stunttux/` | The last review and the state of the copy. Gone after a restart | the user who opened the copy |

stunttux sends nothing anywhere. The only thing it downloads by itself is Ubuntu's or Debian's own `systemd-container`
package when `systemd-nspawn` is missing, through `apt`, which checks its signature.

## Reporting a problem

Email kinetixia@proton.me with steps to reproduce. Please don't open a public issue for security problems.
