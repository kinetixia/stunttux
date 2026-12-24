---
name: system-changes
description: Use when the user wants to install, remove, update, configure or repair something on their Linux system (packages, services, users, files in /etc), or wants to undo such a change. Also for Polish requests such as zainstaluj, zaktualizuj system, ustaw serwer, napraw usługę, cofnij to.
---

# Changing the system with stunttux

System changes run in a copy of the user's system. The user talks in plain language and never has to type a stunttux command.

## Make a change

1. Write ordinary commands: `sudo apt install -y nginx`, `sudo tee /etc/...`, `sudo systemctl restart ...`. They land in the copy on their own.
   - Keep system commands apart from project commands. A command that mixes them is refused and nothing runs.
   - Use `-y`. Nobody can answer a prompt inside the copy.
   - Create and edit system files with Bash. The Edit and Write tools only reach the real system, so they are refused there.
   - The copy has no home folders. Bring a file in with `stunttux put ~/site.conf /etc/nginx/sites-available/site.conf`.
   - The copy has its own network. Web downloads work from your commands. A server started in the copy answers on `localhost` inside it, so `curl http://localhost` is fine, but the user cannot open it in their browser yet.
2. Check that it does what the user asked, not only that the command finished.
3. Run `stunttux review`, and name what matters: `stunttux review --http http://localhost/`, `--port 5432` or `--command "nginx -t"`. It compares the copy with the system as it was and checks that nothing which worked before broke.
4. If a check failed, fix it in the copy and review again. Do not apply a failing copy unless the user knows and wants it.
5. Say in one or two sentences what works and what will change. Mention anything listed as not carried over (data made in the copy, for example a new database). That part has to be repeated on the real system after the apply.
6. Run `stunttux apply`. The user sees one permission window with the full list. Do not ask the same question in the chat first.

The review restarts the copy and usually takes half a minute.

## After the apply

- It worked: say so, and mention that it can be undone.
- Something was changed on the real system in the meantime: nothing was touched. Show the user what clashes and ask which version to keep.
- The copy is different from what was shown: review again.
- Everything was put back, because something that worked stopped working on the real system. Tell the user what it was.
- Admin rights are needed: stunttux could not ask for the administrator password. Give the user the command from the message to type in a terminal.
- The user says no: ask what to change, or drop the copy with `stunttux discard` if they do not want it.

## Undo

"Undo it" after an apply means `stunttux history` to find the change, then `stunttux undo ID`. Before an apply there is nothing to undo on the real system, so `stunttux discard` is enough.

## Things a copy cannot show

Kernel, drivers, graphics, disks, the live network, snap and flatpak go to the real system. The user is asked each time, and stunttux cannot take these back. Say that before you start.

If the user clearly wants to skip the copy, put `STUNTTUX=host` in front of the command. They are asked once for each such command. Never do this on your own to get around a problem in the copy.
