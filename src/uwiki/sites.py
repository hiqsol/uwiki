"""Site of several vaults: `site.toml` lists them, each built into `<out>/<name>/index.html` with the files
it references in `<out>/<name>/files/`, the index into `<out>/index.html`, for a web server to serve at
`/<name>/` and `/`; `<out>/<name>.html` sends pages of the layout before to `/<name>/`."""

import contextlib
import html
import os
import re
import sys
import time
import tomllib
from dataclasses import dataclass, field

from .attachments import Attachments, folder_name
from .build import GENERATOR, Builder, UsageError, is_built_html, read_asset, write_atomic
from .config import ConfigError
from .watch import Watcher, Watchers, try_restart

FILE = "site.toml"
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
RESERVED = {"index"}  # index.html is the list of vaults
KEYS = {"title", "out", "build", "vaults"}
INDEX_ENTRY = re.compile(  # of this layout and the one before, a page per vault
    rf'^<li><a href="({NAME.pattern})/?">\1</a> <time data-page="\1(?:\.html|/)">not built yet</time></li>$',
    re.MULTILINE,
)
PAGE = "index.html"
MOVED = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
{generator}
<title>{name}</title>
<meta http-equiv="refresh" content="0; url={name}/">
<script>location.replace("{name}/" + location.search + location.hash)</script>
</head>
<body><p>Moved to <a href="{name}/">{name}/</a>.</p></body>
</html>
"""


@dataclass(eq=False)  # by identity, a key of builds
class Vault:
    name: str
    path: str  # absolute
    options: dict = field(default_factory=dict)  # build options as uwiki build takes them, site's [build] first


class Site:
    """Vaults of `site.toml`, built by the function given that makes a vault's `Build` and the option defaults
    its config gives: `(name, path, output, options) -> (Build, options)`."""

    def __init__(self, file, vaults, out, title, make_build):
        self.file = file
        self.root = os.path.dirname(file)
        self.vaults = vaults
        self.out = out
        self.title = title
        self.make_build = make_build

    @classmethod
    def load(cls, path, make_build):
        """Site of `site.toml` given or in the folder given, ConfigError for what is wrong with it."""
        file = os.path.abspath(os.path.join(path, FILE) if os.path.isdir(path) else path)
        try:
            with open(file, "rb") as f:
                data = tomllib.load(f)
        except FileNotFoundError:
            raise ConfigError(f"no {FILE} in {os.path.dirname(file) or '.'}") from None
        except (OSError, tomllib.TOMLDecodeError) as e:
            raise ConfigError(f"{file}: {e}") from None
        unknown = sorted(set(data) - KEYS)
        if unknown:
            raise ConfigError(f"{file}: unknown key {unknown[0]}, known: {', '.join(sorted(KEYS))}")
        root = os.path.dirname(file)
        build = data.get("build", {})
        vaults = data.get("vaults", {})
        for key, value in (("build", build), ("vaults", vaults)):
            if not isinstance(value, dict):
                raise ConfigError(f"{file}: {key} should be a table")
        title, out = data.get("title", "uwiki"), data.get("out", "pages")
        for key, value in (("title", title), ("out", out)):
            if not isinstance(value, str) or not value:
                raise ConfigError(f"{file}: {key} should be a string")
        res = []
        for name, value in vaults.items():
            if not NAME.fullmatch(name) or name.lower() in RESERVED:
                raise ConfigError(
                    f"{file}: bad vault name {name}: letters, digits, . _ - and not {', '.join(RESERVED)}"
                )
            options = dict(value) if isinstance(value, dict) else {"path": value}
            path = options.pop("path", None)
            if not isinstance(path, str) or not path:
                raise ConfigError(f"{file}: vault {name} should be a path or a table with path")
            res.append(Vault(name, cls.resolve(root, path), {**build, **options}))
        return cls(file, res, cls.resolve(root, out), title, make_build)

    @staticmethod
    def resolve(root, path):
        return os.path.normpath(os.path.join(root, os.path.expanduser(path)))

    def output(self, name):
        """Page of vault name, the index of vaults for index."""
        if name == "index":
            return os.path.join(self.out, PAGE)
        return os.path.join(self.out, name, PAGE)

    def moved(self, name):
        """Page of the layout before, now sending readers to the folder of the vault."""
        return os.path.join(self.out, f"{name}.html")

    def present(self):
        """Vaults whose folder is there, warning about the others."""
        for vault in self.vaults:
            if os.path.isdir(vault.path):
                yield vault
            else:
                print(f"warning: {vault.name}: no folder {vault.path}, skipped", file=sys.stderr, flush=True)

    def builds(self):
        """Build and option defaults of each vault whose folder is there, by vault; ConfigError or UsageError
        for wrong options."""
        res = {}
        for vault in self.present():
            try:
                res[vault] = self.make_build(vault.name, vault.path, self.output(vault.name), self.options(vault))
            except ConfigError as e:
                raise ConfigError(f"{self.file}: {e}") from None
        return res

    @staticmethod
    def options(vault):
        """Build options of a vault: attachments copied beside its page unless it says otherwise, a relative `up`
        from the site's root, as the page is a folder down."""
        options = {"attachments": "copy", **vault.options}
        up = options.get("up")
        if isinstance(up, str) and up and not re.match(r"^(?:[a-z][a-z0-9+.-]*:|/|#|\?)", up, re.IGNORECASE):
            options["up"] = "../" + up.removeprefix("./")
        return options

    def index(self):
        """HTML of the list of vaults; build times come from Last-Modified of each page, so they stay current."""
        items = "".join(
            f'<li><a href="{html.escape(v.name)}/">{html.escape(v.name)}</a> '
            f'<time data-page="{html.escape(v.name)}/">not built yet</time></li>\n'
            for v in self.vaults
        )
        return Builder.render(
            "site.html",
            {
                "title": html.escape(self.title),
                "logo": read_asset("logo.svg").strip(),
                "items": items,
            },
        )

    def publish_index(self):
        """Retire removed vault pages listed in the previous uwiki index, then replace it."""
        index = self.output("index")
        try:
            with open(index, encoding="utf-8", errors="replace") as f:
                previous = f.read()
        except FileNotFoundError:
            previous = ""
        names = {vault.name.casefold(): vault.name for vault in self.vaults}
        for name in set(INDEX_ENTRY.findall(previous)) - set(names.values()) - RESERVED:
            current = names.get(name.casefold())
            for file in (self.output(name), self.moved(name)):
                if self.retired(file, current and (self.output(current), self.moved(current))):
                    os.unlink(file)
            if not current:
                self.retire_files(name)
        for vault in self.vaults:
            self.write_moved(vault.name)
        write_atomic(index, self.index())

    def retire_files(self, name):
        """Copies the build of a removed vault made, and its folder when nothing else is left in it."""
        folder = os.path.join(self.out, name)
        if os.path.islink(folder) or not os.path.isdir(folder):
            return
        Attachments(folder, folder, folder_name(PAGE)).retire()
        with contextlib.suppress(OSError):
            os.rmdir(folder)

    def write_moved(self, name):
        """Page of the layout before sending to the vault's folder, in place of the vault page it was."""
        file = self.moved(name)
        if os.path.islink(file) or not os.path.isfile(file) or not is_built_html(file):
            return  # no page of the layout before, or not one uwiki built
        text = MOVED.format(generator=GENERATOR, name=html.escape(name))
        with open(file, encoding="utf-8", errors="replace") as f:
            if f.read() != text:
                write_atomic(file, text)

    def retired(self, file, current):
        """Whether file is a page uwiki built, and not one of current vault's, its name in another case."""
        try:
            if os.path.islink(file) or not os.path.isfile(file):
                return False
            for kept in current or ():
                if os.path.exists(kept) and os.path.samefile(file, kept):
                    return False
            return is_built_html(file)
        except FileNotFoundError:
            return False

    def build(self):
        """Builds every vault and the index; problems printed, warnings to stderr, exit code 1 if any."""
        builds = self.builds()
        self.publish_index()
        failed = len(builds) < len(self.vaults)  # a folder missing
        for vault, (build, _) in builds.items():
            problems = build.run()
            for warning in build.warnings:
                print(f"warning: {vault.name}: {warning}", file=sys.stderr)
            for problem in problems:
                print(problem)
            failed = failed or bool(problems)
        return int(failed)

    def watch(self, quiet=False):
        """Writes the index, builds every vault, then each again on its change; restarts on change of
        site.toml when it loads, as a vault added or removed changes the index and what to watch."""
        watchers = [
            Watcher(build, quiet=quiet, options=options, name=vault.name)
            for vault, (build, options) in self.builds().items()
        ]
        self.publish_index()

        def say(text, error=False):
            if error or not quiet:
                print(text, flush=True)

        def changed():
            try:
                Site.load(self.file, self.make_build).builds()
            except (ConfigError, UsageError) as e:
                say(f"error: {e}", error=True)
                say(f"{time.strftime('%H:%M:%S')} {FILE} fails to load, watching goes on as before")
                return
            try_restart(FILE, say)

        Watchers(watchers, [self.file], changed).run()
