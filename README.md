<p align="center">
  <picture>
    <source media="(prefers-reduced-motion: reduce)" srcset="docs/images/banner-still.webp">
    <img src="docs/images/banner.webp" width="100%" alt="The word stunttux in blocks of ice, with open water between stunt and tux. A penguin waits on the first letter. Its double in a red helmet tries the jump, falls in, tries again and lands it. Then a striped plank drops into place and the first penguin walks across">
  </picture>
</p>

<h1 align="center">Try a change on a copy of your Linux first</h1>

stunttux is a tool for Linux and a Claude Code plugin. The penguin in the helmet is a copy of your system. It takes the jump, and it takes the fall. Your real system stays on the first letter until there is a safe way across.

<p align="center">
  <a href="#how-it-will-work"><strong>How it will work</strong></a> &nbsp;&nbsp;
  <a href="#limits-of-the-first-version">Limits</a> &nbsp;&nbsp;
  <a href="LICENSE">License</a> &nbsp;&nbsp;
  <a href="docs/START-PL.md" lang="pl">Po&nbsp;polsku</a>
</p>

> [!IMPORTANT]
> stunttux is being built right now. **There is nothing to install yet.** This page describes the plan for the first version and will change when the code is here.

## How it will work

You ask for something like "install a web server". Then:

1. **Copy.** stunttux makes a trial copy of your running system.
2. **Try.** The change is made in the copy. The copy starts with its own services, and stunttux checks that what worked before still works.
3. **Ask.** You see what would change on your real system and answer once.
4. **Move.** Say yes and the change goes to your real system, merged with anything you edited in the meantime. Say no and the copy is thrown away.

What was there before is kept, so you can undo the change later.

There will be two ways to use it:

| Use it | How |
| --- | --- |
| in Claude Code | ask in plain words, stunttux sends system changes to the copy |
| on its own | the same tool in your terminal, without Claude |

## Limits of the first version

| | Planned |
| --- | --- |
| Ubuntu and Debian | yes |
| Programs, services, settings in `/etc` | yes |
| Fedora, Arch and others | not yet |
| Kernel, graphics drivers, desktop look | no |

The copy uses the same kernel as your system, so a new kernel or driver can't be tried in it. It is not a backup.

## What has been tried so far

Early experiments in Ubuntu 24.04 in the cloud, before any of this code existed:

- A copy of the whole system was ready in 3&nbsp;ms. Files are shared until something changes them.
- The copy started with its own services, and a web server installed in it answered after about a second.
- The change was then moved to a second system where the same settings file had been edited. Both edits were kept.
- Docker did not start in the copy.

It has not been tried on a real desktop computer yet.

[MIT license](LICENSE).
