<p align="center">
  <picture>
    <source media="(prefers-reduced-motion: reduce)" srcset="docs/images/banner-still.webp">
    <img src="docs/images/banner.webp" width="100%" alt="The word stunttux in blocks of ice, with open water between stunt and tux. A penguin waits on the first letter. Its double in a red helmet tries the jump, falls in, tries again and lands it. Then a striped plank drops into place and the first penguin walks across">
  </picture>
</p>

<h1 align="center">Try a change on a copy of your Linux first</h1>

The penguin in the helmet is a copy of your system. It takes the jump, and it takes the fall. stunttux makes that copy, tries the change there and checks that everything still works. Your real system changes only after you say yes. Use it in Claude Code, or on its own in a terminal.

<p align="center">
  <a href="#install"><strong>Install</strong></a> &nbsp;&nbsp;
  <a href="#example">Example</a> &nbsp;&nbsp;
  <a href="#limits">Limits</a> &nbsp;&nbsp;
  <a href="SECURITY.md">Security</a> &nbsp;&nbsp;
  <a href="PRIVACY.md">Privacy</a> &nbsp;&nbsp;
  <a href="docs/START-PL.md" lang="pl">Po&nbsp;polsku</a>
</p>

## Install

You need **Ubuntu or Debian**, Python 3.10+, 1 GB of free disk space and an administrator password.

### In Claude Code

```text
/plugin install stunttux --marketplace kinetixia/stunttux
```

Restart Claude Code. There are no commands to learn. Ask the way you always do, for example "install a web server".

<details>
<summary>Claude Code older than 2.1.275</summary>

Run these two commands, one at a time.

```text
/plugin marketplace add kinetixia/stunttux
```

```text
/plugin install stunttux@stunttux
```

</details>

### Without Claude

```sh
git clone https://github.com/kinetixia/stunttux
sudo ./stunttux/cli/stunttux install
```

Then put `stunttux` in front of a command:

```sh
stunttux apt install nginx
```

## Example

A web server is running. Someone edits its settings and loses one semicolon.

<p>
<picture>
  <source media="(max-width: 600px)" srcset="docs/images/fall-phone.webp">
  <img src="docs/images/fall.webp" width="100%" alt="Left, the copy: a semicolon is missing in nginx.conf, the nginx service failed and port 80 no longer answers. The penguin in the helmet is in the water. Right, the real system: the web server still answers 200 OK and the other penguin stands dry on its block of ice">
</picture>
</p>

The server went down in the copy. The real one kept answering the whole time. This is the output of a real run on Ubuntu 24.04, shortened.

## What happens to a change

1. **Copy.** Your running system gets a copy in about 3 seconds. Only what changes takes up space.
2. **Try.** The change is made in the copy, which runs its own services.
3. **Check.** The copy is restarted. Services and ports that worked before have to work again.
4. **Ask.** You see the programs, files, services and accounts that would change, and answer once.
5. **Move.** Services whose settings changed are restarted. Settings you edited in the meantime are merged. If you changed the same lines, nothing is touched and you are told.

If a service that worked stops working after the move, everything is put back.

## In Claude Code

| Say | What happens |
| --- | --- |
| "install a web server" | Claude tries it in the copy, then you get one question |
| "undo it" | the last change is taken back |
| "no" to the question | your system stays as it was |

Work on your project, such as editing code or running tests, stays where it is. Only changes to the system go to the copy.

## In the terminal

| Command | What it does |
| --- | --- |
| `stunttux` | opens the copy, change what you like |
| `stunttux COMMAND` | tries one command, then asks |
| `stunttux review` | checks the copy, shows the changes |
| `stunttux apply` | moves them to your system |
| `stunttux discard` | throws the copy away |
| `stunttux undo` | takes a moved change back |
| `stunttux history` | lists moved changes |

`stunttux help` shows the rest. Everything for scripts is in [the engine notes](docs/engine.md).

## Limits

- **Kernel, drivers, graphics, disks, snap and flatpak** can't be tried in the copy. In Claude Code you are asked before each such command, and stunttux can't undo it.
- **Data made in the copy stays there,** for example the contents of a new database. Your home folders are not visible in the copy.
- **Changes to existing accounts** are not moved, except for joining a group.
- **Services in the copy have no internet,** so a bot or a mailer can't act twice. Docker stays asleep.
- **A script that calls `sudo` by itself,** such as a Makefile, is not recognised by the plugin and changes your real system.
- **It protects against mistakes, not against malware.** It is not a backup either. Undo covers the newest 10 changes.

## Settings

| | |
| --- | --- |
| `STUNTTUX=off` | set before starting Claude Code, turns the plugin off |
| `STUNTTUX=host` | in front of one command, skips the copy after asking you |

The questions are in Polish when your system is in Polish, and in English otherwise.

## How it was tested

All 15 test scenarios pass on Ubuntu 24.04 and on 26.04. They run on whole systems, booted for the test. After an undo, programs, settings and files are compared with the state before the change. On 26.04 an upgrade of about 80 packages took 26 seconds to move and 23 seconds to undo.

The plugin was run in the real Claude Code 2.1.357 with scripted answers in place of the model.

**Not tested yet:** an ordinary desktop computer, Ubuntu 22.04, Debian, and conversations with a real model. The tests ran in the cloud. Start with a computer you can afford to repair.

[MIT license](LICENSE).
