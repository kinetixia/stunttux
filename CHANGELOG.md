# Changelog

## 0.1.2

For people who make browser games next to a copy that is still open.

- Asking which program holds a port, such as `lsof -i :5173`, looks at the real computer when your own development server uses that port. Before, the answer came from the copy, where nothing runs there.
- Opening a page in your browser and asking about the graphics card also stay on the real computer.
- Tried in Claude Code together with playermind, rocore, oops, cobblecat, kimpact, ferret and ruckus.

## 0.1.1

- A running service restarts after the move when its settings or program changed, and the window says why.
- The window names what you asked for first and counts the packages it needs. Those are marked as automatic, so `apt autoremove` can clean them up later.

## 0.1.0

First version, for Ubuntu and Debian.

- Commands from Claude that change the system run in a copy of it. Project work stays where it is.
- `stunttux review` checks the copy and lists what would change. `stunttux apply` shows one permission window with that list.
- Commands a copy cannot show (disks, kernel, drivers, live network, snap, flatpak) are asked about separately.
- The permission window is in English or Polish, following the language of the system.
