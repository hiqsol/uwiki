"""Links between pages and reading order of pages in a folder, one for build, llms and the sidebar."""

import os

from .convert import Converter, Link
from .vault import read_front_matter


class Links:
    """Links of vault pages, read once: folder page links are its folder's. A vault has its own, `scanner.links`."""

    def __init__(self, scanner):
        self.scanner = scanner
        self.cache = {}  # node: Links of page in order, ones leading nowhere too
        self._reach = None

    def load(self, node):
        """Every link, embed, media source and ref of page or folder page, ValueError for an unreadable one."""
        if node not in self.cache:
            converter = Converter(node, self.scanner, follow=False)
            converter.mode = "md"
            self.cache[node] = converter.found
            try:
                converter.read()
            except ValueError:
                self.cache.pop(node)
                raise
            converter.found += self.front_refs(node)  # after the text's links: reading order follows the text
        return self.cache[node]

    def read(self, node):
        try:
            return self.load(node)
        except ValueError:
            return []

    def of(self, node):
        """Links of page or folder page to pages and folders, in order."""
        return [link for link in self.read(node) if link.node is not None]

    def files(self, node):
        """Full paths of attachments the page references, by wiki name, markdown path or raw HTML source."""
        return {os.path.abspath(link.file) for link in self.read(node) if link.file}

    def front_refs(self, node):
        """Refs in front matter values link the pages defining them, at the key's line."""
        refs = self.scanner.refs
        if node.source is None or not refs:
            return []
        front = read_front_matter(node.source.fullpath)
        found = [(refs.resolve(ref), ref, front.line(key)) for key, ref in refs.front_refs(front)]
        return [
            Link("ref", ref, line, line, d.node, section="" if d.anchor == d.node.anchor else ref)
            for d, ref, line in found
            if d is not None
        ]

    def targets(self, node):
        """Pages and folders node links to, in order of first link; an external ref leads outside the vault,
        not to the page defining it."""
        refs = self.scanner.refs
        return list(dict.fromkeys(link.node for link in self.of(node) if not (link.ref and refs.external(link.ref))))

    def reach(self):
        """Node: order it is first reached in, in a breadth-first walk of links from the root folder page."""
        if self._reach is None:
            root = self.scanner.root
            self._reach = {}
            if root.page:
                self._reach[root] = 0
                todo = [root]
                for node in todo:
                    for target in self.targets(node):
                        if target not in self._reach:
                            self._reach[target] = len(self._reach)
                            todo.append(target)
        return self._reach

    def orphans(self):
        """Pages no chain of links leads to from the root folder page, with the reason, root page excepted.

        Without root folder page a page any other page links to is reached.
        """
        root = self.scanner.root
        pages = set(self.scanner.pages().values())
        linked = {target for page in pages for target in self.targets(page) if target is not page}
        reached = self.reach() if root.page else linked
        name = root.page.name if root.page else ""
        return {
            page: f"not reachable from {name}.md" if page in linked else "no page links here"
            for page in pages
            if page not in reached and page is not root
        }


class Order:
    """Reading order of pages and folders in a folder.

    Folder page first, then pages it links in order of its links, every other page right after
    the first page linking it, recursively, so related pages stay together, general before specific.
    Pages no page of the folder links go by first reach from the root folder page, unreachable ones by name.
    Link to a page inside a subfolder counts for the subfolder, a subfolder links what its folder page does.
    """

    def __init__(self, scanner):
        self.links = scanner.links
        self.cache = {}

    def children(self, folder):
        if folder not in self.cache:
            self.cache[folder] = self.sort(folder)
        return self.cache[folder]

    def sort(self, folder):
        kids = list(folder.children.values())
        owner = {}
        for kid in kids:
            for node in self.inner(kid):
                owner[node] = kid
        seen = set()
        res = []

        def visit(node):
            claimed = [owner[t] for t in self.links.targets(node) if t in owner]
            claimed = [kid for kid in dict.fromkeys(claimed) if kid not in seen and kid is not node]
            seen.update(claimed)
            for kid in claimed:
                res.append(kid)
                visit(kid)

        if folder.page:
            visit(folder)
        if len(seen) == len(kids):
            return res
        # walking links from the root reads the whole vault, so only for pages the folder does not link
        reach = self.links.reach()
        first = {kid: min((reach[n] for n in self.inner(kid) if n in reach), default=None) for kid in kids}
        rest = sorted(range(len(kids)), key=lambda i: (first[kids[i]] is None, first[kids[i]] or 0, i))
        for kid in (kids[i] for i in rest):
            if kid not in seen:
                seen.add(kid)
                res.append(kid)
                visit(kid)
        return res

    @staticmethod
    def inner(node):
        """Node and, for a folder, every page and folder in it."""
        yield node
        if node.is_folder:
            for child in node.children.values():
                yield from Order.inner(child)
