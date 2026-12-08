"""Country code -> display name / flag emoji, read from sims/flags.py WITHOUT importing it
(flags.py needs cairo, which the light-weight engage/collect jobs do not install)."""
import functools
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@functools.lru_cache(None)
def names():
    """{"US": "USA", "GB": "UK", ...} (upper-case names, as the sims print them)."""
    src = open(os.path.join(ROOT, "sims", "flags.py"), encoding="utf-8").read()
    return dict(re.findall(r'"([A-Z]{2})":\s*\{\s*"name":\s*"([^"]+)"', src))


def code_of(name):
    name = name.upper()
    for c, n in names().items():
        if n == name:
            return c
    return None


def emoji(code):
    return "".join(chr(0x1F1E6 + ord(ch) - 65) for ch in code.upper()) if code else ""


def pretty(name):
    """'UNITED' -> 'United', but keep short acronyms (USA, UK)."""
    return name if len(name) <= 3 else name.title()
