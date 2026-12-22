"""What uwiki reads from and does to attachment files, standard library only: kinds by extension,
image sizes from file headers, data URIs, SVG without scripts, JPEG and PNG without metadata, Git LFS pointers;
and files written whole or not at all."""

import base64
import contextlib
import functools
import os
import re
import struct
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import quote

VIDEO_EXTS = frozenset({".mp4", ".webm", ".ogv", ".mov", ".m4v"})
AUDIO_EXTS = frozenset({".mp3", ".wav", ".ogg", ".oga", ".m4a", ".flac", ".opus", ".aac"})
PDF_EXTS = frozenset({".pdf"})
TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".svg": "image/svg+xml",
    ".webp": "image/webp",
    ".bmp": "image/bmp",
    ".avif": "image/avif",
    ".ico": "image/x-icon",
}
IMAGE_EXTS = frozenset(TYPES)
LFS_POINTER = b"version https://git-lfs.github.com/spec/v1"


def kind(path):
    """image, video, audio, pdf or file, by extension."""
    ext = Path(path).suffix.lower()
    if ext in IMAGE_EXTS:
        return "image"
    if ext in VIDEO_EXTS:
        return "video"
    if ext in AUDIO_EXTS:
        return "audio"
    if ext in PDF_EXTS:
        return "pdf"
    return "file"


def is_lfs_pointer(path):
    """Whether the file is a Git LFS pointer standing in for the file it names."""
    try:
        with open(path, "rb") as f:
            return f.read(len(LFS_POINTER)) == LFS_POINTER
    except OSError:
        return False


@contextlib.contextmanager
def replacing(file, mtime_ns=None, mode=None):
    """Binary file to write the contents of file into: written beside, then renamed over it, so a reader never
    gets half of it; mtime and mode as given."""
    folder, name = os.path.split(file)
    os.makedirs(folder, exist_ok=True)
    tmp = os.path.join(folder, f".{name}.{os.getpid()}.tmp")
    try:
        with open(tmp, "wb") as f:
            yield f
        if mode is not None:
            os.chmod(tmp, mode)
        if mtime_ns is not None:
            os.utime(tmp, ns=(mtime_ns, mtime_ns))
        os.replace(tmp, file)
    except BaseException:
        with contextlib.suppress(OSError):
            os.remove(tmp)
        raise


def data_uri(path, data):
    """Data URI of file contents: SVG URL-encoded, as it stays about its own size, others base64."""
    ext = Path(path).suffix.lower()
    mime = TYPES.get(ext, "application/octet-stream")
    if ext == ".svg":
        text = data.decode("utf-8", "replace").strip()
        return f"data:{mime}," + quote(text, safe=" /=:.,-()_;!*'~@$&+")
    return f"data:{mime};base64," + base64.b64encode(data).decode("ascii")


# image sizes


def image_size(path, data=None):
    """Width and height of an image as a browser shows it, None when its header does not tell."""
    if data is not None:
        return header_size(path, data)
    st = os.stat(path)
    return file_size(path, st.st_size, st.st_mtime_ns)


@functools.lru_cache(maxsize=4096)
def file_size(path, size, mtime_ns):
    """Image size of a file, read once while it stays the same, as every pass of a build asks for it."""
    with open(path, "rb") as f:
        found = header_size(path, f.read(1 << 16))
        if found is None and size > 1 << 16:
            f.seek(0)
            found = header_size(path, f.read(1 << 20))
    return found


def header_size(path, data):
    """Image size the start of a file tells."""
    try:
        if data[:8] == b"\x89PNG\r\n\x1a\n" and data[12:16] == b"IHDR":
            return struct.unpack(">II", data[16:24])
        if data[:6] in (b"GIF87a", b"GIF89a"):
            return struct.unpack("<HH", data[6:10])
        if data[:2] == b"\xff\xd8":
            return jpeg_size(data)
        if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            return webp_size(data)
        if data[:2] == b"BM":
            w, h = struct.unpack("<ii", data[18:26])
            return w, abs(h)
        if Path(path).suffix.lower() == ".svg":
            return svg_size(data)
    except (struct.error, ValueError, IndexError):
        return None
    return None


def jpeg_size(data):
    """Size of the first frame, turned as its EXIF orientation turns it."""
    i, orientation = 2, 1
    while i + 4 <= len(data):
        if data[i] != 0xFF:
            return None
        marker = data[i + 1]
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            i += 2
            continue
        length = struct.unpack(">H", data[i + 2 : i + 4])[0]
        if marker == 0xE1 and data[i + 4 : i + 10] == b"Exif\0\0":
            orientation = exif_orientation(data[i + 10 : i + 2 + length]) or 1
        if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            h, w = struct.unpack(">HH", data[i + 5 : i + 9])
            return (h, w) if orientation >= 5 else (w, h)
        i += 2 + length
    return None


def exif_orientation(tiff):
    """Orientation tag of IFD0 of EXIF TIFF data, None if none."""
    if tiff[:2] not in (b"II", b"MM"):
        return None
    e = "<" if tiff[:2] == b"II" else ">"
    offset = struct.unpack(e + "I", tiff[4:8])[0]
    count = struct.unpack(e + "H", tiff[offset : offset + 2])[0]
    for n in range(count):
        at = offset + 2 + 12 * n
        tag, typ = struct.unpack(e + "HH", tiff[at : at + 4])
        if tag == 0x0112 and typ == 3:
            return struct.unpack(e + "H", tiff[at + 8 : at + 10])[0]
    return None


def webp_size(data):
    chunk = data[12:16]
    if chunk == b"VP8 ":
        w, h = struct.unpack("<HH", data[26:30])
        return w & 0x3FFF, h & 0x3FFF
    if chunk == b"VP8L":
        b = data[21:25]
        w = 1 + (((b[1] & 0x3F) << 8) | b[0])
        h = 1 + (((b[3] & 0xF) << 10) | (b[2] << 2) | ((b[1] & 0xC0) >> 6))
        return w, h
    if chunk == b"VP8X":
        w = 1 + int.from_bytes(data[24:27], "little")
        h = 1 + int.from_bytes(data[27:30], "little")
        return w, h
    return None


SVG_LENGTH = re.compile(r"\s*([\d.]+)\s*(px)?\s*$")


def svg_size(data):
    """Size an SVG gives in px or plain numbers, else its viewBox does."""
    m = re.search(rb"<svg\b[^>]*>", data[: 1 << 16])
    if not m:
        return None
    tag = m[0].decode("utf-8", "replace")
    attr = lambda name: (re.search(rf'\s{name}\s*=\s*["\']([^"\']*)["\']', tag) or [None, None])[1]
    width, height = attr("width"), attr("height")
    box = attr("viewBox")
    box = [float(n) for n in re.split(r"[\s,]+", box.strip())] if box else None
    num = lambda value: float(SVG_LENGTH.match(value)[1]) if value and SVG_LENGTH.match(value) else None
    w, h = num(width), num(height)
    if w and h:
        return round(w), round(h)
    if box and len(box) == 4 and box[2] > 0 and box[3] > 0:
        if w:
            return round(w), round(w * box[3] / box[2])
        if h:
            return round(h * box[2] / box[3]), round(h)
        return round(box[2]), round(box[3])
    return None


# safe copies


SVG_NS = "http://www.w3.org/2000/svg"
UNSAFE_TAGS = {"script", "foreignobject", "iframe", "embed", "object", "handler", "listener"}
URL_ATTRS = {"href", "from", "to", "values"}  # animations set href by the others
UNSAFE_URL = re.compile(r"^\s*(?:javascript|vbscript|data:text/html)", re.IGNORECASE)


def sanitize_svg(data):
    """SVG without scripts, event handlers, foreign objects and script links, as an SVG served on the wiki's
    own origin and opened by its URL runs its scripts there; None if it does not parse."""
    text = data.decode("utf-8", "replace")
    if "<!ENTITY" in text:
        return None  # entities can expand without end
    for prefix, uri in re.findall(r'xmlns:(\w+)=["\']([^"\']+)["\']', text):
        ET.register_namespace(prefix, uri)
    ET.register_namespace("", SVG_NS)
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        return None
    local = lambda name: name.rsplit("}", 1)[-1].lower()
    if local(root.tag) != "svg":
        return None

    def clean(el):
        for child in list(el):
            if local(child.tag) in UNSAFE_TAGS:
                el.remove(child)
            else:
                clean(child)
        for name in list(el.attrib):
            value = el.attrib[name]
            if local(name).startswith("on") or local(name) in URL_ATTRS and UNSAFE_URL.match(value):
                del el.attrib[name]

    clean(root)
    return ET.tostring(root, encoding="utf-8", xml_declaration=False)


PNG_TEXT = {b"tEXt", b"zTXt", b"iTXt", b"eXIf", b"tIME"}


def strip_metadata(path, data):
    """JPEG without EXIF, XMP, IPTC and comments, keeping its orientation; PNG without text, EXIF and time
    chunks; other files and ones that do not parse as they are."""
    try:
        if data[:2] == b"\xff\xd8":
            return strip_jpeg(data)
        if data[:8] == b"\x89PNG\r\n\x1a\n":
            return strip_png(data)
    except (struct.error, IndexError, ValueError):
        return data
    return data


def strip_jpeg(data):
    out = [data[:2]]
    i = 2
    orientation = None
    while i + 4 <= len(data):
        if data[i] != 0xFF:
            return data
        marker = data[i + 1]
        if marker == 0xDA:  # start of scan: image data till the end
            break
        length = struct.unpack(">H", data[i + 2 : i + 4])[0]
        segment = data[i : i + 2 + length]
        if marker == 0xE1:
            if segment[4:10] == b"Exif\0\0":
                orientation = exif_orientation(segment[10:]) or orientation
        elif not (0xE2 <= marker <= 0xEF or marker == 0xFE) or marker == 0xE2 and b"ICC_PROFILE" in segment[:20]:
            out.append(segment)  # APP13 IPTC, comments and other application data go; the color profile stays
        i += 2 + length
    if orientation and orientation != 1:
        out.insert(2 if len(out) > 1 and out[1][1] == 0xE0 else 1, orientation_segment(orientation))  # after JFIF
    out.append(data[i:])
    return b"".join(out)


def orientation_segment(orientation):
    """APP1 EXIF segment holding the orientation tag only."""
    tiff = b"MM\0\x2a" + struct.pack(">I", 8) + struct.pack(">H", 1)
    tiff += struct.pack(">HHIHH", 0x0112, 3, 1, orientation, 0) + struct.pack(">I", 0)
    body = b"Exif\0\0" + tiff
    return b"\xff\xe1" + struct.pack(">H", len(body) + 2) + body


def strip_png(data):
    out = [data[:8]]
    i = 8
    while i + 8 <= len(data):
        length = struct.unpack(">I", data[i : i + 4])[0]
        chunk = data[i + 4 : i + 8]
        end = i + 12 + length
        if chunk not in PNG_TEXT:
            out.append(data[i:end])
        i = end
        if chunk == b"IEND":
            break
    return b"".join(out)
