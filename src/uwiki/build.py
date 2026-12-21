"""Builds given folders and files of a vault into single HTML and markdown file."""

import contextlib
import html
import json
import os
import re
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

from . import __version__
from .attachments import Attachments, FileOptions, FilesError, Remote, folder_name
from .check import Checker, CheckOptions
from .config import Config, dumps
from .convert import Converter
from .order import Links, Order
from .refs import Refs
from .source import Source
from .stats import Stats
from .vault import (
    GENERATED_MARKDOWN,
    Filter,
    Selection,
    cebabize,
    front_matter_items,
    front_matter_tree,
    is_generated_markdown,
    read_parts,
    titleize,
)

ASSETS = os.path.join(os.path.dirname(os.path.realpath(__file__)), "assets")


class UsageError(ValueError):
    """Command line options that do not go together."""


def read_asset(name):
    with open(os.path.join(ASSETS, name), encoding="utf-8") as f:
        return f.read()


GENERATOR = '<meta name="generator" content="uwiki">'


def is_built_html(path):
    """Recognize a generated vault page by the generator tag in its head, or, as built by releases
    before it, by the markup of its config box and data."""
    with open(path, encoding="utf-8", errors="replace") as f:
        if GENERATOR in f.read(1024):
            return True
        f.seek(0)
        page = f.read()
    return 'id="_config_box" class="box"' in page and 'type="application/json" id="data"' in page


def write_atomic(file, text):
    """Writes a temporary file beside, then renames it over file, so a reader never gets half of it;
    through a symlink as writing would, keeping the mode the file had."""
    file = os.path.realpath(file)
    folder, name = os.path.split(file)
    os.makedirs(folder, exist_ok=True)
    tmp = os.path.join(folder, f".{name}.{os.getpid()}.tmp")
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(text)
        with contextlib.suppress(FileNotFoundError):
            os.chmod(tmp, os.stat(file).st_mode & 0o7777)
        os.replace(tmp, file)
    except BaseException:
        with contextlib.suppress(OSError):
            os.remove(tmp)
        raise


def icon():
    """Favicon of built pages as a data URI, so the HTML stays one file."""
    return "data:image/svg+xml," + quote(read_asset("favicon.svg").strip(), safe=" /=:.,-()")


@dataclass
class BuildOptions:
    backlinks: bool = True
    front_matter: bool = True
    up: str = ""  # URL of a page above the wiki, as a site index, the logo before the title links to
    live: bool = False  # page reloads when its file is rebuilt, as Last-Modified of the page tells
    live_reload: bool = False  # served only: page reloads after a rebuild, as the server tells
    attachment_base: str = ""  # served only: URL attachments are served at
    source_lines: bool = False  # served only: blocks carry the source line they start at, for editing
    files: FileOptions = field(default_factory=FileOptions)  # where attachments go


class Builder:
    """Renders selected pages in reading order, folders on the way to them by title only.

    Collects links to vault pages left out of the build as `path:line: message` problems.
    """

    SEP = " › "

    def __init__(self, selection, outdir=".", options=None, build_id="", issues=None, settings=None, files=None):
        self.selection = selection
        self.settings = settings or {}  # build options as config and command line give them, help shows them
        self.scanner = selection.scanner
        self.outdir = outdir
        self.options = options or BuildOptions()
        self.attachment_base = self.options.attachment_base
        # attachments the pages reference and where they point at each
        self.files = files or Attachments(
            self.scanner.path, outdir, options=self.options.files, base=self.attachment_base
        )
        self.build_id = build_id
        self.problems = {}
        self.issues = issues or {}  # real path of page file: [(line, message, warning)] check reports
        self.links = Links(self.scanner)
        self.order = Order(self.scanner, self.links)
        self._backlinks = None
        self._config = None

    @property
    def config(self):
        if self._config is None:
            self._config = Config.load(self.scanner.path)
        return self._config

    @property
    def schema(self):
        return self.config.schema

    def inside(self, node):
        return self.selection.inside(node)

    def report(self, source, line, message):
        self.problems.setdefault(f"{self.selection.show(source)}:{line}: {message}")

    def nodes(self, folder=None):
        """Shown pages and folders in reading order, each with whether its text is built."""
        folder = folder or self.scanner.root
        yield folder, self.selection.selected(folder)
        for child in self.order.children(folder):
            if not self.selection.shows(child):
                continue
            if child.is_folder:
                yield from self.nodes(child)
            else:
                yield child, True

    def converter(self, node):
        return Converter(node, self.scanner, self.outdir, scope=self)

    def incoming(self, node):
        """Built pages linking to node, in reading order: (backlinks [(page, heading a link leads to)],
        backrefs [(page, ref to a definition in node)])."""
        if not self.options.backlinks:
            return [], []
        if self._backlinks is None:
            self._backlinks = {}, {}
            for source, body in self.nodes():
                if not body:
                    continue
                for target, heading, _, ref in self.links.of(source):
                    if target is source:
                        continue
                    if ref:
                        self._backlinks[1].setdefault(target, {}).setdefault((source, ref), (source, ref))
                        continue
                    heading = (heading or "").strip()
                    if heading and cebabize(heading) == cebabize(target.title):
                        heading = ""
                    entries = self._backlinks[0].setdefault(target, {})
                    entries.setdefault((source, cebabize(heading)), (source, heading))
        return tuple(list(found.get(node, {}).values()) for found in self._backlinks)

    def backlink_text(self, source, heading):
        return source.title + (self.SEP + heading if heading else "")

    def md_backlinks(self, node):
        escape = lambda text: re.sub(r"([\\\[\]])", r"\\\1", text)
        res = ""
        for label, found in zip(("Backlinks", "Backrefs"), self.incoming(node), strict=True):
            links = [f"[{escape(self.backlink_text(source, heading))}](#{source.anchor})" for source, heading in found]
            res += f"{label}: {', '.join(links)}\n\n" if links else ""
        return res

    def issues_of(self, node):
        """What check reports for built page, split: (lines of its text: [(message, warning)], the rest)
        the rest is of front matter and of the page as a whole."""
        issues = self.issues.get(os.path.realpath(node.file), []) if node.file else []
        if not issues:
            return {}, []
        try:
            _, front, _, start = read_parts(node.file)
        except ValueError:
            return {}, []  # not UTF-8: the build reports it
        text, rest = {}, []
        for line, message, warning in issues:
            if front and line < start or not front and line == 1 and message.startswith(self.PAGE_ISSUES):
                rest.append((line, message, warning))
            else:
                text.setdefault(line, []).append((message, warning))
        return text, rest

    PAGE_ISSUES = ("orphan page", "missing front matter key", "not listed in")

    def html_problems(self, node, text, rest):
        """What check reports for the page as folded line of messages unfolding into links to where they are."""
        issues = sorted([(line, m, w) for line, items in text.items() for m, w in items] + rest)
        if not issues:
            return ""
        links = []
        for line, message, warning in issues:
            href = f"problem-{node.anchor}-{line}" if line in text else node.anchor
            kind = "warning" if warning else "problem"
            links.append(f'<a class="{kind}" href="#{href}">{line}: {html.escape(message)}</a>')
        label = "Problems" if any(not w for _, _, w in issues) else "Warnings"
        return (
            f'<details class="problems"><summary><b>{label} ({len(issues)}):</b>'
            f"<span>{html.escape(', '.join(m for _, m, _ in issues))}</span></summary>"
            f"<div>{''.join(links)}</div></details>"
        )

    def path(self, node):
        return os.path.relpath(node.file, self.scanner.path).replace(os.sep, "/")

    def data(self, nodes):
        """What the page filters, counts and shows beside page titles by: front matter keys listing values
        in schema order, built pages by anchor with vault path, top level front matter in schema order with
        nested maps and lists of maps as such, words as stats counts them, tokens and what check reports,
        file name and folder path where its title and folders don't tell them, backlinks by anchor as anchors
        of linking pages, with headings links lead to, backrefs as such with the refs."""
        pages, backlinks, backrefs, refs = {}, {}, {}, {}
        for node, body in nodes:
            for res, found in zip((backlinks, backrefs), self.incoming(node), strict=True):
                links = [[source.anchor, heading] if heading else source.anchor for source, heading in found]
                if links:
                    res[node.anchor] = links
            if not body or node.file is None:
                continue
            _, front, text, _ = read_parts(node.file)
            path = self.path(node)
            meta = dict(self.schema.sort(front_matter_items(front), path))
            page = {"path": path, "meta": meta}
            nested = {key: value for key, value in front_matter_tree(front).items() if value != meta.get(key)}
            if nested:
                page["nested"] = nested
            _, rest = self.issues_of(node)
            if any(line > 1 for line, _, _ in rest):
                page["frontProblem"] = True
            page.update(
                {
                    "words": Stats.words(text),
                    "tokens": Stats.tokens(text),
                    "problems": len(self.issues.get(os.path.realpath(node.file), [])),
                }
            )
            page.update(self.named(node, path))
            pages[node.anchor] = page
            self.front_refs(front, refs)
        data = {"facets": list(self.schema.facets().items()), "pages": pages, "backlinks": backlinks}
        if backrefs:
            data["backrefs"] = backrefs
        if refs:
            data["refs"] = refs
        if not self.options.front_matter:
            data["frontMatter"] = False
        return json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")

    def front_refs(self, front, res):
        """Refs in front matter values with where they lead, the page links them as the text does:
        ref: [href, title, done], title and done of a definition the build shows, an external ref's url
        with the anchor of its definition after them if the build shows one."""
        refs = Refs.of(self.scanner)
        for _, ref in refs.front_refs(front):
            found = refs.resolve(ref)
            found = found if found is not None and self.inside(found.node) else None
            if refs.url(ref):
                res[ref] = [refs.url(ref), "", False] + ([f"#{found.anchor}"] if found else [])
            elif found:
                res[ref] = [f"#{found.anchor}", found.text, found.done]

    @staticmethod
    def named(node, path):
        """File name of the page unless its title is the name, folder path unless the folder titles
        above it are the names of the folders."""
        res = {}
        folder, name = os.path.split(path)
        if titleize(os.path.splitext(name)[0]) != node.title:
            res["file"] = name
        f = node if node.is_folder else node.folder
        while f and f.folder:
            if f.title != f.default_title:
                res["dir"] = folder + "/"
                break
            f = f.folder
        return res

    def html(self, title):
        nodes = list(self.nodes())
        content = "".join(f"<section>{self.html_node(node, body)}</section>\n" for node, body in nodes)
        return self.render(
            "uwiki.html",
            {
                "title": html.escape(title),
                "home": html.escape(title).replace("/", "/<wbr>"),  # a long title wraps after a slash
                "up": self.html_up(),
                "up_key": "<dt><kbd>u</kbd></dt><dd>up, where the logo leads</dd>" if self.options.up else "",
                "version": __version__,
                "built": datetime.now().astimezone().isoformat(timespec="seconds"),
                "source": self.html_source(),
                "logo": read_asset("logo.svg").strip(),
                "settings": html.escape(dumps(self.settings)) if self.settings else "",
                "config": self.html_config(),
                "content": content,
                "data": self.data(nodes),
                "assets": self.html_assets(),
                "icon": icon(),
                "style": read_asset("uwiki.css"),
                "script": read_asset("uwiki.js") + self.reload_script(),
            },
        )

    def html_assets(self):
        """Data URIs of images in the HTML, each once however many embeds show it, the page fills them in."""
        if not self.files.assets:
            return ""
        data = json.dumps(self.files.assets, separators=(",", ":")).replace("<", "\\u003c")
        return f'<script type="application/json" id="assets">{data}</script>'

    def html_node(self, node, body):
        """Page as converted, what check reports on it in its header, the page builds backlinks and
        front matter beside them from the data."""
        converter = self.converter(node)
        aside = ""
        if body:
            text, rest = self.issues_of(node)
            converter.problems = text
            aside = self.html_problems(node, text, rest)
        return converter.html(body, aside, self.options.source_lines)

    def html_up(self):
        """uWiki logo linking to the page --up gives, before the title; none without it."""
        if not self.options.up:
            return ""
        return (
            f'<a id="up" href="{html.escape(self.options.up)}" title="Up (u)" aria-label="Up">'
            f"{read_asset('mark.svg').strip()}</a>"
        )

    def html_source(self):
        """Where in git the pages are built from, for the help: ` from repo at commit on name branch`."""
        source = Source.of(self.scanner.path)
        if not source:
            return ""
        link = lambda url, text: (
            f'<a href="{html.escape(url)}" target="_blank" rel="noopener">{text}</a>' if url else text
        )
        res = f" from {link(source.url, html.escape(source.repo))} at" if source.repo else " from commit"
        res += f" {link(source.commit_url, f'<code>{html.escape(source.commit)}</code>')}"
        if source.branch:
            res += f" on {html.escape(source.branch)} branch"
        if source.dirty:
            res += ", with uncommitted changes"
        return res

    def html_config(self):
        """Vault config file as it is, for the config window of the help."""
        config = self.config
        if not config.path:
            return "<h2>Config</h2><p>none: no <code>uwiki.toml</code> nor <code>[tool.uwiki]</code> in <code>pyproject.toml</code></p>"
        shown = os.path.relpath(config.path, self.scanner.path).replace(os.sep, "/")
        return (
            f'<h2>{html.escape(shown)}</h2><pre><code class="language-toml">{html.escape(config.text())}</code></pre>'
        )

    def reload_script(self):
        if not (self.options.live_reload or self.options.live):
            return ""
        mode = "serve" if self.options.live_reload else "page"
        return read_asset("reload.js").replace("{build}", self.build_id).replace("{mode}", mode)

    def md(self):
        pages = "".join(self.converter(node).md(body) + self.md_backlinks(node) for node, body in self.nodes())
        return f"{GENERATED_MARKDOWN}\n\n{pages}"

    @staticmethod
    def render(name, vars):
        return re.sub(r"\{(\w+)\}", lambda m: vars.get(m[1], m[0]), read_asset(name))


class Build:
    """Build of given folders and files into one HTML and one markdown file, as `uwiki build` takes options.

    Output is a folder, written `<name>.html` and `<name>.md` in it, or a file name:
    without extension both are written, with `.html` or `.md` only one.
    The name is the given title, else the name argument, else of the one folder built or of the -o file.
    The title is the given one, else of the index page of the folder built, else the name.
    """

    KINDS = ("html", "md")

    def __init__(
        self, paths, output=None, title=None, html=False, md=False, include=(), exclude=(), options=None, name=None
    ):
        self.paths = list(paths)
        self.options = options or BuildOptions()
        self.include, self.exclude = list(include), list(exclude)
        self.filter = Filter(include, exclude)
        self.given_title = title
        self.outputs, self.name = self.targets(self.paths, output, title or name, html, md)
        self.title = title or self.name  # till scan reads the index page
        self.selection = None
        self.warnings = []
        self.build_id = ""
        self.files = None  # attachments of the last build
        self.remote = None

    @classmethod
    def targets(cls, paths, output, title, html, md):
        """Output files by kind and title, UsageError for options that do not go together."""
        if output is None:
            if len(paths) > 1:
                raise UsageError("-o is required for several paths")
            output = "."
        folder = os.path.isdir(output) or output.endswith(("/", os.sep))
        ext = "" if folder else os.path.splitext(output)[1].lower()
        ext = ext if ext[1:] in cls.KINDS else ""
        single = paths[0] if len(paths) == 1 and os.path.isdir(paths[0]) else None
        title = title or (Path(os.path.abspath(single)).name if single else None)
        if not folder:
            base = output[: len(output) - len(ext)]
            title = title or Path(base).name
            if title.lower() == "index" and Path(os.path.abspath(base)).parent.name:
                title = Path(os.path.abspath(base)).parent.name  # out/notes/index.html is notes
        if not title:
            raise UsageError("--title is required with an -o folder, unless one folder is built")
        if folder:
            base = os.path.join(output, title)
        if ext:
            if html and ext != ".html" or md and ext != ".md":
                raise UsageError(f"--html and --md do not go with -o {output}")
            kinds = [ext[1:]]
        else:
            kinds = [kind for kind, on in zip(cls.KINDS, (html, md), strict=True) if on] or list(cls.KINDS)
        return {kind: f"{base}.{kind}" for kind in kinds}, title

    def scan(self):
        try:
            self.selection = Selection(self.paths, self.filter)
        except ValueError as e:
            raise UsageError(str(e)) from e
        scanner = self.selection.scanner
        copies = self.copies_folder()
        if copies:  # copies of attachments are no attachments of the vault
            inside = lambda path: path.startswith(copies + os.sep)
            scanner.attachments = {
                name: kept
                for name, paths in scanner.attachments.items()
                if (kept := [p for p in paths if not inside(p)])
            }
        self.title = self.given_title or self.selection.index_title() or self.name
        scanner.root.default_title = self.title
        self.warnings = [os.path.join(self.selection.shown_root, w) for w in scanner.warnings]
        return self.selection

    def check(self, selection):
        """What check with the vault config reports for the built pages, by real path of page file."""
        options = CheckOptions.from_values(Config.load(selection.scanner.path).options("check", ()))
        checker = Checker(self.paths, self.include, self.exclude, options)
        try:
            checker.check()
        except (OSError, ValueError):
            return {}  # the build reports it
        return checker.issues

    def settings(self, selection):
        """Options the build runs with, config defaults and command line merged, paths from the vault root."""
        root = selection.scanner.path
        rel = lambda path: os.path.relpath(os.path.abspath(path), root).replace(os.sep, "/")
        return {
            "paths": [rel(p) for p in self.paths],
            "title": self.title,
            "include": self.include,
            "exclude": self.exclude,
            "backlinks": self.options.backlinks,
            "front-matter": self.options.front_matter,
            "attachments": self.options.files.mode,
        }

    def validate_outputs(self):
        """Refuses outputs sharing a file or replacing one not built by uwiki, a source page included,
        and copying attachments into a folder uwiki did not make."""
        options = self.options.files
        if options.copy and not self.options.attachment_base:
            file = self.outputs.get("html") or next(iter(self.outputs.values()))
            outdir = os.path.dirname(os.path.abspath(file))
            try:
                Attachments(outdir, outdir, folder_name(file), options).validate()
            except FilesError as e:
                raise UsageError(str(e)) from e
        targets = set()
        for kind, file in self.outputs.items():
            path = os.path.realpath(file)
            if path in targets:
                raise UsageError(f"build outputs point to the same file: {file}")
            targets.add(path)
            if os.path.exists(path):
                generated = is_generated_markdown if kind == "md" else is_built_html
                if not os.path.isfile(path) or not generated(path):
                    raise UsageError(f"build output would overwrite an existing file: {file}")

    def run(self):
        """Scans vault, renders and writes outputs; returns problems instead of writing if any."""
        self.validate_outputs()
        selection = self.scan()
        outdir = os.path.dirname(os.path.abspath(next(iter(self.outputs.values()))))
        build_id = str(time.time_ns())
        issues = self.check(selection) if "html" in self.outputs else {}
        files = self.attachments(selection, outdir)
        builder = Builder(selection, outdir, self.options, build_id, issues, self.settings(selection), files)
        texts = {kind: builder.html(self.title) if kind == "html" else builder.md() for kind in self.outputs}
        if builder.problems:
            return list(builder.problems)
        self.validate_outputs()  # again: a file may have taken an output's place while rendering
        try:
            files.write()  # before the pages pointing at the copies
        except FilesError as e:
            raise UsageError(str(e)) from e
        for kind, file in self.outputs.items():
            write_atomic(file, texts[kind])
        self.build_id = build_id
        self.files = files
        self.warnings += files.warnings
        return []

    def copies_folder(self):
        """Absolute path of the folder attachments are copied into, None when they are not copied."""
        if not self.options.files.copy or self.options.attachment_base:
            return None
        file = self.outputs.get("html") or next(iter(self.outputs.values()))
        return os.path.join(os.path.dirname(os.path.abspath(file)), folder_name(file))

    def attachments(self, selection, outdir):
        """Attachments of a build into outdir, copies beside the HTML, or the markdown if no HTML."""
        options = self.options.files
        remote = Remote(max_size=options.download_max) if options.download else None
        if remote is not None and self.remote is not None:
            remote.memo = self.remote.memo  # a watch asks each URL once per run
        self.remote = remote
        file = self.outputs.get("html") or next(iter(self.outputs.values()))
        return Attachments(
            selection.scanner.path, outdir, folder_name(file), options, self.options.attachment_base, remote
        )
