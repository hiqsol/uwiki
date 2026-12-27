"""Lines of page text: which are code, headings and items of numbered lists, one walk for every command."""

import functools
import re
from dataclasses import dataclass

from .vault import cebabize

FENCE = re.compile(r"^\s*(```|~~~)")
HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*$")
NUMBERED = re.compile(r"^([ \t]*)(\d+)([.)])([ \t]+)")
LIST_BREAK = re.compile(r"^(?:[-*+] |>|#{1,6}\s)")


def fenced(lines):
    """Yields lines with whether they are fenced code, fences included."""
    fence = None
    for line in lines:
        f = FENCE.match(line)
        yield line, bool(fence or f)
        if not fence:
            fence = f and f[1]
        elif f and f[1] == fence:
            fence = None


def prose(text):
    """Line indexes and lines outside fenced code."""
    for i, (line, code) in enumerate(fenced(text.splitlines())):
        if not code:
            yield i, line


def headings(text):
    """Yields lines with their heading matches, None for non headings and fenced code."""
    for line, code in fenced(text.splitlines(keepends=True)):
        yield line, None if code else HEADING.match(line)


def section(text, heading):
    """Extracts section from given heading till next heading of same or higher level."""
    res = ""
    level = 0
    for line, m in headings(text):
        if m and level and len(m[1]) <= level:
            break
        if m and not level and cebabize(m[2]) == cebabize(heading):
            level = len(m[1])
        if level:
            res += line
    return res


def section_key(heading):
    """Key of a section items are in, '' for the first list of the page."""
    return cebabize(heading) if heading else ""


@dataclass(frozen=True)
class Item:
    """Item of a numbered list."""

    line: int  # index in the text
    path: str  # place in its list, `3`, nested `3.2`
    sections: tuple  # sections whose first list it is in: '' for the page, heading text; links name an item by them
    number: int  # as written
    expected: int  # the one after the item before with a marker of its kind, `1. ` or `1) `
    dot: bool  # `1. `, not `1) ` or `1.<tab>`

    @property
    def keys(self):
        return [section_key(heading) for heading in self.sections]


@functools.lru_cache(maxsize=4096)
def items(text):
    """Items of every numbered list: nesting by indentation, lazy continuation lines keep a list going."""
    res = []
    heading, seen, page = "", set(), False
    stack, sections, blank = [], (), False  # stack: [indent, count, {dot: last number}] of open lists
    for i, line in prose(text):
        h = HEADING.match(line)
        m = NUMBERED.match(line)
        if h:
            heading, stack = h[2], []
        elif m:
            indent, number = len(m[1].expandtabs(4)), int(m[2])
            if not stack:
                sections = () if page else ("",)
                page = True
                if heading and cebabize(heading) not in seen:
                    sections += (heading,)
                    seen.add(cebabize(heading))
            while stack and stack[-1][0] > indent:
                stack.pop()
            if not stack or stack[-1][0] < indent:
                stack.append([indent, 0, {}])
            dot = m[3] == "." and m[4][0] == " "
            stack[-1][1] += 1
            last = stack[-1][2]
            expected = last.get(dot, number - 1) + 1
            last[dot] = number
            res.append(Item(i, ".".join(str(count) for _, count, _ in stack), sections, number, expected, dot))
        elif line.strip() and not line[0].isspace() and (blank or LIST_BREAK.match(line)):
            stack = []
        blank = not line.strip()
    return tuple(res)


def list_items(text):
    """Items links can name: of the first numbered list of the page and of the first one under every heading."""
    return [item for item in items(text) if item.sections]
