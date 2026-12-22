"""Attachments a build references and where its pages point at each: the vault file, a copy beside the HTML,
a data URI in it, a CDN or the URL serve gives; remote images downloaded into a cache to be one of these."""

import contextlib
import hashlib
import json
import os
import re
import shutil
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

from . import files
from .vault import COPIES_MANIFEST

MODES = ("link", "copy", "embed")
EMBED_MAX = 1 << 20  # embed mode inlines images up to this size unless --embed-max says otherwise
DOWNLOAD_MAX = 20 << 20
DOWNLOAD_TTL = 24 * 3600  # a cached remote file is asked for again after this many seconds
REMOTE = "_remote"  # folder of downloaded files among copies
SIZE = re.compile(r"\s*(\d+(?:\.\d+)?)\s*([kmg]?)(?:i?b)?\s*", re.IGNORECASE)


class FilesError(ValueError):
    """Attachment output that cannot be written as asked."""


def parse_size(value):
    """Bytes of a size as `300000`, `256k`, `1.5M`, `2GB`; ValueError for other text."""
    if isinstance(value, bool):
        raise TypeError(f"not a size: {value}")
    if isinstance(value, int):
        return value
    m = SIZE.fullmatch(str(value))
    if not m:
        raise ValueError(f"not a size: {value}, as 300000, 256k or 1.5M")
    return int(float(m[1]) * {"": 1, "k": 1 << 10, "m": 1 << 20, "g": 1 << 30}[m[2].lower()])


def show_size(n):
    for unit, size in (("G", 1 << 30), ("M", 1 << 20), ("k", 1 << 10)):
        if n >= size:
            return f"{n / size:.1f}".removesuffix(".0") + unit
    return f"{n}B"


@dataclass
class FileOptions:
    mode: str = "link"  # link, copy or embed
    embed_max: int | None = None  # images up to this size go into the HTML; None: EMBED_MAX in embed mode, else 0
    files_url: str = ""  # copies are named by content hash and linked under this URL, for a CDN
    strip_metadata: bool = False  # JPEG and PNG copies and data URIs without EXIF, XMP, IPTC and text chunks
    download: bool = False  # remote images are downloaded and taken as attachments
    download_max: int = DOWNLOAD_MAX

    @property
    def copy(self):
        return self.mode == "copy" or bool(self.files_url)

    @property
    def inline_max(self):
        if self.embed_max is not None:
            return self.embed_max
        return EMBED_MAX if self.mode == "embed" else 0

    def key(self):
        """What changes the bytes of a copy besides its source."""
        return "strip" if self.strip_metadata else ""


def folder_name(html_file):
    """Folder of copies beside the HTML: `files` for `index.html`, else `<name>_files`, as browsers save pages."""
    stem = Path(html_file).stem
    return "files" if stem.lower() == "index" else f"{stem}_files"


def cache_dir():
    base = os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache")
    return os.path.join(base, "uwiki", "remote")


class Remote:
    """Remote files downloaded into a cache keyed by URL, with ETag and Last-Modified to ask again with,
    asked again once a day; offline the cached copy is taken."""

    TIMEOUT = 15

    def __init__(self, folder=None, max_size=DOWNLOAD_MAX, ttl=DOWNLOAD_TTL):
        self.folder = folder or cache_dir()
        self.max_size = max_size
        self.ttl = ttl
        self.memo = {}  # url: (path or None, warning or "") within this process

    def key(self, url):
        return hashlib.sha256(url.encode()).hexdigest()[:32]

    def get(self, url):
        """Path of the cached file of url and a warning, None for the path when there is no copy."""
        if url not in self.memo:
            self.memo[url] = self.fetch(url)
        return self.memo[url]

    def fetch(self, url):
        key = self.key(url)
        meta_file = os.path.join(self.folder, key + ".json")
        meta = {}
        with contextlib.suppress(OSError, ValueError), open(meta_file, encoding="utf-8") as f:
            meta = json.load(f)
        cached = os.path.join(self.folder, meta["file"]) if meta.get("file") else None
        if cached and not os.path.isfile(cached):
            cached, meta = None, {}
        if cached and time.time() - meta.get("fetched", 0) < self.ttl:
            return cached, ""
        request = urllib.request.Request(url, headers={"User-Agent": "uwiki"})
        if cached and meta.get("etag"):
            request.add_header("If-None-Match", meta["etag"])
        if cached and meta.get("modified"):
            request.add_header("If-Modified-Since", meta["modified"])
        try:
            with urllib.request.urlopen(request, timeout=self.TIMEOUT) as r:
                data = r.read(self.max_size + 1)
                if len(data) > self.max_size:
                    return cached, f"download over {show_size(self.max_size)}, not taken: {url}"
                ext = self.extension(url, r.headers.get("Content-Type", ""))
                name = key + ext
                with files.replacing(os.path.join(self.folder, name)) as f:
                    f.write(data)
                meta = {
                    "url": url,
                    "file": name,
                    "etag": r.headers.get("ETag", ""),
                    "modified": r.headers.get("Last-Modified", ""),
                }
                cached = os.path.join(self.folder, name)
        except urllib.error.HTTPError as e:
            if e.code != 304 or not cached:
                return cached, f"download failed, {e.code}{', cached copy taken' if cached else ''}: {url}"
        except (OSError, ValueError) as e:
            reason = getattr(e, "reason", e)
            return cached, f"download failed, {reason}{', cached copy taken' if cached else ''}: {url}"
        meta["fetched"] = time.time()
        with contextlib.suppress(OSError), open(meta_file, "w", encoding="utf-8") as f:
            json.dump(meta, f)
        return cached, ""

    @staticmethod
    def extension(url, content_type):
        ext = Path(urlsplit(url).path).suffix.lower()
        if files.kind(urlsplit(url).path) != "file":
            return ext
        mime = content_type.split(";")[0].strip().lower()
        return next((e for e, t in files.TYPES.items() if t == mime and e != ".jpeg"), ext if len(ext) <= 6 else "")

    @staticmethod
    def name(url, path):
        """Readable name of a downloaded file: the last part of its URL path, else its cache name."""
        name = re.sub(r"[^\w.-]", "_", unquote(Path(urlsplit(url).path).name))[:80]
        ext = Path(path).suffix
        if not name:
            return Path(path).name
        return name if name.lower().endswith(ext.lower()) else name + ext


class Copies:
    """A folder of copies of attachments, with a manifest of the files uwiki put there: only these are its to
    replace and remove."""

    def __init__(self, folder):
        self.folder = os.path.abspath(folder)
        self._manifest = None

    @property
    def name(self):
        return os.path.basename(self.folder)

    def manifest(self):
        """What the last build copied: {files: {copy: entry}, hashes: {...}}; {} if none."""
        if self._manifest is None:
            self._manifest = {}
            with contextlib.suppress(OSError, ValueError):
                with open(os.path.join(self.folder, COPIES_MANIFEST), encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict) and data.get("generator") == "uwiki":
                    self._manifest = data
        return self._manifest

    def files(self):
        return self.manifest().get("files", {})

    def hashes(self):
        return self.manifest().get("hashes", {})

    def validate(self):
        """FilesError when the folder is there but not one uwiki made, nor empty."""
        folder = self.folder
        if os.path.lexists(folder) and not os.path.isdir(folder):
            raise FilesError(f"build output would overwrite an existing file: {folder}")
        if os.path.isdir(folder) and os.listdir(folder) and not self.manifest():
            raise FilesError(f"build would copy attachments into a folder uwiki did not make: {folder}")

    def sync(self, entries, write, hashes=None):
        """Makes the folder hold entries, {copy: entry}: `write(copy, target)` puts the ones not there yet or
        changed, copies not among them are removed, the folder too when nothing is left. Files uwiki did not
        copy are kept; returns the copies left out for one in their place."""
        old, new, kept = self.files(), {}, []
        for dest, entry in sorted(entries.items()):
            target = self.path(dest)
            if old.get(dest) != entry or not os.path.isfile(target):
                if os.path.lexists(target) and dest not in old:
                    kept.append(dest)
                    continue
                write(dest, target)
            new[dest] = entry
        for dest in set(old) - set(new):
            with contextlib.suppress(FileNotFoundError):
                os.unlink(self.path(dest))
            prune(os.path.dirname(self.path(dest)), self.folder)
        manifest = os.path.join(self.folder, COPIES_MANIFEST)
        self._manifest = None
        if new:
            data = {"generator": "uwiki", "files": new}
            if hashes:
                data["hashes"] = hashes
            with files.replacing(manifest) as f:
                f.write(json.dumps(data, indent=1, sort_keys=True).encode())
        else:
            with contextlib.suppress(FileNotFoundError):
                os.unlink(manifest)
            with contextlib.suppress(OSError):
                os.rmdir(self.folder)
        return kept

    def path(self, dest):
        return os.path.join(self.folder, *dest.split("/"))

    def retire(self):
        """Removes every copy, the manifest and the folder when nothing else is left."""
        self.sync({}, None)


class Attachments:
    """Attachments a build references, by absolute path, and the URL pages give each.

    `src(path)` registers a reference and tells where it points: under `base` when a server serves vault files,
    into the folder of `copies` or under `files_url` named by content hash, without copies a path from the
    output to the vault file; an image up to the embed limit as `asset:ID`, its data URI kept once in `assets`.
    `write()` brings the folder of copies up to date.
    """

    def __init__(self, root, outdir, options, copies=None, base="", remote=None):
        self.root = os.path.abspath(root)
        self.outdir = os.path.abspath(outdir)
        self.options = options
        self.copies = copies  # folder to copy into, None when files are linked or served
        self.base = base
        self.remote_cache = remote
        self.used = {}  # path among copies and served files: referenced file
        self.copied = {}  # path: its copy's path in the folder
        self.assets = {}  # id: data URI
        self.asset_ids = {}  # path: id
        self.names = {}  # path outside the vault, as a downloaded one: its path among copies and served files
        self.urls = {}  # downloaded path: url
        self.warnings = []
        self._prepared = {}

    # where pages point

    def src(self, path, image=False):
        """URL a page gives for the file at path, `asset:ID` for an image going into the HTML."""
        path = os.path.abspath(path)
        self.used[self.rel(path)] = path
        if image and self.embeds(path):
            return "asset:" + self.asset(path)
        if self.base:
            return self.base + quote(self.rel(path))
        dest = self.copy_of(path) if self.copies else None
        if dest is None:
            return self.linked(path)
        if self.options.files_url:
            return self.options.files_url.rstrip("/") + "/" + quote(dest)
        return quote(f"{self.copies.name}/{dest}")

    def linked(self, path):
        if path in self.urls:
            return self.urls[path]  # downloaded, but neither copied nor embedded: the remote URL stays
        return quote(os.path.relpath(path, self.outdir).replace(os.sep, "/"))

    def rel(self, path):
        """Path of a file among copies and served files: vault relative, `_remote/...` for downloaded ones."""
        if path in self.names:
            return self.names[path]
        return os.path.relpath(path, self.root).replace(os.sep, "/")

    def embeds(self, path):
        limit = self.options.inline_max
        if not limit or files.kind(path) != "image":
            return False
        try:
            return os.path.getsize(path) <= limit and self.prepared(path) is not None
        except OSError:
            return False

    def asset(self, path):
        if path not in self.asset_ids:
            id = str(len(self.asset_ids) + 1)
            self.asset_ids[path] = id
            self.assets[id] = files.data_uri(path, self.prepared(path, copy=False))
        return self.asset_ids[path]

    def copy_of(self, path):
        """Path of the copy of path in the folder of copies, None for an SVG that cannot be made safe."""
        if path in self.copied:
            return self.copied[path]
        rel = self.rel(path)
        if self.is_svg(path) and not self.was_copied(path) and self.prepared(path) is None:
            self.warnings.append(f"{rel}: SVG that does not parse is not copied, linked as it is")
            return None
        dest = f"{self.digest(path)}/{Path(rel).name}" if self.options.files_url else rel
        self.copied[path] = dest
        return dest

    @staticmethod
    def is_svg(path):
        return Path(path).suffix.lower() == ".svg"

    def was_copied(self, path):
        """Whether the last build copied the file as it is now, so an SVG is known to be safe to."""
        entry = self.entry(path)
        return self.copies.files().get(entry["source"]) == entry or self.hash_key(entry) in self.copies.hashes()

    def prepared(self, path, copy=True):
        """Bytes of a file as published: without metadata if asked, an SVG copy sanitized; None when an SVG
        copy cannot be."""
        key = path, copy
        if key not in self._prepared:
            with open(path, "rb") as f:
                data = f.read()
            if self.options.strip_metadata:
                data = files.strip_metadata(path, data)
            if copy and self.is_svg(path):
                data = files.sanitize_svg(data)
            self._prepared[key] = data
        return self._prepared[key]

    def copied_as_is(self, path):
        """Whether a copy has the bytes of the file, so it need not be read into memory."""
        return not self.options.strip_metadata and not self.is_svg(path)

    def digest(self, path):
        """Content hash naming the copy, kept in the manifest by size and mtime of the source."""
        old = self.copies.hashes().get(self.hash_key(self.entry(path)))
        if old:
            return old
        if self.copied_as_is(path):
            with open(path, "rb") as f:
                return hashlib.file_digest(f, "sha256").hexdigest()[:16]
        return hashlib.sha256(self.prepared(path)).hexdigest()[:16]

    @staticmethod
    def hash_key(entry):
        return f"{entry['source']}:{entry['size']}:{entry['mtime']}:{entry['options']}"

    def entry(self, path):
        st = os.stat(path)
        return {"source": self.rel(path), "size": st.st_size, "mtime": st.st_mtime_ns, "options": self.options.key()}

    # remote files

    def remote(self, url):
        """Downloaded copy of remote url, registered as an attachment, None when there is none."""
        if self.remote_cache is None:
            return None
        path, warning = self.remote_cache.get(url)
        if warning:
            self.warnings.append(warning)
        if path is None:
            return None
        path = os.path.abspath(path)
        if path not in self.names:
            self.names[path] = f"{REMOTE}/{Path(path).stem[:16]}/{Remote.name(url, path)}"
            self.urls[path] = url
        return path

    def served(self, rel):
        """File a server serves at a path under its base: a referenced attachment only."""
        return self.used.get(rel)

    def write(self):
        """Copies referenced files not copied yet or changed, removes copies of files no longer referenced."""
        if self.copies:
            sources = {dest: path for path, dest in self.copied.items()}
            entries = {dest: self.entry(path) for dest, path in sources.items()}
            hashes = {}
            if self.options.files_url:
                hashes = {self.hash_key(self.entry(path)): dest.split("/")[0] for path, dest in self.copied.items()}
            for dest in self.copies.sync(entries, lambda dest, target: self.copy(sources[dest], target), hashes):
                self.warnings.append(f"{self.copies.name}/{dest}: file uwiki did not copy is kept, not replaced")
        self._prepared.clear()  # a watch keeps the attachments of the last build

    def copy(self, path, target):
        with files.replacing(target, os.stat(path).st_mtime_ns) as f:
            if self.copied_as_is(path):
                with open(path, "rb") as source:
                    shutil.copyfileobj(source, f, 1 << 20)
            else:
                f.write(self.prepared(path))


def prune(folder, top):
    """Removes empty folders from folder up to top, top itself left."""
    top = os.path.abspath(top)
    folder = os.path.abspath(folder)
    while folder != top and folder.startswith(top + os.sep):
        try:
            os.rmdir(folder)
        except OSError:
            return
        folder = os.path.dirname(folder)
