"""The user's own deny and ask rules for Bash.

Claude Code checks them against the command that finally runs. stunttux changes
that text, so it has to check them against what Claude originally wrote.
"""
import json
import os
import re


def settings_files(project):
    config = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")
    yield "/etc/claude-code/managed-settings.json"
    try:
        for name in sorted(os.listdir("/etc/claude-code/managed-settings.d")):
            yield os.path.join("/etc/claude-code/managed-settings.d", name)
    except OSError:
        pass
    yield os.path.join(config, "settings.json")
    if project:
        yield os.path.join(project, ".claude", "settings.json")
        yield os.path.join(project, ".claude", "settings.local.json")


def pattern(rule):
    """A regular expression for a rule such as Bash(sudo *), or None for other tools."""
    if rule in ("Bash", "Bash(*)", "Bash()"):
        return re.compile("")
    if not (rule.startswith("Bash(") and rule.endswith(")")):
        return None
    text = rule[5:-1]
    if text.endswith(":*"):
        return re.compile(re.escape(text[:-2]) + r"(\s|$)")
    tail = r"(\s.*)?$" if text.endswith(" *") else "$"
    text = text[:-2] if text.endswith(" *") else text
    return re.compile(".*".join(re.escape(part) for part in text.split("*")) + tail, re.S)


def verdict(texts, project):
    """Returns ("deny" or "ask", rule), or None when no rule applies."""
    found = None
    for path in settings_files(project):
        try:
            with open(path, encoding="utf-8") as handle:
                permissions = json.load(handle).get("permissions") or {}
            for kind in ("deny", "ask"):
                for rule in permissions.get(kind) or []:
                    matcher = pattern(rule) if isinstance(rule, str) else None
                    if matcher and any(matcher.match(text) for text in texts):
                        if kind == "deny":
                            return kind, rule
                        found = found or (kind, rule)
        except (OSError, ValueError, AttributeError, TypeError):
            continue
    return found
