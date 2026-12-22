"""Attachments pages reference, as build resolves them: by wiki name, markdown path or raw HTML source."""

import os

from .order import Links


class Uses:
    """Attachments of vaults with the pages referencing each, files no page references with none."""

    def __init__(self, vaults, links=None):
        self.vaults = vaults
        self.links = {} if links is None else links  # scanner: links of its pages
        self.pages = {}  # scanner: {path: pages referencing it}
        self.shown = {}  # scanner: prefix its files are shown with, as its pages are

    def collect(self):
        for scanner, page, shown in self.vaults.files():
            uses = self.pages.setdefault(scanner, {})
            rel = os.path.relpath(page.source.fullpath, scanner.path)
            if scanner not in self.shown and shown.endswith(rel):
                self.shown[scanner] = shown[: len(shown) - len(rel)]
            if scanner not in self.links:
                self.links[scanner] = Links(scanner)
            try:
                files = self.links[scanner].files(page)
            except OSError:
                continue
            for path in files:
                uses.setdefault(path, set()).add(page)
        return self

    def files(self):
        """(shown path, pages referencing it, size) of every attachment, referenced and not, by path."""
        res = []
        for scanner, uses in self.pages.items():
            paths = {os.path.abspath(p) for p in scanner.file_paths(pages=False)} | set(uses)
            for path in sorted(paths):
                if os.path.basename(path) == "uwiki.toml":
                    continue
                rel = os.path.relpath(path, scanner.path)
                shown = self.shown[scanner] + rel if scanner in self.shown else os.path.relpath(path)
                try:
                    size = os.path.getsize(path)
                except OSError:
                    size = 0
                res.append((shown, len(uses.get(path, ())), size))
        return res
