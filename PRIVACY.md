# Privacy policy

_Applies to version 0.1.0_

stunttux runs on your computer. It has no accounts and no telemetry, and it sends nothing to its author.

## What it stores

| Where | What | How long |
| --- | --- | --- |
| `/var/lib/stunttux/copies/` | changes made in the open copy and a snapshot of `/etc` | until the copy is closed. A copy unused for 12 hours closes itself |
| `/var/lib/stunttux/changes/` | `/etc` before and after each move, and the replaced packages | newest 10 changes |
| `/var/lib/stunttux/history.json` | names of moved packages and files | until you delete it |
| `/run/stunttux/` | the last review and the state of the copy | until the computer restarts |
| the plugin's data folder in Claude Code | whether a copy is in use and the paths of files you brought into it | 14 days |

`/etc` can hold passwords and keys. The first two folders can be read only by the administrator. The rest can be read only by you.

`sudo stunttux uninstall` removes the program and leaves these files, so that a later install can still undo your changes. To delete them, close the copy with `stunttux discard` and then remove `/var/lib/stunttux`.

## What goes over the network

- Commands you or Claude run in the copy have web access, for example to download packages.
- If `systemd-nspawn` is missing, stunttux downloads the `systemd-container` package from your system's own package source.

Nothing else.

## What Claude sees

In Claude Code, the output of commands run in the copy and the list of changes, including changed lines of settings files, become part of your conversation. Your agreement with Anthropic covers the conversation. Without Claude Code nothing leaves your terminal.

## Contact

kinetixia@proton.me
