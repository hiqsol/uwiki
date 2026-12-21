"""Attachments pages reference, as build resolves them: by wiki name, markdown path or raw HTML source."""

import os

from .convert import Converter


class UseConverter(Converter):
    """Converts a page as markdown, noting every attachment it points at, embedded pages left to themselves."""

    def __init__(self, page, scanner, uses):
        super().__init__(page, scanner)
        self.mode = "md"
        self.uses = uses

    def file_src(self, path, image=False):
        self.uses.setdefault(os.path.abspath(path), set()).add(self.page)
        return super().file_src(path, image)

    def embed_note(self, text):
        return ""


class Uses:
    """Attachments of vaults with the pages referencing each, files no page references with none."""

    def __init__(self, vaults):
        self.vaults = vaults
        self.pages = {}  # scanner: {path: pages referencing it}
        self.shown = {}  # scanner: prefix its files are shown with, as its pages are

    def collect(self):
        for scanner, page, shown in self.vaults.files():
            uses = self.pages.setdefault(scanner, {})
            rel = os.path.relpath(page.source.fullpath, scanner.path)
            if scanner not in self.shown and shown.endswith(rel):
                self.shown[scanner] = shown[: len(shown) - len(rel)]
            try:
                UseConverter(page, scanner, uses).read()
            except (OSError, ValueError):
                continue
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
