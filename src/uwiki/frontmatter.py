"""Front matter of a page: top level keys with their lines and values, a small part of YAML read leniently,
so a malformed line spoils no other key."""

import functools
import itertools
import re
from dataclasses import dataclass

BLOCK = re.compile(r"\A---[ \t]*\r?\n.*?^(?:---|\.\.\.)[ \t]*(?:\r?\n|\Z)", re.DOTALL | re.MULTILINE)
TOP_KEY = re.compile(r"([^\s#:][^:]*?):(?:[ \t]+(.*?))?[ \t]*$")
KEY = re.compile(r'[\'"]?([^\s#:\'"][^:]*?)[\'"]?:(?:[ \t]+(.*?))?[ \t]*$')


def split(text):
    """Front matter of text with its `---` lines, empty if none, text after it and number of its first line."""
    m = BLOCK.match(text)
    front = m[0] if m else ""
    return front, text[len(front) :], front.count("\n") + 1


@functools.lru_cache(maxsize=4096)
def parse(front):
    """FrontMatter of its text, asked for by every command many times a page."""
    return FrontMatter(front)


@dataclass
class Entry:
    """Top level key as written."""

    written: str  # with its quotes
    line: int
    inline: str  # value on the line of the key
    block: list  # lines after it, indented or `- ` ones

    @property
    def key(self):
        return self.written.strip("'\"")

    def text(self):
        """Scalar: plain, quoted, folded or literal, lines joined; empty if none."""
        more = []
        for line in self.block:
            if line.startswith("-"):
                break
            more.append(line.strip())
        value = self.inline
        if value[:1] in (">", "|"):
            return ("\n" if value[0] == "|" else " ").join(more).strip()
        value = " ".join([value, *filter(None, more)])
        if value[:1] in ('"', "'") and value[-1:] == value[0] and len(value) > 1:
            return value[1:-1].replace("''", "'") if value[0] == "'" else value[1:-1]
        return re.sub(r"\s+#.*$", "", value).strip()

    def texts(self):
        """List of texts, inline `[a, b]` or `- a` lines, nested keys as `key: value` texts; None for no list."""
        if self.inline[:1] == "[" and self.inline[-1:] == "]":
            return [unquote_scalar(v) for v in split_flow(self.inline[1:-1])]
        if self.inline:
            return None
        items = [line.strip() for line in self.block if line.strip() and not line.strip().startswith("#")]
        return [unquote_scalar(v[2:]) if v.startswith("- ") or v == "-" else v for v in items] or None

    def tree(self):
        """Map or list of maps, `{a: 1, b: 2}` or indented `a: 1` lines, `- a: 1` items with keys under them;
        None for no such value."""
        if self.inline:
            return flow_map(self.inline) if self.inline[0] == "{" and self.inline[-1] == "}" else None
        lines = [line for line in self.block if line.strip() and not line.strip().startswith("#")]
        value = block_value([(len(line) - len(line.lstrip()), line.strip()) for line in lines])
        maps = isinstance(value, dict) or isinstance(value, list) and any(isinstance(v, dict) for v in value)
        return value if maps else None


class FrontMatter:
    """Values of top level keys, read only as shared; a key given twice has its first value."""

    def __init__(self, front):
        lines = front.splitlines()[1:-1]
        inside = lambda line: not line.strip() or line[0].isspace() or line.startswith("- ")
        self.entries = [
            Entry(m[1], n, (m[2] or "").strip(), list(itertools.takewhile(inside, lines[n - 1 :])))
            for n, line in enumerate(lines, 2)
            if (m := TOP_KEY.match(line))
        ]

    def value(self, key):
        """Scalar of a key written without quotes, None if missing or empty."""
        return next((entry.text() or None for entry in self.entries if entry.written == key), None)

    def line(self, key):
        """Line of key in the file, 1 if missing."""
        return next((entry.line for entry in self.entries if entry.key == key), 1)

    @functools.cached_property
    def items(self):
        """(key, value) in order: scalar as text, list as list of texts."""
        res = []
        for entry in self.entries:
            texts = entry.texts()
            res.append((entry.key, (self.value(entry.written) or "") if texts is None else texts))
        return res

    @functools.cached_property
    def tree(self):
        """Values by key as items gives them, maps and lists of maps nested as such."""
        first = {entry.key: entry for entry in reversed(self.entries)}
        res = {}
        for key, value in self.items:
            nested = first[key].tree()
            res[key] = value if nested is None else nested
        return res


def flow_map(text):
    res = {}
    for item in split_flow(text[1:-1]):
        key, _, value = item.partition(":")
        res[key.strip().strip("'\"")] = scalar(value)
    return res


def scalar(text):
    """Inline value: flow list or map, else unquoted text."""
    text = text.strip()
    if text[:1] == "[" and text[-1:] == "]":
        return [unquote_scalar(v) for v in split_flow(text[1:-1])]
    if text[:1] == "{" and text[-1:] == "}":
        return flow_map(text)
    return unquote_scalar(text)


def block_value(block):
    """Map or list of indented (indent, text) lines, of the lines at the first line's indent."""
    if not block:
        return ""
    indent = block[0][0]
    if block[0][1].startswith("-"):
        items = []
        for level, text in block:
            if level == indent and text.startswith("-"):
                items.append([(level + 2, text[1:].strip())] if text[1:].strip() else [])
            elif items:
                items[-1].append((level, text))
        return [
            block_value(item) if item and KEY.match(item[0][1]) else scalar(item[0][1]) if item else ""
            for item in items
        ]
    res = {}
    for n, (level, text) in enumerate(block):
        m = KEY.match(text)
        if level != indent or not m:
            continue
        if m[2]:
            res[m[1]] = scalar(m[2])
        else:
            nested = []
            for level2, text2 in block[n + 1 :]:
                if level2 <= indent and not (level2 == indent and text2.startswith("-")):
                    break
                nested.append((level2, text2))
            res[m[1]] = block_value(nested)
    return res


def split_flow(text):
    """Splits `a, "b, c", d` by commas outside quotes."""
    items, cur, quote = [], "", None
    for c in text:
        if quote:
            quote = None if c == quote else quote
        elif c in "\"'":
            quote = c
        elif c == ",":
            items.append(cur)
            cur = ""
            continue
        cur += c
    items.append(cur)
    return [item.strip() for item in items if item.strip()]


def unquote_scalar(value):
    value = value.strip()
    if len(value) > 1 and value[0] in "\"'" and value[-1] == value[0]:
        return value[1:-1]
    return re.sub(r"\s+#.*$", "", value)
