"""Attachments a build references and where its pages point at each: the vault file, a copy beside the HTML,
a data URI in it, a CDN or the URL serve gives; remote images downloaded into a cache to be one of these."""

import contextlib
import hashlib
import json
import os
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

from . import files

MODES = ("link", "copy", "embed")
EMBED_MAX = 1 << 20  # embed mode inlines images up to this size unless --embed-max says otherwise
DOWNLOAD_MAX = 20 << 20
DOWNLOAD_TTL = 24 * 3600  # a cached remote file is asked for again after this many seconds
MANIFEST = ".uwiki-files.json"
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
                os.makedirs(self.folder, exist_ok=True)
                tmp = os.path.join(self.folder, f".{name}.{os.getpid()}.tmp")
                with open(tmp, "wb") as f:
                    f.write(data)
                os.replace(tmp, os.path.join(self.folder, name))
                meta = {
                    "url": url,
                    "file": name,
                    "etag": r.headers.get("ETag", ""),
                    "modified": r.headers.get("Last-Modified", ""),
                }
                cached = os.path.join(self.folder, name)
        except urllib.error.HTTPError as e:
            if e.code == 304 and cached:
                pass
            else:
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
        if ext in files.TYPES or ext in files.VIDEO_EXTS or ext in files.AUDIO_EXTS or ext in files.PDF_EXTS:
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


class Attachments:
    """Attachments a build references, by absolute path, and the URL pages give each.

    `src(path)` registers a reference and tells where it points: under `base` when a server serves vault files,
    a path from the output to the vault file in link mode, into the folder of copies in copy mode or under
    `files_url` named by content hash; an image up to the embed limit as `asset:ID`, its data URI kept once
    in `assets`. `write()` copies what copy mode points at, updates the manifest and removes copies of files
    no longer referenced.
    """

    def __init__(self, root, outdir, folder="files", options=None, base="", remote=None):
        self.root = os.path.abspath(root)
        self.outdir = os.path.abspath(outdir)
        self.folder = folder
        self.options = options or FileOptions()
        self.base = base
        self.remote_cache = remote
        self.used = {}  # path: references
        self.copies = {}  # path: its copy's path in the folder
        self.assets = {}  # id: data URI
        self.asset_ids = {}  # path: id
        self.names = {}  # path outside the vault, as a downloaded one: its path among copies and served files
        self.urls = {}  # downloaded path: url
        self.warnings = []
        self._prepared = {}
        self._manifest = None

    # where pages point

    def src(self, path, image=False):
        """URL a page gives for the file at path, `asset:ID` for an image going into the HTML."""
        path = os.path.abspath(path)
        self.used[path] = self.used.get(path, 0) + 1
        if image and self.embeds(path):
            return "asset:" + self.asset(path)
        if self.base:
            return self.base + quote(self.rel(path))
        if not self.options.copy:
            return self.linked(path)
        dest = self.copy_of(path)
        if dest is None:
            return self.linked(path)
        if self.options.files_url:
            return self.options.files_url.rstrip("/") + "/" + quote(dest)
        return quote(f"{self.folder}/{dest}")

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

    def size(self, path):
        """Width and height of an image, from its header."""
        return files.image_size(path)

    def copy_of(self, path):
        """Path of the copy of path in the folder of copies, None for an SVG that cannot be made safe."""
        if path in self.copies:
            return self.copies[path]
        rel = self.rel(path)
        if Path(path).suffix.lower() == ".svg" and self.prepared(path) is None:
            self.warnings.append(f"{rel}: SVG that does not parse is not copied, linked as it is")
            return None
        dest = f"{self.digest(path)}/{Path(rel).name}" if self.options.files_url else rel
        self.copies[path] = dest
        return dest

    def prepared(self, path, copy=True):
        """Bytes of a file as published: without metadata if asked, an SVG copy sanitized; None when an SVG
        copy cannot be."""
        key = path, copy
        if key not in self._prepared:
            with open(path, "rb") as f:
                data = f.read()
            if self.options.strip_metadata:
                data = files.strip_metadata(path, data)
            if copy and Path(path).suffix.lower() == ".svg":
                data = files.sanitize_svg(data)
            self._prepared[key] = data
        return self._prepared[key]

    def digest(self, path):
        """Content hash naming the copy, kept in the manifest by size and mtime of the source."""
        entry = self.entry(path)
        old = self.manifest().get("hashes", {}).get(self.hash_key(path, entry))
        if old:
            return old
        return hashlib.sha256(self.prepared(path)).hexdigest()[:16]

    def hash_key(self, path, entry):
        return f"{self.rel(path)}:{entry['size']}:{entry['mtime']}:{entry['options']}"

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
        for path in self.used:
            if self.rel(path) == rel:
                return path
        return None

    # the folder of copies

    @property
    def folder_path(self):
        return os.path.join(self.outdir, self.folder)

    def manifest(self):
        """What the last build copied: {files: {copy: entry}, hashes: {...}}; {} if none."""
        if self._manifest is None:
            self._manifest = {}
            with contextlib.suppress(OSError, ValueError):
                with open(os.path.join(self.folder_path, MANIFEST), encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict) and data.get("generator") == "uwiki":
                    self._manifest = data
        return self._manifest

    def validate(self):
        """FilesError when the folder of copies is there but not one uwiki made, nor empty."""
        if not self.options.copy or self.base:
            return
        folder = self.folder_path
        if os.path.lexists(folder) and not os.path.isdir(folder):
            raise FilesError(f"build output would overwrite an existing file: {folder}")
        if os.path.isdir(folder) and os.listdir(folder) and not self.manifest():
            raise FilesError(f"build would copy attachments into a folder uwiki did not make: {folder}")

    def write(self):
        """Copies referenced files not copied yet or changed, removes copies of files no longer referenced,
        keeps files uwiki did not copy; writes the manifest."""
        if not self.options.copy or self.base:
            return
        self.validate()
        folder = self.folder_path
        old = self.manifest().get("files", {})
        new, hashes = {}, {}
        for path, dest in sorted(self.copies.items(), key=lambda item: item[1]):
            target = os.path.join(folder, *dest.split("/"))
            entry = self.entry(path)
            if self.options.files_url:
                hashes[self.hash_key(path, entry)] = dest.split("/")[0]
            if old.get(dest) == entry and os.path.isfile(target):
                new[dest] = entry
                continue
            if os.path.lexists(target) and dest not in old:
                self.warnings.append(f"{self.folder}/{dest}: file uwiki did not copy is kept, not replaced")
                continue
            write_bytes(target, self.prepared(path), entry["mtime"])
            new[dest] = entry
        for dest in set(old) - set(new):
            target = os.path.join(folder, *dest.split("/"))
            with contextlib.suppress(FileNotFoundError):
                os.unlink(target)
            prune(os.path.dirname(target), folder)
        manifest = os.path.join(folder, MANIFEST)
        if new:
            data = {"generator": "uwiki", "files": new}
            if hashes:
                data["hashes"] = hashes
            write_bytes(manifest, json.dumps(data, indent=1, sort_keys=True).encode())
        elif os.path.isdir(folder):
            with contextlib.suppress(FileNotFoundError):
                os.unlink(manifest)
            with contextlib.suppress(OSError):
                os.rmdir(folder)
        self._manifest = None

    def retire(self):
        """Removes every copy the manifest lists, the manifest and the folder when nothing else is left."""
        old = self.manifest().get("files", {})
        folder = self.folder_path
        for dest in old:
            target = os.path.join(folder, *dest.split("/"))
            with contextlib.suppress(FileNotFoundError):
                os.unlink(target)
            prune(os.path.dirname(target), folder)
        with contextlib.suppress(FileNotFoundError):
            os.unlink(os.path.join(folder, MANIFEST))
        with contextlib.suppress(OSError):
            os.rmdir(folder)


def write_bytes(file, data, mtime_ns=None):
    """Writes beside, then renames over the file, so a server never serves half of it; mtime as given."""
    folder, name = os.path.split(file)
    os.makedirs(folder, exist_ok=True)
    tmp = os.path.join(folder, f".{name}.{os.getpid()}.tmp")
    try:
        with open(tmp, "wb") as f:
            f.write(data)
        if mtime_ns is not None:
            os.utime(tmp, ns=(mtime_ns, mtime_ns))
        os.replace(tmp, file)
    except BaseException:
        with contextlib.suppress(OSError):
            os.remove(tmp)
        raise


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
