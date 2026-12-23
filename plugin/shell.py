"""Splits a Bash command line into the simple commands it would run.

This is not a full shell. It finds the program, the words and the redirections
of every command, also inside $(...), `...`, <(...), groups, loops and
conditions. What it cannot follow raises Unclear, and the caller decides.
"""


class Unclear(ValueError):
    pass


class Word:
    """One shell word. `value` has the quotes removed, `$x` stays as written."""

    __slots__ = ("raw", "value", "dynamic", "quoted")

    def __init__(self, raw, value, dynamic, quoted):
        self.raw, self.value, self.dynamic, self.quoted = raw, value, dynamic, quoted

    def __repr__(self):
        return "Word(%r)" % self.value


class Command:
    """One simple command, with its place in the text it came from."""

    __slots__ = ("assigns", "words", "redirects", "start", "end", "before", "after", "nested", "heredoc")

    def __init__(self, start, before, nested):
        self.assigns, self.words, self.redirects = [], [], []
        self.start = self.end = start
        self.before, self.after = before, ""
        self.nested = nested
        self.heredoc = False

    @property
    def values(self):
        return [word.value for word in self.words]

    def __repr__(self):
        return "Command(%r)" % self.values


KEYWORDS = {"if", "then", "elif", "else", "fi", "while", "until", "do", "done", "{", "}", "!", "time", "esac"}
SEPARATORS = ("&&", "||", ";;&", ";;", ";&", "|&", ";", "|", "&", "\n")
REDIRECTS = ("&>>", "<<<", "<<-", "&>", ">>", "<<", ">&", "<&", ">|", "<>", ">", "<")
BREAKS = set(" \t\n;|&<>()")


def matching(text, at, opening, closing):
    """Index just past the bracket that closes the one before `at`."""
    depth = 1
    while at < len(text):
        char = text[at]
        if char == "\\":
            at += 2
            continue
        if char == "'" and closing != "}":
            at = text.find("'", at + 1)
            if at < 0:
                raise Unclear("quote is not closed")
        elif char == '"':
            at = closing_quote(text, at + 1)
        elif char == opening:
            depth += 1
        elif char == closing:
            depth -= 1
            if not depth:
                return at + 1
        at += 1
    raise Unclear("%s is not closed" % opening)


def closing_quote(text, at):
    """Index of the double quote that ends the string starting at `at`."""
    while at < len(text):
        char = text[at]
        if char == "\\":
            at += 2
        elif char == '"':
            return at
        elif text.startswith("$(", at):
            at = matching(text, at + 2, "(", ")")
        else:
            at += 1
    raise Unclear("quote is not closed")


class Parser:
    def __init__(self, text, nested=False):
        self.text, self.at, self.nested = text, 0, nested
        self.commands = []
        self.pending = []  # here-documents whose body has not come yet

    def inner(self, text):
        self.commands += Parser(text, nested=True).parse()

    def parse(self):
        text = self.text
        before, current = "", None
        case_depth = 0

        def finish(separator):
            nonlocal current, before
            if current is not None:
                current.end = self.at
                current.after = separator
                self.commands.append(current)
            current, before = None, separator

        while self.at < len(text):
            char = text[self.at]
            if char in " \t":
                self.at += 1
                continue
            if text.startswith("\\\n", self.at):
                self.at += 2
                continue
            if char == "#":
                end = text.find("\n", self.at)
                self.at = len(text) if end < 0 else end
                continue
            redirect = self.redirect_operator()
            if redirect:
                if current is None:
                    current = Command(self.at, before, self.nested)
                self.redirect(current, redirect)
                continue
            separator = next((s for s in SEPARATORS if text.startswith(s, self.at)), None)
            if separator:
                finish(separator)
                self.at += len(separator)
                if separator == "\n":
                    self.skip_heredocs()
                continue
            if text.startswith("((", self.at) and current is None:
                self.at = matching(text, self.at + 1, "(", ")")
                continue
            if char == "(":
                if current is not None and len(current.words) == 1 and text[self.at + 1:self.at + 2] == ")":
                    current = None  # name() starts a function, its body is read as commands
                    self.at += 2
                    continue
                if current is not None:
                    raise Unclear("unexpected (")
                self.at += 1
                before = "("
                continue
            if char == ")":
                if case_depth and current is not None:
                    current = None  # the pattern of a case branch
                else:
                    finish(")")
                self.at += 1
                before = ""
                continue
            start = self.at
            word = self.word()
            if current is None:
                if not word.quoted and word.value in KEYWORDS:
                    case_depth -= word.value == "esac"
                    continue
                if word.value in ("for", "select", "case") and not word.quoted:
                    case_depth += word.value == "case"
                    self.skip_header(word.value)
                    continue
                if word.value == "function" and not word.quoted:
                    self.space()
                    self.word()
                    continue
                current = Command(start, before, self.nested)
            name = word.raw.split("=", 1)[0].rstrip("+")
            if not current.words and "=" in word.raw and name.replace("_", "a").isalnum() and not name[0].isdigit():
                current.assigns.append((name, word))
            else:
                current.words.append(word)
        finish("")
        if self.pending:
            raise Unclear("here-document has no body")
        return self.commands

    def space(self):
        while self.at < len(self.text) and self.text[self.at] in " \t":
            self.at += 1

    def skip_header(self, kind):
        """Reads `x in a b c` of a loop, or `x in` of a case."""
        while self.at < len(self.text):
            self.space()
            if self.at >= len(self.text) or self.text[self.at] in ";\n":
                return
            if self.text.startswith("((", self.at):
                self.at = matching(self.text, self.at + 1, "(", ")")
                continue
            if self.text[self.at] in BREAKS:
                raise Unclear("unexpected %s" % self.text[self.at])
            if self.word().value == "in" and kind == "case":
                return

    def redirect_operator(self):
        text, at = self.text, self.at
        while at < len(text) and text[at].isdigit():
            at += 1
        operator = next((r for r in REDIRECTS if text.startswith(r, at)), None)
        if operator and text[at + len(operator):at + len(operator) + 1] == "(" and operator in "<>":
            return None  # process substitution, part of a word
        return text[self.at:at] + operator if operator else None

    def redirect(self, command, operator):
        self.at += len(operator)
        self.space()
        if self.at >= len(self.text) or self.text[self.at] in "\n;|":
            raise Unclear("redirection without a target")
        target = self.word()
        kind = operator.lstrip("0123456789")
        if kind in ("<<", "<<-"):
            command.heredoc = True
            self.pending.append((target.value, kind == "<<-", target.quoted))
        else:
            command.redirects.append((kind, target))

    def skip_heredocs(self):
        for marker, tabs, quoted in self.pending:
            body = []
            while True:
                if self.at >= len(self.text):
                    raise Unclear("here-document is not closed")
                end = self.text.find("\n", self.at)
                end = len(self.text) if end < 0 else end
                line = self.text[self.at:end]
                self.at = min(end + 1, len(self.text))
                if (line.lstrip("\t") if tabs else line) == marker:
                    break
                body.append(line)
            if not quoted:
                self.substitutions("\n".join(body))
        self.pending = []

    def substitutions(self, text):
        """Finds commands inside expanded text, such as an unquoted here-document."""
        at = 0
        while at < len(text):
            if text[at] == "\\":
                at += 2
            elif text.startswith("$(", at) and not text.startswith("$((", at):
                end = matching(text, at + 2, "(", ")")
                self.inner(text[at + 2:end - 1])
                at = end
            elif text[at] == "`":
                end = self.backtick(text, at + 1)
                at = end
            else:
                at += 1

    def backtick(self, text, at):
        end = at
        while end < len(text) and text[end] != "`":
            end += 2 if text[end] == "\\" else 1
        if end >= len(text):
            raise Unclear("backtick is not closed")
        self.inner(text[at:end].replace("\\`", "`"))
        return end + 1

    def word(self):
        text, start = self.text, self.at
        value, dynamic, quoted = [], False, False
        at = start
        while at < len(text):
            char = text[at]
            if char == "\\":
                if text[at + 1:at + 2] != "\n":
                    value.append(text[at + 1:at + 2])
                    quoted = True
                at += 2
            elif char == "'":
                end = text.find("'", at + 1)
                if end < 0:
                    raise Unclear("quote is not closed")
                value.append(text[at + 1:end])
                quoted, at = True, end + 1
            elif char == '"':
                end = closing_quote(text, at + 1)
                inside = text[at + 1:end]
                self.substitutions(inside)
                dynamic = dynamic or "$" in inside.replace("\\$", "") or "`" in inside.replace("\\`", "")
                for mark in '\\"$`':
                    inside = inside.replace("\\" + mark, mark)
                value.append(inside)
                quoted, at = True, end + 1
            elif text.startswith("$'", at):
                end = at + 2
                while end < len(text) and text[end] != "'":
                    end += 2 if text[end] == "\\" else 1
                if end >= len(text):
                    raise Unclear("quote is not closed")
                # The escapes may spell anything, so the word counts as unknown.
                value.append(text[at + 2:end])
                quoted = dynamic = True
                at = end + 1
            elif text.startswith("$((", at):
                end = matching(text, at + 2, "(", ")")
                value.append(text[at:end])
                dynamic, at = True, end
            elif text.startswith("$(", at) or (char in "<>" and text.startswith("(", at + 1)):
                end = matching(text, at + 2, "(", ")")
                self.inner(text[at + 2:end - 1])
                value.append(text[at:end])
                dynamic, at = True, end
            elif text.startswith("${", at):
                end = matching(text, at + 2, "{", "}")
                self.substitutions(text[at + 2:end - 1])
                value.append(text[at:end])
                dynamic, at = True, end
            elif char == "`":
                end = self.backtick(text, at + 1)
                value.append(text[at:end])
                dynamic, at = True, end
            elif char in BREAKS:
                if char == "(" and at > start and text[at - 1] == "=":
                    end = matching(text, at + 1, "(", ")")  # an array
                    value.append(text[at:end])
                    dynamic, at = True, end
                    continue
                break
            else:
                dynamic = dynamic or char == "$"
                value.append(char)
                at += 1
        if at == start:
            raise Unclear("unexpected %r" % text[at:at + 1])
        self.at = at
        return Word(text[start:at], "".join(value), dynamic, quoted)


def parse(text):
    return Parser(text).parse()
