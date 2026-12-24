#!/usr/bin/env python3
"""Every sentence for people has a Polish version. Reads the code, so it needs no root and no copy."""
import ast
import os
import sys

sys.dont_write_bytecode = True
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

from engine import polish  # noqa: E402

RAW = {"internal", "command_failed", "packages_failed", "repack_failed", "unhealthy"}  # carry technical output


def text_of(node):
    """The sentences a node can become, with 1 in place of values. Empty when it is not fixed text."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [node.value]
    if isinstance(node, ast.JoinedStr):
        return ["".join(p.value if isinstance(p, ast.Constant) else "1" for p in node.values)]
    if isinstance(node, ast.IfExp):
        return text_of(node.body) + text_of(node.orelse)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return [a + b for a in text_of(node.left) or ["1"] for b in text_of(node.right) or ["1"]]
    if isinstance(node, ast.BoolOp):
        return [t for v in node.values for t in text_of(v)]
    return []


def sentences():
    for name in sorted(os.listdir(f"{ROOT}/engine")):
        if not name.endswith(".py"):
            continue
        with open(f"{ROOT}/engine/{name}") as src:
            tree = ast.parse(src.read())
        for node in ast.walk(tree):
            found = []
            if isinstance(node, ast.Call):
                called = getattr(node.func, "id", getattr(node.func, "attr", ""))
                owner = getattr(getattr(node.func, "value", None), "id", "")
                if called in ("Fail", "bad") and len(node.args) > 1 and getattr(node.args[0], "value", "") not in RAW:
                    found = text_of(node.args[1])
                elif called == "note" and len(node.args) == 3:
                    found = text_of(node.args[2])
                elif called == "append" and owner in ("warnings", "left"):
                    found = text_of(node.args[0])
            elif isinstance(node, ast.Dict):
                for key, value in zip(node.keys, node.values):
                    if getattr(key, "value", "") == "why" or getattr(key, "value", "") == "message":
                        found += text_of(value)
            elif isinstance(node, ast.Return) and name == "keeper.py" and isinstance(node.value, ast.Tuple):
                found = text_of(node.value.elts[-1])
            for text in found:
                yield f"{name}:{node.lineno}", text


def main():
    all_of_them = list(sentences())
    bad = [(where, text) for where, text in all_of_them if polish.sentence(text) == text
           and text != "1: 1"]  # only values, no words
    for where, text in bad:
        print(f"no Polish: {where}: {text}")
    print(f"{len(all_of_them) - len(bad)} of {len(all_of_them)} sentences translated")
    return bool(bad) or len(all_of_them) < 50


if __name__ == "__main__":
    sys.exit(main())
