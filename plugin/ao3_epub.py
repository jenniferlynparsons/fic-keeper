#!/usr/bin/env python3
"""
ao3_epub.py - turn an AO3 HTML download into an EPUB, with the creator's style
(work skin) included. It can also add a work skin to an existing AO3 EPUB.

Uses only the Python standard library. No Calibre needed.

HTML DOWNLOAD -> EPUB
  1. Download the work from AO3 as HTML.
  2. On the work page, turn creator's style ON, open View Source (Cmd+Opt+U),
     then Cmd+A and Cmd+C to copy all of it.
  3. Run:   python3 ao3_epub.py "My Fic.html"
     You get "My Fic.epub" next to the HTML file, ready for Calibre.

  Work with no creator's style:     python3 ao3_epub.py "My Fic.html" --no-skin
  Skin from a file:                 python3 ao3_epub.py "My Fic.html" --css skin.css
  Try to get the skin from AO3:     python3 ao3_epub.py "My Fic.html" --fetch

A ZIP THAT CALIBRE MADE FROM AN HTML DOWNLOAD
  python3 ao3_epub.py "My Fic.zip"    -> works the same as the .html file

EXISTING AO3 EPUB
  python3 ao3_epub.py "My Fic.epub"   -> writes "My Fic (styled).epub"

CHECK WHAT FILES NEED (changes nothing)
  python3 ao3_epub.py --check ~/"Calibre Library"/*/*/*.epub
  (--in-place overwrites the original instead)
"""


from __future__ import annotations

__license__ = "GPL v3"
__copyright__ = "2026, Jennifer Lyn Parsons"

import argparse
import html
import math
import os
import posixpath
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile

CSS_NAME = "workskin.css"
CSS_ID = "ao3-workskin-css"
MARKER = "/* Added by ao3_epub.py - AO3 creator's style */"
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/130.0 Safari/537.36"
)
AO3_WORK_RE = re.compile(
    r"https?://(?:www\.|secure\.)?(?:archiveofourown\.org|ao3\.org)/works/(\d+)", re.I
)


class SkinError(Exception):
    """A problem the user can fix. Printed without a traceback."""


# --------------------------------------------------------------------------
# 1. Get the CSS
# --------------------------------------------------------------------------

def looks_like_html(text: str) -> bool:
    return bool(re.search(r"<(?:!doctype|html|head|style)\b", text[:5000], re.I))


def extract_workskin_from_html(page: str) -> str:
    """Return the CSS from the <style> block(s) that contain #workskin."""
    blocks = re.findall(r"<style\b[^>]*>(.*?)</style>", page, re.I | re.S)
    skins = [b for b in blocks if "#workskin" in b]
    if not skins:
        raise SkinError(
            "No work skin found in that page source.\n"
            "  - Check that the work has a creator's style (AO3 shows a "
            "'Hide Creator's Style' button when it does).\n"
            "  - Check that creator's style is turned ON before you copy or save the page."
        )
    css = "\n\n".join(skins)
    # Strip HTML comment wrappers some old pages put inside <style>.
    css = re.sub(r"^\s*<!--|-->\s*$", "", css.strip())
    return html.unescape(css)


def css_from_text(text: str) -> str:
    """Accept raw CSS or HTML that contains the skin."""
    if looks_like_html(text):
        return extract_workskin_from_html(text)
    if "#workskin" not in text and "{" not in text:
        raise SkinError("That text does not look like CSS or an AO3 page source.")
    return text


def read_clipboard() -> str:
    commands = [
        ["pbpaste"],                                   # macOS
        ["wl-paste", "--no-newline"],                  # Linux, Wayland
        ["xclip", "-selection", "clipboard", "-o"],    # Linux, X11
        ["powershell", "-NoProfile", "-Command", "Get-Clipboard -Raw"],  # Windows
    ]
    for cmd in commands:
        if shutil.which(cmd[0]):
            result = subprocess.run(cmd, capture_output=True, text=True)
            if result.returncode == 0 and result.stdout.strip():
                return result.stdout
    raise SkinError(
        "The clipboard is empty or I can't read it.\n"
        "Copy the AO3 page source first, or use --css FILE or --fetch."
    )


def find_work_url(epub_path: str) -> str | None:
    """AO3 EPUBs name the work URL in the metadata and in the preface page."""
    with zipfile.ZipFile(epub_path) as zf:
        names = sorted(
            zf.namelist(),
            key=lambda n: (not n.endswith(".opf"), n),  # check the OPF first
        )
        for name in names:
            if not re.search(r"\.(opf|x?html?|ncx)$", name, re.I):
                continue
            text = zf.read(name).decode("utf-8", errors="replace")
            m = AO3_WORK_RE.search(text)
            if m:
                return f"https://archiveofourown.org/works/{m.group(1)}"
    return None


def fetch_page(url: str) -> str:
    m = AO3_WORK_RE.search(url)
    if not m:
        raise SkinError(f"That is not an AO3 work URL: {url}")
    url = f"https://archiveofourown.org/works/{m.group(1)}?view_adult=true"
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml",
            "Accept-Language": "en-US,en;q=0.9",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            page = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        if e.code in (429, 503, 525):
            raise SkinError(
                f"AO3 is throttling or blocking the request (HTTP {e.code}).\n"
                "Wait a few minutes, or copy the page source and run without --fetch."
            )
        raise SkinError(f"AO3 returned HTTP {e.code} for {url}")
    except urllib.error.URLError as e:
        raise SkinError(f"Could not reach AO3: {e.reason}")

    if "only available to registered users" in page or 'id="new_user_session"' in page:
        raise SkinError(
            "This work is locked to logged-in users, so --fetch can't see it.\n"
            "Copy the page source from your browser and run without --fetch."
        )
    if "Retry later" in page and "#workskin" not in page:
        raise SkinError("AO3 said 'Retry later' (rate limit). Wait a few minutes and try again.")
    return page


# --------------------------------------------------------------------------
# 2. Clean the CSS
# --------------------------------------------------------------------------

def clean_css(css: str) -> str:
    """Remove the #workskin scoping so the rules apply inside the EPUB."""
    # Remove /* comments */ first so they can't confuse the selector edits.
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    # "#workskin .foo" / "#workskin p" -> ".foo" / "p" (descendant selector)
    css = re.sub(r"#workskin\s+(?=[^\s{,>+~])", "", css)
    # Anything left ("#workskin {", "#workskin > p", "#workskin, ...") -> body
    css = re.sub(r"#workskin(?![\w-])", "body", css)
    return beautify(css)


def beautify(css: str) -> str:
    """Simple formatter, so the file is readable in Calibre's editor."""
    css = re.sub(r"\s+", " ", css).strip()
    out, depth, i = [], 0, 0
    buf = ""
    in_str = None
    parens = 0
    while i < len(css):
        ch = css[i]
        if in_str:
            buf += ch
            if ch == in_str and css[i - 1] != "\\":
                in_str = None
        elif ch in "\"'":
            in_str = ch
            buf += ch
        elif ch in "()":
            parens += 1 if ch == "(" else -1
            buf += ch
        elif parens > 0:
            buf += ch  # inside url(...) etc.: keep as-is
        elif ch == "{":
            out.append("  " * depth + buf.strip() + " {")
            buf, depth = "", depth + 1
        elif ch == ";":
            out.append("  " * depth + buf.strip() + ";")
            buf = ""
        elif ch == "}":
            if buf.strip():
                out.append("  " * depth + buf.strip() + ";")
            buf, depth = "", max(depth - 1, 0)
            out.append("  " * depth + "}")
            if depth == 0:
                out.append("")
        else:
            buf += ch
        i += 1
    if buf.strip():
        out.append(buf.strip())
    return "\n".join(out).strip() + "\n"


# --------------------------------------------------------------------------
# 3 + 4. Put the CSS in the EPUB and link it from each chapter
# --------------------------------------------------------------------------

def find_opf(zf: zipfile.ZipFile) -> str:
    container = zf.read("META-INF/container.xml").decode("utf-8")
    m = re.search(r'full-path\s*=\s*"([^"]+)"', container)
    if not m:
        raise SkinError("This EPUB has no OPF file listed in META-INF/container.xml.")
    return m.group(1)


def xhtml_items(opf: str, opf_dir: str) -> list[str]:
    """Paths (inside the zip) of every XHTML file in the manifest."""
    paths = []
    for item in re.findall(r"<item\b[^>]*>", opf, re.I):
        mt = re.search(r'media-type\s*=\s*"([^"]+)"', item)
        href = re.search(r'href\s*=\s*"([^"]+)"', item)
        if mt and href and mt.group(1) in ("application/xhtml+xml", "text/html"):
            rel = urllib.parse.unquote(href.group(1))
            paths.append(posixpath.normpath(posixpath.join(opf_dir, rel)))
    return paths


def add_to_manifest(opf: str, extra_items=()) -> str:
    items = [] if CSS_ID in opf else [  # the CSS item may be there from an earlier run
        f'<item id="{CSS_ID}" href="{CSS_NAME}" media-type="text/css"/>']
    items += [i for i in extra_items if i not in opf]
    if not items:
        return opf
    block = "".join(f"    {i}\n" for i in items) + "  "
    new_opf, n = re.subn(r"</manifest>", lambda m: block + "</manifest>", opf, count=1, flags=re.I)
    if n == 0:
        raise SkinError("Could not find the <manifest> in the OPF file.")
    return new_opf


def add_items_only(opf: str, items) -> str:
    items = [i for i in items if i not in opf]
    if not items:
        return opf
    block = "".join(f"    {i}\n" for i in items) + "  "
    return re.sub(r"</manifest>", lambda m: block + "</manifest>", opf, count=1, flags=re.I)


def link_stylesheet(doc: str, href: str) -> tuple[str, bool]:
    if CSS_NAME in doc and re.search(rf'href="[^"]*{re.escape(CSS_NAME)}"', doc):
        return doc, False  # already linked
    tag = f'<link href="{href}" type="text/css" rel="stylesheet"/>'
    # Put it last in <head>, so it wins over AO3's own stylesheet.
    new_doc, n = re.subn(r"</head>", f"  {tag}\n</head>", doc, count=1, flags=re.I)
    return new_doc, n > 0


# --------------------------------------------------------------------------
# Images: download them (or read them from the ZIP) and pack them in the EPUB
# --------------------------------------------------------------------------

import socket
from concurrent.futures import ThreadPoolExecutor

IMAGE_DIR = "ao3_images"
MAX_IMAGE_BYTES = 25 * 1024 * 1024
IMAGE_EXT = {"image/jpeg": ".jpg", "image/png": ".png", "image/gif": ".gif",
             "image/svg+xml": ".svg", "image/webp": ".webp"}
CSS_URL_RE = re.compile(r"""url\(\s*(['"]?)([^'")]+?)\1\s*\)""", re.I)
IMG_TAG_RE = re.compile(r"<img\b[^>]*>", re.I)
SRC_ATTR_RE = re.compile(r"""\bsrc\s*=\s*(["'])(.*?)\1""", re.I | re.S)
ALT_ATTR_RE = re.compile(r"""\balt\s*=\s*(["'])(.*?)\1""", re.I | re.S)
SRCSET_ATTR_RE = re.compile(r"""\s+srcset\s*=\s*(["']).*?\1""", re.I | re.S)


def sniff_image(data):
    """Trust the bytes, not the server: expired links often return a web page."""
    if not data:
        return None
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    head = data[:1000].lstrip().lower()
    if head.startswith(b"<svg") or (head.startswith(b"<?xml") and b"<svg" in head):
        return "image/svg+xml"
    return None


def describe_error(e):
    if isinstance(e, urllib.error.HTTPError):
        return {403: "the image host refused the download (HTTP 403)",
                404: "the image is gone (HTTP 404)",
                410: "the image is gone (HTTP 410)"}.get(e.code, f"HTTP {e.code}")
    if isinstance(e, urllib.error.URLError):
        if isinstance(e.reason, (socket.timeout, TimeoutError)):
            return "the download timed out"
        return f"could not reach the image host ({e.reason})"
    if isinstance(e, (socket.timeout, TimeoutError)):
        return "the download timed out"
    return str(e)


def download_image(url):
    req = urllib.request.Request(url, headers={
        "User-Agent": USER_AGENT,
        "Accept": "image/avif,image/webp,image/*,*/*;q=0.5",
        # Same as a browser showing the work on AO3; some hosts block hotlinks without it.
        "Referer": "https://archiveofourown.org/",
    })
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = resp.read(MAX_IMAGE_BYTES + 1)
    if len(data) > MAX_IMAGE_BYTES:
        raise ValueError("the image is larger than 25 MB")
    media_type = sniff_image(data)
    if not media_type:
        raise ValueError("the link does not give an image (it may be expired or a web page)")
    return data, media_type


def local_reader_for_dir(base_dir):
    """Read images saved next to an HTML file (for example a "Fic_files" folder)."""
    base_dir = os.path.abspath(base_dir)

    def read(src):
        rel = urllib.parse.unquote(src.split("#")[0].split("?")[0])
        if rel.lower().startswith("file:"):
            rel = urllib.parse.urlparse(rel).path
        path = os.path.abspath(os.path.join(base_dir, rel))
        if os.path.commonpath([base_dir, path]) != base_dir or not os.path.isfile(path):
            return None
        with open(path, "rb") as f:
            return f.read(MAX_IMAGE_BYTES + 1)
    return read


def local_reader_for_zip(zip_path, inner_name):
    """Read images that calibre packed into the ZIP with the HTML file."""
    base = posixpath.dirname(inner_name)

    def read(src):
        rel = urllib.parse.unquote(src.split("#")[0].split("?")[0])
        name = posixpath.normpath(posixpath.join(base, rel))
        with zipfile.ZipFile(zip_path) as z:
            try:
                return z.read(name)
            except KeyError:
                return None
    return read


class ImageStore:
    """The images for one EPUB, keyed by the src/url text that points at them."""

    def __init__(self, local_reader=None, download=True, existing=None):
        self.local_reader = local_reader
        self.download = download
        self.files = {}    # key -> (file name, bytes, media type)
        self.failed = {}   # key -> reason
        self.existing = set()  # files already in the EPUB from an earlier run
        self.taken = set()
        self._n = 0
        for name, data in (existing or {}).items():
            media_type = sniff_image(data)
            self.taken.add(name)
            if media_type:
                self.files[f"existing:{name}"] = (name, data, media_type)
                self.existing.add(name)

    @staticmethod
    def key(src):
        src = html.unescape((src or "").strip())
        return "https:" + src if src.startswith("//") else src

    @staticmethod
    def is_remote(key):
        return bool(re.match(r"https?://", key, re.I))

    def wanted(self, src):
        k = self.key(src)
        return bool(k) and not k.lower().startswith(("data:", "#", "about:"))

    def fetch_all(self, srcs, remote_only=False):
        keys = [self.key(s) for s in srcs if self.wanted(s)]
        keys = [k for k in dict.fromkeys(keys) if k not in self.files and k not in self.failed]
        remote = [k for k in keys if self.is_remote(k)]
        local = [] if remote_only else [k for k in keys if not self.is_remote(k)]
        for k in local:
            data = self.local_reader(k) if self.local_reader else None
            media_type = sniff_image(data)
            if media_type:
                self._add(k, data, media_type)
            else:
                self.failed[k] = "not found in the download" if data is None else "not an image"
        if not self.download or not remote:
            return
        with ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(self._try_download, remote))
        for k, (data, media_type, err) in zip(remote, results):
            if err:
                self.failed[k] = err
            else:
                self._add(k, data, media_type)

    @staticmethod
    def _try_download(url):
        try:
            data, media_type = download_image(url)
            return data, media_type, None
        except Exception as e:  # report every failure; never stop the build
            return None, None, describe_error(e)

    def _add(self, key, data, media_type):
        for name, d, m in self.files.values():
            if d == data:  # the same picture under another URL
                self.files[key] = (name, d, m)
                return
        while True:
            self._n += 1
            name = f"img{self._n:03d}{IMAGE_EXT[media_type]}"
            if name not in self.taken:
                break
        self.taken.add(name)
        self.files[key] = (name, data, media_type)

    def name_for(self, src):
        hit = self.files.get(self.key(src))
        return hit[0] if hit else None

    def has_failed(self, src):
        return self.key(src) in self.failed

    def unique_files(self):
        """New files only: files from an earlier run are already in the EPUB."""
        seen = {}
        for name, data, media_type in self.files.values():
            if name not in self.existing:
                seen.setdefault(name, (data, media_type))
        return [(n, d, m) for n, (d, m) in seen.items()]

    def manifest_items(self, href_prefix):
        return [f'<item id="ao3img-{n.replace(".", "-")}" href="{href_prefix}{n}" '
                f'media-type="{m}"/>' for n, _, m in self.unique_files()]

    def write_to(self, zf, folder):
        for name, data, media_type in self.unique_files():
            kind = zipfile.ZIP_DEFLATED if media_type == "image/svg+xml" else zipfile.ZIP_STORED
            zf.writestr(f"{folder}/{name}" if folder else name, data, compress_type=kind)

    def rewrite_css(self, css, prefix):
        def sub(m):
            name = self.name_for(m.group(2))
            return f'url("{prefix}{name}")' if name else m.group(0)
        return CSS_URL_RE.sub(sub, css)

    def report(self):
        return {"images_embedded": len(self.unique_files()),
                "images_failed": dict(self.failed)}


# --------------------------------------------------------------------------
# Emoji -> small images (Kobo and many e-readers have no emoji font)
# --------------------------------------------------------------------------

TWEMOJI_VERSION = "17.0.2"
TWEMOJI_BASE = os.environ.get(
    "AO3_EPUB_EMOJI_BASE",
    f"https://cdn.jsdelivr.net/gh/jdecked/twemoji@{TWEMOJI_VERSION}/assets/72x72/")
EMOJI_CACHE = os.environ.get(
    "AO3_EPUB_EMOJI_CACHE",
    os.path.join(os.path.expanduser("~"), ".cache", "ao3_epub", f"twemoji-{TWEMOJI_VERSION}"))
EMOJI_DIR = f"{IMAGE_DIR}/emoji"
EMOJI_STYLE = "height:1em;width:auto;vertical-align:-0.15em;margin:0 0.05em;"

_PICT = ("©®‼⁉™ℹ↔-↙↩↪⌚⌛⌨"
         "⎈⏏⏩-⏳⏸-⏺Ⓜ▪▫▶◀◻-◾"
         "☀-➿⤴⤵⬅-⬇⬛⬜⭐⭕〰〽㊗"
         "㊙\U0001f000-\U0001f1e5\U0001f200-\U0001f3fa\U0001f400-\U0001faff"
         "\U0001fc00-\U0001fffd")
_ELEMENT = ("(?:[\U0001f1e6-\U0001f1ff]{2}"                      # flags
            "|[#*0-9]️?⃣"                              # keycaps
            f"|[{_PICT}](?:️|[\U0001f3fb-\U0001f3ff])?"     # emoji + style/skin tone
            "(?:[\U000e0020-\U000e007e]+\U000e007f)?)")          # tag flags (England...)
EMOJI_RE = re.compile(f"{_ELEMENT}(?:‍{_ELEMENT})*")
# Symbols in the range above that show as emoji even without U+FE0F.
# Other symbols there (like ▼ or ✓) are left as text: e-reader fonts usually have them.
EMOJI_BY_DEFAULT = set("⌚⌛⏩⏪⏫⏬⏰⏳◽◾☔☕♈♉♊♋♌♍♎♏♐♑♒♓♿⚓⚡⚪⚫⚽⚾⛄⛅⛎⛔⛪⛲⛳⛵⛺⛽"
                       "✅✊✋✨❌❎❓❔❕❗➕➖➗➰➿⬛⬜⭐⭕❤")
_NUM_ENTITY_RE = re.compile(r"&#(?:x([0-9a-fA-F]+)|([0-9]+));")
_SKIP_TEXT_IN = ("style", "script", "title")


def is_emoji(seq):
    if any(c in seq for c in "‍️⃣") or ord(seq[0]) >= 0x1F000:
        return True
    return seq[0] in EMOJI_BY_DEFAULT or any(0x1F3FB <= ord(c) <= 0x1F3FF for c in seq)


def twemoji_names(seq):
    """Twemoji file names to try. Twemoji drops U+FE0F unless the emoji has a ZWJ."""
    cps = [f"{ord(c):x}" for c in seq]
    stripped = [c for c in cps if c != "fe0f"]
    rule = cps if "200d" in cps else stripped
    names = []
    for cand in (rule, stripped, cps):
        name = "-".join(cand)
        if name not in names:
            names.append(name)
    return names


class EmojiStore:
    """Finds emoji, gets a Twemoji PNG for each (cache first), and swaps them in."""

    def __init__(self, enabled=True, existing=()):
        self.enabled = enabled
        self.found = {}       # emoji text -> (file name, bytes)
        self.missing = set()  # emoji with no image (kept as text)
        self.existing = set(existing)  # files already in the EPUB
        self.used = {}        # file name -> bytes, for files the book now uses
        self.replaced = 0
        self._offline = False

    @staticmethod
    def _text_parts(doc):
        """Yield (index, text) for text between tags in <body>, skipping <style> etc."""
        start = doc.find("<body")
        parts = re.split(r"(<[^>]+>)", doc[start:] if start >= 0 else doc)
        skip = None
        for i, part in enumerate(parts):
            if part.startswith("<"):
                m = re.match(r"<(/?)([a-zA-Z]+)", part)
                if m and m.group(2).lower() in _SKIP_TEXT_IN:
                    skip = None if m.group(1) else m.group(2).lower()
                continue
            if skip is None:
                yield i, part
        return

    @staticmethod
    def _decode_entities(text):
        def sub(m):
            cp = int(m.group(1), 16) if m.group(1) else int(m.group(2))
            return chr(cp) if cp >= 0x2000 and cp != 0xFEFF else m.group(0)
        return _NUM_ENTITY_RE.sub(sub, text)

    def scan(self, docs):
        if not self.enabled:
            return
        wanted = set()
        for doc in docs:
            for _, text in self._text_parts(doc):
                for m in EMOJI_RE.finditer(self._decode_entities(text)):
                    if is_emoji(m.group(0)):
                        wanted.add(m.group(0))
        todo = [e for e in wanted if e not in self.found and e not in self.missing]
        with ThreadPoolExecutor(max_workers=6) as pool:
            for seq, hit in zip(todo, pool.map(self._load, todo)):
                if hit:
                    self.found[seq] = hit
                else:
                    self.missing.add(seq)

    def _load(self, seq):
        names = twemoji_names(seq)
        for name in names:  # 1. the cache on this computer
            path = os.path.join(EMOJI_CACHE, name + ".png")
            if os.path.isfile(path):
                with open(path, "rb") as f:
                    data = f.read()
                if sniff_image(data) == "image/png":
                    return name + ".png", data
        for name in names:  # 2. download, then cache
            if self._offline:
                return None
            try:
                data, media_type = download_image(TWEMOJI_BASE + name + ".png")
            except urllib.error.HTTPError as e:
                if e.code == 404:
                    continue  # try the next spelling
                return None
            except (urllib.error.URLError, socket.timeout, TimeoutError):
                self._offline = True  # stop trying for the rest of this book
                return None
            except Exception:
                return None
            if media_type != "image/png":
                return None
            try:
                os.makedirs(EMOJI_CACHE, exist_ok=True)
                with open(os.path.join(EMOJI_CACHE, name + ".png"), "wb") as f:
                    f.write(data)
            except OSError:
                pass  # no cache this time; the book still gets the image
            return name + ".png", data
        return None

    def replace(self, doc, prefix):
        """Swap emoji for <img> tags in one XHTML document."""
        if not self.enabled or not self.found:
            return doc
        start = max(doc.find("<body"), 0)
        head, body = doc[:start], doc[start:]
        parts = re.split(r"(<[^>]+>)", body)

        def sub(m):
            seq = m.group(0)
            hit = self.found.get(seq) if is_emoji(seq) else None
            if not hit:
                return escape(seq)
            name, data = hit
            self.used[name] = data
            self.replaced += 1
            return (f'<img class="ao3-emoji" src="{prefix}{name}" alt={quoteattr(seq)} '
                    f'style="{EMOJI_STYLE}"/>')

        for i, text in self._text_parts(body):
            decoded = self._decode_entities(text)
            if EMOJI_RE.search(decoded):
                # Re-escape only what we touch: the text was escaped XML already.
                pieces, last = [], 0
                for m in EMOJI_RE.finditer(decoded):
                    pieces.append(decoded[last:m.start()])
                    pieces.append(sub(m))
                    last = m.end()
                pieces.append(decoded[last:])
                parts[i] = "".join(pieces)
        return head + "".join(parts)

    def manifest_items(self, href_prefix):
        return [f'<item id="ao3emoji-{n[:-4]}" href="{href_prefix}{n}" media-type="image/png"/>'
                for n in sorted(self.used) if n not in self.existing]

    def write_to(self, zf, folder):
        for name, data in sorted(self.used.items()):
            if name not in self.existing:
                zf.writestr(f"{folder}/{name}" if folder else name, data,
                            compress_type=zipfile.ZIP_STORED)

    def report(self):
        return {"emoji_replaced": self.replaced, "emoji_kinds": len(self.used),
                "emoji_missing": sorted(self.missing)}


def apply_skin(epub_in: str, epub_out: str, css: str, download_images: bool = True,
               emoji: bool = True) -> dict:
    with zipfile.ZipFile(epub_in) as zf:
        opf_path = find_opf(zf)
        opf_dir = posixpath.dirname(opf_path)
        css_path = posixpath.join(opf_dir, CSS_NAME) if opf_dir else CSS_NAME
        opf = zf.read(opf_path).decode("utf-8")
        chapters = set(xhtml_items(opf, opf_dir))
        img_dir = posixpath.join(opf_dir, IMAGE_DIR) if opf_dir else IMAGE_DIR
        emoji_dir = posixpath.join(opf_dir, EMOJI_DIR) if opf_dir else EMOJI_DIR
        existing = {n[len(img_dir) + 1:]: zf.read(n) for n in zf.namelist()
                    if n.startswith(img_dir + "/") and "/" not in n[len(img_dir) + 1:]}
        images = ImageStore(download=download_images, existing=existing)
        emojis = EmojiStore(enabled=emoji, existing={
            posixpath.basename(n) for n in zf.namelist() if n.startswith(emoji_dir + "/")})
        docs = {n: zf.read(n).decode("utf-8") for n in chapters if n in zf.namelist()}
        srcs = [m.group(2) for d in docs.values() for t in IMG_TAG_RE.findall(d)
                for m in [SRC_ATTR_RE.search(t)] if m]
        if css is not None:
            srcs += [m.group(2) for m in CSS_URL_RE.finditer(css)]
        images.fetch_all(srcs, remote_only=True)  # local images are already inside
        emojis.scan(docs.values())
        if css is not None:
            css = images.rewrite_css(
                css, posixpath.relpath(img_dir, posixpath.dirname(css_path) or ".") + "/")

        linked, already, skipped = 0, 0, []
        for name in sorted(docs):
            here = posixpath.dirname(name) or "."
            doc = embed_images_in_text(docs[name], images, posixpath.relpath(img_dir, here) + "/")
            doc = emojis.replace(doc, posixpath.relpath(emoji_dir, here) + "/")
            if css is None:
                docs[name] = doc
                continue
            doc, did = link_stylesheet(doc, posixpath.relpath(css_path, here))
            if did:
                linked += 1
            elif CSS_NAME in doc:
                already += 1
            else:
                skipped.append(name)
            docs[name] = doc
        extra = images.manifest_items(f"{IMAGE_DIR}/") + emojis.manifest_items(f"{EMOJI_DIR}/")
        new_opf = add_to_manifest(opf, extra) if css is not None else add_items_only(opf, extra)

        tmp_fd, tmp_path = tempfile.mkstemp(suffix=".epub", dir=os.path.dirname(os.path.abspath(epub_out)))
        os.close(tmp_fd)
        try:
            with zipfile.ZipFile(tmp_path, "w") as out:
                # The EPUB spec wants "mimetype" first and uncompressed.
                out.writestr(
                    zipfile.ZipInfo("mimetype"), b"application/epub+zip",
                    compress_type=zipfile.ZIP_STORED,
                )
                for info in zf.infolist():
                    name = info.filename
                    if name == "mimetype" or (css is not None and name == css_path):
                        continue
                    if name == opf_path:
                        data = new_opf.encode("utf-8")
                    elif name in docs:
                        data = docs[name].encode("utf-8")
                    else:
                        data = zf.read(name)
                    out.writestr(info, data, compress_type=info.compress_type)
                if css is not None:
                    out.writestr(css_path, f"{MARKER}\n\n{css}", compress_type=zipfile.ZIP_DEFLATED)
                images.write_to(out, img_dir)
                emojis.write_to(out, emoji_dir)
        except BaseException:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
            raise

    os.replace(tmp_path, epub_out)  # after the original is closed (Windows needs this)

    return {"css_path": css_path, "chapters": len(chapters), "linked": linked,
            "already": already, "skipped": skipped, **images.report(), **emojis.report()}


def embed_images_in_text(doc, images, prefix):
    """Point <img> tags at packed images; turn failed ones into links."""
    def sub(m):
        tag = m.group(0)
        s = SRC_ATTR_RE.search(tag)
        if not s or not images.is_remote(images.key(s.group(2))):
            return tag
        name = images.name_for(s.group(2))
        if name:
            tag = tag[:s.start(2)] + prefix + name + tag[s.end(2):]
            return SRCSET_ATTR_RE.sub("", tag)
        if images.has_failed(s.group(2)):
            alt = ALT_ATTR_RE.search(tag)
            label = escape(html.unescape(alt.group(2))) if alt and alt.group(2).strip() else "image"
            return (f'<a class="ao3-missing-image" href={quoteattr(images.key(s.group(2)))}>'
                    f'[{label}]</a>')
        return tag  # downloads turned off: leave it alone
    return IMG_TAG_RE.sub(sub, doc)


# --------------------------------------------------------------------------
# HTML download -> EPUB
# --------------------------------------------------------------------------

import datetime
import uuid
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from xml.sax.saxutils import escape, quoteattr

XHTML_NS = "http://www.w3.org/1999/xhtml"
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link",
        "meta", "param", "source", "track", "wbr"}
SKIP_CONTENT = {"script", "noscript", "iframe", "object"}
XML_NAME = re.compile(r"^[A-Za-z_][\w.\-]*$")
BAD_XML_CHARS = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]")
TAG_LABELS = {
    "rating", "ratings", "archive warning", "archive warnings", "category",
    "categories", "fandom", "fandoms", "relationship", "relationships",
    "character", "characters", "additional tags", "freeform",
}
LANGUAGES = {
    "english": "en", "español": "es", "français": "fr", "deutsch": "de",
    "italiano": "it", "português brasileiro": "pt-BR", "português europeu": "pt-PT",
    "русский": "ru", "中文-普通话 國語": "zh", "日本語": "ja", "한국어": "ko",
    "polski": "pl", "nederlands": "nl", "svenska": "sv", "suomi": "fi",
}


class TreeBuilder(HTMLParser):
    """Forgiving HTML -> ElementTree builder (AO3's download HTML is clean)."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = ET.Element("root")
        self.stack = [self.root]
        self.styles: list[str] = []
        self.title = ""
        self._mode = None   # "style", "title" or "skip"
        self._skip_tag = None

    def handle_starttag(self, tag, attrs):
        if self._mode == "skip":
            return
        if tag == "style":
            self._mode = "style"
            self.styles.append("")
            return
        if tag == "title":
            self._mode = "title"
            return
        if tag in SKIP_CONTENT:
            self._mode, self._skip_tag = "skip", tag
            return
        if not XML_NAME.match(tag):
            tag = "span"
        clean = {}
        for k, v in attrs:
            if XML_NAME.match(k) and not k.startswith("on") and k not in clean:
                clean[k] = BAD_XML_CHARS.sub("", v if v is not None else k)
        el = ET.SubElement(self.stack[-1], tag, clean)
        if tag not in VOID:
            self.stack.append(el)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in VOID and len(self.stack) > 1 and self.stack[-1].tag == tag:
            self.stack.pop()

    def handle_endtag(self, tag):
        if self._mode == "skip":
            if tag == self._skip_tag:
                self._mode = None
            return
        if tag in ("style", "title"):
            self._mode = None
            return
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                del self.stack[i:]
                return

    def handle_data(self, data):
        data = BAD_XML_CHARS.sub("", data)
        if self._mode == "style":
            self.styles[-1] += data
        elif self._mode == "title":
            self.title += data
        elif self._mode is None:
            cur = self.stack[-1]
            if len(cur):
                cur[-1].tail = (cur[-1].tail or "") + data
            else:
                cur.text = (cur.text or "") + data


def has_class(el, name):
    return name in (el.get("class") or "").split()


def text_of(el):
    return re.sub(r"\s+", " ", "".join(el.itertext())).strip()


def by_id(root, ident):
    return next((e for e in root.iter() if e.get("id") == ident), None)


def is_chapter_heading(el):
    return el.tag == "h2" and has_class(el, "heading")


def inner_xhtml(el):
    parts = [escape(el.text or "")]
    parts += [ET.tostring(c, encoding="unicode", method="xml") for c in el]
    return "".join(parts).strip()


def parse_metadata(root, page_title):
    scope = by_id(root, "preface")
    if scope is None:
        scope = root
    meta = {"title": None, "authors": [], "url": None, "summary": None,
            "tags": [], "language": "en", "published": None, "series": None}

    h1 = next(scope.iter("h1"), None)
    if h1 is not None and text_of(h1):
        meta["title"] = text_of(h1)
    else:
        meta["title"] = page_title.split(" - ")[0].strip() or "Untitled"

    for a in scope.iter("a"):
        if a.get("rel") == "author" and text_of(a) not in meta["authors"]:
            meta["authors"].append(text_of(a))
    if not meta["authors"]:
        meta["authors"] = ["Anonymous"]

    m = AO3_WORK_RE.search(ET.tostring(scope, encoding="unicode"))
    if m:
        meta["url"] = f"https://archiveofourown.org/works/{m.group(1)}"

    for dl in scope.iter("dl"):
        kids = list(dl)
        for dt, dd in zip(kids, kids[1:]):
            if dt.tag != "dt" or dd.tag != "dd":
                continue
            label = text_of(dt).rstrip(":").strip().lower()
            if label in TAG_LABELS:
                values = [text_of(a) for a in dd.iter("a")] or [text_of(dd)]
                meta["tags"] += [v for v in values if v and v not in meta["tags"]]
            elif label == "language":
                meta["language"] = LANGUAGES.get(text_of(dd).lower(), "en")
            elif label == "series":
                meta["series"] = text_of(dd)
            elif label == "stats":
                d = re.search(r"Published:\s*(\d{4}-\d{2}-\d{2})", text_of(dd))
                if d:
                    meta["published"] = d.group(1)

    for parent in scope.iter():
        kids = list(parent)
        for p, nxt in zip(kids, kids[1:]):
            if (p.tag == "p" and text_of(p).rstrip(":").lower() == "summary"
                    and nxt.tag == "blockquote"):
                meta["summary"] = inner_xhtml(nxt)
                break
        if meta["summary"]:
            break
    return meta


def split_chapters(chapters_el):
    """Group the children of #chapters; a new chapter starts at each h2.heading."""
    groups = []
    for child in list(chapters_el):
        starts = any(is_chapter_heading(e) for e in child.iter())
        if starts or not groups:
            groups.append([])
        groups[-1].append(child)
    if chapters_el.text and chapters_el.text.strip():
        if not groups:
            groups.append([])
        lead = ET.Element("p")
        lead.text = chapters_el.text
        groups[0].insert(0, lead)
    titles = []
    for n, group in enumerate(groups, 1):
        head = next((e for c in group for e in c.iter() if is_chapter_heading(e)), None)
        titles.append(text_of(head) if head is not None else f"Chapter {n}")
    return list(zip(titles, groups))


def make_doc(title, children, lang, css_hrefs, wrap_skin, wrapper=None):
    html_el = ET.Element("html", {
        "xmlns": XHTML_NS, "xmlns:epub": "http://www.idpf.org/2007/ops",
        "xml:lang": lang, "lang": lang,
    })
    head = ET.SubElement(html_el, "head")
    ET.SubElement(head, "meta", {"charset": "utf-8"})
    ET.SubElement(head, "title").text = title
    for href in css_hrefs:
        ET.SubElement(head, "link", {"href": href, "type": "text/css", "rel": "stylesheet"})
    body = ET.SubElement(html_el, "body")
    box = ET.SubElement(body, "div", {"id": "workskin"}) if wrap_skin else body
    if wrapper is not None:
        box = ET.SubElement(box, wrapper.tag, dict(wrapper.attrib))
    for c in children:
        box.append(c)
    return html_el


def serialize_doc(html_el):
    body = ET.tostring(html_el, encoding="unicode", method="xml")
    return '<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE html>\n' + body


def fix_cross_file_links(docs):
    """Footnote links like href="#fn1" break when the target is in another file."""
    where = {}
    for fname, el in docs:
        for e in el.iter():
            if e.get("id"):
                where.setdefault(e.get("id"), fname)
    fixed = 0
    for fname, el in docs:
        for a in el.iter("a"):
            href = a.get("href") or ""
            if href.startswith("#") and len(href) > 1:
                target = where.get(href[1:])
                if target and target != fname:
                    a.set("href", f"{target}{href}")
                    fixed += 1
    return fixed


def build_epub(html_path, epub_out, skin_css, page=None, local_reader=None,
               download_images=True, emoji=True):
    if page is None:
        with open(html_path, encoding="utf-8", errors="replace") as f:
            page = f.read()
    tb = TreeBuilder()
    tb.feed(page)
    tb.close()
    root = tb.root
    body = next(root.iter("body"), root)
    meta = parse_metadata(body, html.unescape(tb.title))
    lang = meta["language"]
    base_css = "\n".join(s for s in tb.styles if "#workskin" not in s).strip()

    css_files = []
    if base_css:
        css_files.append(("ao3.css", base_css))
    if skin_css:
        css_files.append(("workskin.css", f"{MARKER}\n\n{skin_css}"))
    hrefs = [name for name, _ in css_files]
    wrap = bool(skin_css)

    preface = by_id(body, "preface")
    afterword = by_id(body, "afterword")
    chapters_el = by_id(body, "chapters")

    docs, toc = [], []   # docs: (filename, element); toc: (filename, label)
    if preface is not None:
        docs.append(("preface.xhtml", make_doc(meta["title"], [preface], lang, hrefs, wrap)))
        toc.append(("preface.xhtml", "Preface"))

    if chapters_el is not None:
        chapters = split_chapters(chapters_el)
        wrapper = ET.Element(chapters_el.tag, dict(chapters_el.attrib))
    else:
        # Unknown layout: put everything except preface/afterword in one file.
        rest = [c for c in body if c is not preface and c is not afterword]
        chapters = [(meta["title"], rest)]
        wrapper = None
    single = len(chapters) == 1
    for n, (label, group) in enumerate(chapters, 1):
        fname = f"chapter{n:03d}.xhtml"
        if single and label == "Chapter 1":
            label = meta["title"]
        docs.append((fname, make_doc(label, group, lang, hrefs, wrap, wrapper)))
        toc.append((fname, label))

    if afterword is not None:
        docs.append(("afterword.xhtml", make_doc("Afterword", [afterword], lang, hrefs, wrap)))
        toc.append(("afterword.xhtml", "Afterword"))

    links_fixed = fix_cross_file_links(docs)

    # Images in the text and in the CSS: pack them in the EPUB.
    if local_reader is None and html_path and not html_path.lower().endswith(".zip"):
        local_reader = local_reader_for_dir(os.path.dirname(os.path.abspath(html_path)))
    images = ImageStore(local_reader, download=download_images)
    img_els = [img for _, el in docs for img in el.iter("img") if img.get("src")]
    images.fetch_all([i.get("src") for i in img_els] +
                     [m.group(2) for _, css in css_files for m in CSS_URL_RE.finditer(css)])
    for img in img_els:
        src = img.get("src")
        name = images.name_for(src)
        if name:
            img.set("src", f"{IMAGE_DIR}/{name}")
            img.attrib.pop("srcset", None)
        elif images.has_failed(src):
            label = (img.get("alt") or "").strip() or "image"
            url = images.key(src)
            img.attrib.clear()
            img.set("class", "ao3-missing-image")
            if images.is_remote(url):
                img.tag = "a"
                img.set("href", url)
            else:
                img.tag = "span"
            img.text = f"[{label}]"
    css_files = [(n, images.rewrite_css(c, f"{IMAGE_DIR}/")) for n, c in css_files]

    # Emoji: swap for small images so e-readers without an emoji font show them.
    emojis = EmojiStore(enabled=emoji)
    doc_texts = [(fname, serialize_doc(el)) for fname, el in docs]
    emojis.scan(t for _, t in doc_texts)
    doc_texts = [(f, emojis.replace(t, f"{EMOJI_DIR}/")) for f, t in doc_texts]

    book_id = "urn:uuid:" + str(uuid.uuid5(uuid.NAMESPACE_URL, meta["url"] or meta["title"]))
    modified = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    md = [f'<dc:identifier id="bookid">{escape(book_id)}</dc:identifier>',
          f"<dc:title>{escape(meta['title'])}</dc:title>"]
    md += [f"<dc:creator>{escape(a)}</dc:creator>" for a in meta["authors"]]
    md += [f"<dc:language>{escape(lang)}</dc:language>",
           "<dc:publisher>Archive of Our Own</dc:publisher>",
           f'<meta property="dcterms:modified">{modified}</meta>']
    if meta["url"]:
        md.append(f"<dc:source>{escape(meta['url'])}</dc:source>")
    if meta["published"]:
        md.append(f"<dc:date>{meta['published']}</dc:date>")
    if meta["summary"]:
        md.append(f"<dc:description>{escape(meta['summary'])}</dc:description>")
    md += [f"<dc:subject>{escape(t)}</dc:subject>" for t in meta["tags"]]
    if meta["series"]:
        s = re.search(r"Part (\d+) of (.+?)(?:\s+Part \d+ of|$)", meta["series"])
        if s:
            pos, name = s.group(1), s.group(2).strip()
            md += [f'<meta property="belongs-to-collection" id="series">{escape(name)}</meta>',
                   '<meta refines="#series" property="collection-type">series</meta>',
                   f'<meta refines="#series" property="group-position">{pos}</meta>',
                   f'<meta name="calibre:series" content={quoteattr(name)}/>',
                   f'<meta name="calibre:series_index" content="{pos}"/>']

    manifest = ['<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>',
                '<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>']
    manifest += [f'<item id="css{i}" href="{n}" media-type="text/css"/>' for i, (n, _) in enumerate(css_files)]
    manifest += [f'<item id="d{i}" href="{f}" media-type="application/xhtml+xml"/>' for i, (f, _) in enumerate(docs)]
    manifest += images.manifest_items(f"{IMAGE_DIR}/")
    manifest += emojis.manifest_items(f"{EMOJI_DIR}/")
    spine = [f'<itemref idref="d{i}"/>' for i in range(len(docs))]
    nl = "\n    "
    opf = f'''<?xml version="1.0" encoding="utf-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="bookid" xml:lang="{lang}">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
    {nl.join(md)}
  </metadata>
  <manifest>
    {nl.join(manifest)}
  </manifest>
  <spine toc="ncx">
    {nl.join(spine)}
  </spine>
</package>
'''
    nav_items = "\n".join(f'      <li><a href="{f}">{escape(t)}</a></li>' for f, t in toc)
    nav = f'''<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="{lang}" lang="{lang}">
<head><meta charset="utf-8"/><title>Contents</title></head>
<body>
  <nav epub:type="toc" id="toc">
    <h1>Contents</h1>
    <ol>
{nav_items}
    </ol>
  </nav>
</body>
</html>
'''
    points = "\n".join(
        f'    <navPoint id="np{i}" playOrder="{i}"><navLabel><text>{escape(t)}</text></navLabel>'
        f'<content src="{f}"/></navPoint>' for i, (f, t) in enumerate(toc, 1))
    ncx = f'''<?xml version="1.0" encoding="utf-8"?>
<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">
  <head><meta name="dtb:uid" content="{escape(book_id)}"/></head>
  <docTitle><text>{escape(meta['title'])}</text></docTitle>
  <navMap>
{points}
  </navMap>
</ncx>
'''
    container = '''<?xml version="1.0" encoding="utf-8"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles>
    <rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>
  </rootfiles>
</container>
'''
    tmp_fd, tmp_path = tempfile.mkstemp(suffix=".epub", dir=os.path.dirname(os.path.abspath(epub_out)))
    os.close(tmp_fd)
    try:
        with zipfile.ZipFile(tmp_path, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr(zipfile.ZipInfo("mimetype"), b"application/epub+zip",
                       compress_type=zipfile.ZIP_STORED)
            z.writestr("META-INF/container.xml", container)
            z.writestr("OEBPS/content.opf", opf)
            z.writestr("OEBPS/nav.xhtml", nav)
            z.writestr("OEBPS/toc.ncx", ncx)
            for name, css in css_files:
                z.writestr(f"OEBPS/{name}", css)
            for fname, text in doc_texts:
                z.writestr(f"OEBPS/{fname}", text)
            images.write_to(z, f"OEBPS/{IMAGE_DIR}")
            emojis.write_to(z, f"OEBPS/{EMOJI_DIR}")
        os.replace(tmp_path, epub_out)
    except BaseException:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
        raise

    return {"title": meta["title"], "authors": meta["authors"], "chapters": len(chapters),
            "tags": len(meta["tags"]), "url": meta["url"], "links_fixed": links_fixed,
            "found_layout": chapters_el is not None, **images.report(), **emojis.report()}


def html_from_zip(zip_path):
    """calibre stores added .html files as a ZIP. Return (name, html) of the AO3 page inside."""
    with zipfile.ZipFile(zip_path) as z:
        pages = {}
        for n in z.namelist():
            if re.search(r"\.x?html?$", n, re.I):
                pages[n] = z.read(n).decode("utf-8", errors="replace")
    if not pages:
        raise SkinError("there is no HTML file inside this ZIP")

    def score(n):
        t = pages[n]
        return ('id="chapters"' in t or 'id="preface"' in t, "archiveofourown" in t, len(t))

    best = max(pages, key=score)
    return best, pages[best]


def skin_keep_scope(css):
    """For EPUBs this script builds: keep #workskin (the text is wrapped in it)."""
    return beautify(re.sub(r"/\*.*?\*/", "", css, flags=re.S))


# --------------------------------------------------------------------------
# Check a book: does it need a creator's style, images or emoji fixed?
# --------------------------------------------------------------------------

# Class names AO3 itself (and calibre's AO3 downloads) put in the HTML.
# Any other class in the text was added by the author, almost always for a work skin.
AO3_CLASSES = {
    "userstuff", "meta", "group", "heading", "toc-heading", "message", "byline", "tags",
    "preface", "afterword", "chapter", "chapters", "notes", "summary", "endnotes",
    "end-notes", "endnote-link", "jump", "landmark", "module", "title", "toc", "work",
    "fandom", "fandoms", "rating", "warning", "warnings", "category", "categories",
    "relationship", "relationships", "character", "characters", "freeform", "stats",
    "language", "series", "collections", "align-left", "align-center", "align-right",
    "align-justify", "text", "tag", "commas", "position", "associations", "author",
    # AO3 work-page markup that FanFicFare keeps (notes, summaries, end notes...)
    "end", "beginning", "children", "inspired", "translation", "translated", "related",
    "series", "kudos", "comments", "actions", "navigation", "required", "hidden",
    "work-meta", "work", "chapter-notes", "notes-module", "toc-heading", "preface-group",
}
IGNORED_CLASS_RE = re.compile(
    r"^(?:p?calibre\d*|calibre_.*|fff_.*|kobo.*|ao3-.*|x-ebookmaker.*|__.*)$", re.I)
# FanFicFare swaps some formatting tags (<u>, <small>, <big>...) for spans with
# these class names (see replace_tags_with_spans in its defaults.ini).
FANFICFARE_SPAN_CLASSES = {"u", "small", "big", "s", "strike", "tt"}
CLASS_ATTR_RE = re.compile(r"""\bclass\s*=\s*(["'])(.*?)\1""", re.I | re.S)


def is_template_class(name):
    """True for class names that FanFicFare, AO3 or calibre add (not the author).
    calibre's conversion adds numbers (userstuff -> userstuff1, u -> u1), so the
    name is also checked without a number at the end."""
    low = name.lower()
    base = re.sub(r"\d+$", "", low)
    known = AO3_CLASSES | FANFICFARE_SPAN_CLASSES
    return low in known or base in known or bool(IGNORED_CLASS_RE.match(name))


def inspect_file(path):
    """Look inside an .epub, calibre .zip or .html (read only) and report what it needs."""
    ext = os.path.splitext(path)[1].lower()
    docs, styled, ao3, opf_text = [], False, False, ""
    if ext == ".epub":
        with zipfile.ZipFile(path) as zf:
            opf_path = find_opf(zf)
            opf_text = zf.read(opf_path).decode("utf-8", errors="replace")
            names = set(zf.namelist())
            for n in xhtml_items(opf_text, posixpath.dirname(opf_path)):
                if n in names:
                    docs.append(zf.read(n).decode("utf-8", errors="replace"))
            styled = any(n.endswith("/" + CSS_NAME) or n == CSS_NAME for n in names)
    elif ext == ".zip":
        docs = [html_from_zip(path)[1]]
    else:
        with open(path, encoding="utf-8", errors="replace") as f:
            docs = [f.read()]
    ao3 = bool(AO3_WORK_RE.search(opf_text)) or "Archive of Our Own" in opf_text

    classes, web_images, emoji_count = set(), 0, 0
    for d in docs:
        if not ao3 and AO3_WORK_RE.search(d):
            ao3 = True
        start = d.find("<body")
        body = d[start:] if start >= 0 else d
        for m in CLASS_ATTR_RE.finditer(body):
            classes.update(m.group(2).split())
        for tag in IMG_TAG_RE.findall(body):
            src = SRC_ATTR_RE.search(tag)
            if src and ImageStore.is_remote(ImageStore.key(src.group(2))):
                web_images += 1
        for _, text in EmojiStore._text_parts(d):
            for m in EMOJI_RE.finditer(EmojiStore._decode_entities(text)):
                if is_emoji(m.group(0)):
                    emoji_count += 1
    hints = sorted(c for c in classes if not is_template_class(c))
    r = {
        "format": ext.lstrip(".").upper(), "ao3": ao3, "styled": styled,
        "all_hints": hints, "web_images": web_images, "emoji": emoji_count,
        "not_converted": ext == ".zip",
    }
    return apply_common_filter(r, set())


def apply_common_filter(r, common):
    """Decide needs_style, ignoring class names that are common across the library."""
    r["ignored_hints"] = [c for c in r["all_hints"] if c in common]
    r["style_hints"] = [c for c in r["all_hints"] if c not in common]
    r["needs_style"] = r["ao3"] and bool(r["style_hints"]) and not r["styled"]
    r["needs_any"] = (r["needs_style"] or r["web_images"] > 0 or r["emoji"] > 0
                      or r["not_converted"])
    return r


def split_class_list(text):
    """'a, b  c' -> {'a', 'b', 'c'} (lower case)."""
    return {c.strip().lower() for c in re.split(r"[,\s]+", text or "") if c.strip()}


def common_classes(results, share=0.15, min_books=8, always_ignore=(), never_ignore=()):
    """Class names in many AO3 books come from FanFicFare, AO3 or calibre, not from
    creators: a creator's class (like "imessage") turns up in a handful of books.
    always_ignore / never_ignore are the user's own lists and win over the count.
    Returns (ignored class set, {class: number of AO3 books}, cutoff)."""
    always = {c.lower() for c in always_ignore}
    never = {c.lower() for c in never_ignore}
    ao3 = [r for r in results if r and r.get("ao3") and "all_hints" in r]
    counts = {}
    for r in ao3:
        for c in set(r["all_hints"]):
            counts[c] = counts.get(c, 0) + 1
    cutoff = max(min_books, math.ceil(len(ao3) * share))
    frequent = set() if len(ao3) < min_books else {c for c, n in counts.items() if n >= cutoff}
    ignored = {c for c in counts if (c in frequent or c.lower() in always)
               and c.lower() not in never}
    return ignored, counts, cutoff


def class_report(results, always_ignore=(), never_ignore=()):
    """Text table of class names and how many AO3 books use them (for checking)."""
    ignored, counts, cutoff = common_classes(results, always_ignore=always_ignore,
                                             never_ignore=never_ignore)
    always = {c.lower() for c in always_ignore}
    never = {c.lower() for c in never_ignore}
    lines = [f"Class names in {sum(1 for r in results if r and r.get('ao3'))} AO3 books "
             f"(ignored automatically when in {cutoff}+ books):", ""]
    for c, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])):
        why = ("   (ignored: your list)" if c.lower() in always else
               "   (kept: your list)" if c.lower() in never else
               "   (ignored: common)" if c in ignored else "")
        lines.append(f"{n:5}  {c}{why}")
    return "\n".join(lines)


def describe_check(r, max_hints=6):
    """Short human summary of inspect_file() results."""
    parts = []
    if r["not_converted"]:
        parts.append("HTML download, not an EPUB yet")
    if r["needs_style"]:
        hints = ", ".join(r["style_hints"][:max_hints])
        more = f" +{len(r['style_hints']) - max_hints} more" if len(r["style_hints"]) > max_hints else ""
        parts.append(f"likely has a creator's style (classes: {hints}{more})")
    elif r["styled"]:
        parts.append("creator's style already added")
    if r["web_images"]:
        parts.append(f"{r['web_images']} web image(s)")
    if r["emoji"]:
        parts.append(f"{r['emoji']} emoji")
    return "; ".join(parts) if r["needs_any"] or r["styled"] else "nothing to do"


# --------------------------------------------------------------------------
# Command line
# --------------------------------------------------------------------------

_clipboard_cache = None


def raw_skin_from_args(args, work_url):
    """Return the work skin CSS (still with #workskin), or raise SkinError."""
    global _clipboard_cache
    if args.css:
        with open(args.css, encoding="utf-8", errors="replace") as f:
            return css_from_text(f.read())
    if args.fetch is not None:
        url = args.fetch or work_url
        if not url:
            raise SkinError("no AO3 work URL found in the file; pass it: --fetch URL")
        print(f"    fetching {url} ...")
        return extract_workskin_from_html(fetch_page(url))
    if _clipboard_cache is None:
        text = "" if sys.stdin.isatty() else sys.stdin.read()
        _clipboard_cache = text if text.strip() else read_clipboard()
    try:
        return css_from_text(_clipboard_cache)
    except SkinError as e:
        raise SkinError(
            f"{e}\n"
            "  If this work has no creator's style, run again with --no-skin."
        )


def image_summary(r):
    """One line for the image result, plus one line per failed image."""
    lines = []
    if r["images_embedded"]:
        lines.append(f"embedded {r['images_embedded']} image(s)")
    if r.get("emoji_replaced"):
        lines.append(f"replaced {r['emoji_replaced']} emoji with images "
                     f"({r['emoji_kinds']} different)")
    if r.get("emoji_missing"):
        lines.append("emoji not replaced (no image found, kept as text): "
                     + " ".join(r["emoji_missing"]))
    for url, why in r["images_failed"].items():
        where = ("it stays a web link in the book" if ImageStore.is_remote(url)
                 else "the book shows its description instead")
        lines.append(f"image not embedded: {url}\n      {why}; {where}")
    return lines


def print_images(r):
    for line in image_summary(r):
        print(f"    {line}")


def main(argv=None) -> int:
    p = argparse.ArgumentParser(
        description="Turn AO3 HTML downloads into EPUBs with the creator's style, "
                    "or add the creator's style to AO3 EPUBs.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="With no --css, --fetch or --no-skin, the skin is read from the clipboard.",
    )
    p.add_argument("files", nargs="+", help="AO3 .html download(s), calibre .zip(s) of them, or .epub file(s)")
    src = p.add_mutually_exclusive_group()
    src.add_argument("--css", metavar="FILE",
                     help="raw CSS, copied page source, or a saved AO3 page (.html)")
    src.add_argument("--fetch", nargs="?", const="", metavar="URL",
                     help="get the skin from AO3 (URL is read from the file if omitted)")
    src.add_argument("--no-skin", action="store_true",
                     help="no creator's style: only convert, and pack images and emoji")
    p.add_argument("--no-emoji", action="store_true",
                   help="keep emoji as text (by default they become small images)")
    p.add_argument("--no-images", action="store_true",
                   help="do not download images (they stay as web links)")
    p.add_argument("--in-place", action="store_true", help="EPUB only: overwrite the original")
    p.add_argument("--out", metavar="PATH", help="output path (one file only)")
    p.add_argument("--show-css", action="store_true", help="print the CSS that goes in")
    p.add_argument("--ignore-class", metavar="NAMES", default="",
                   help="with --check: class names to always ignore (comma separated)")
    p.add_argument("--keep-class", metavar="NAMES", default="",
                   help="with --check: class names to never ignore (comma separated)")
    p.add_argument("--check", action="store_true",
                   help="only report what each file needs; change nothing "
                        "(add --show-css to also list every class name found)")
    args = p.parse_args(argv)

    if args.check:
        results = []
        for path in args.files:
            try:
                results.append((path, inspect_file(path), None))
            except Exception as e:
                results.append((path, None, e))
        always, never = split_class_list(args.ignore_class), split_class_list(args.keep_class)
        common, _, cutoff = common_classes([r for _, r, _ in results],
                                           always_ignore=always, never_ignore=never)
        need = 0
        for path, r, err in results:
            if err is not None:
                print(f"?     {os.path.basename(path)}: could not read ({err})")
                continue
            apply_common_filter(r, common)
            need += r["needs_any"]
            flag = "NEEDS" if r["needs_any"] else "ok   "
            print(f"{flag} {os.path.basename(path)}: {describe_check(r)}")
        if common:
            print(f"\nIgnored {len(common)} class name(s) (found in {cutoff}+ books, "
                  f"or on your --ignore-class list): {', '.join(sorted(common))}")
        print(f"\n{need} of {len(args.files)} file(s) could use ao3_epub.py")
        if args.show_css:  # reuse this flag to print the full class report
            print("\n" + class_report([r for _, r, _ in results if r], always, never))
        return 0

    if args.out and len(args.files) > 1:
        p.error("--out works with one file only")
    if args.fetch and len(args.files) > 1:
        p.error("give no URL with --fetch when you process more than one file")

    failures = 0
    for i, path in enumerate(args.files):
        name = os.path.basename(path)
        stem, ext = os.path.splitext(path)
        try:
            if not os.path.isfile(path):
                raise SkinError("file not found")
            if args.fetch is not None and i > 0:
                time.sleep(5)  # be polite to AO3 between works

            if ext.lower() in (".html", ".htm", ".zip"):
                reader = None
                if ext.lower() == ".zip":
                    inner, page = html_from_zip(path)
                    reader = local_reader_for_zip(path, inner)
                    print(f"    using {inner} from the ZIP")
                else:
                    with open(path, encoding="utf-8", errors="replace") as f:
                        page = f.read()
                m = AO3_WORK_RE.search(page)
                work_url = f"https://archiveofourown.org/works/{m.group(1)}" if m else None
                if args.no_skin:
                    raw = None
                else:
                    raw = None
                    if not (args.css or args.fetch is not None):
                        try:
                            raw = extract_workskin_from_html(page)  # skin already in the file
                            print("    using the creator's style found inside the HTML file")
                        except SkinError:
                            pass
                    if raw is None:
                        raw = raw_skin_from_args(args, work_url)
                css = skin_keep_scope(raw) if raw else None
                if args.show_css and css:
                    print(css)
                dest = args.out or f"{stem}.epub"
                r = build_epub(path, dest, css, page, local_reader=reader,
                               download_images=not args.no_images, emoji=not args.no_emoji)
                print(f"OK  {name} -> {os.path.basename(dest)}")
                print(f"    \"{r['title']}\" by {', '.join(r['authors'])}: "
                      f"{r['chapters']} chapter(s), {r['tags']} tags, "
                      f"skin {'added' if css else 'not added'}")
                if not r["found_layout"]:
                    print("    warning: AO3 chapter layout not found, so the text is in one file")
                if r["links_fixed"]:
                    print(f"    fixed {r['links_fixed']} footnote link(s) across chapters")
                print_images(r)

            elif ext.lower() == ".epub":
                if not zipfile.is_zipfile(path):
                    raise SkinError("not an EPUB (zip) file")
                css = None if args.no_skin else clean_css(raw_skin_from_args(args, find_work_url(path)))
                if args.show_css and css:
                    print(css)
                dest = path if args.in_place else (args.out or f"{stem} (styled){ext}")
                r = apply_skin(path, dest, css, download_images=not args.no_images,
                               emoji=not args.no_emoji)
                note = f" ({r['already']} were already linked)" if r["already"] else ""
                print(f"OK  {name} -> {os.path.basename(dest)}")
                if css is not None:
                    print(f"    {r['css_path']} written, linked from "
                          f"{r['linked']} of {r['chapters']} content files{note}")
                else:
                    print("    no creator's style added (images and emoji only)")
                print_images(r)
            else:
                raise SkinError("give me an .html download, a .zip that calibre made, or an .epub")
        except SkinError as e:
            failures += 1
            print(f"FAIL {name}: {e}", file=sys.stderr)
        except (KeyError, zipfile.BadZipFile, UnicodeDecodeError, ET.ParseError) as e:
            failures += 1
            print(f"FAIL {name}: unexpected file structure ({e})", file=sys.stderr)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
