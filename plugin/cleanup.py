"""Offline cleanup for AO3 fics in calibre: AO3 work identifiers and author links.

Everything here reads the book files that are already in the library. Nothing
here makes a request to AO3.

    read_book_info(path)       -> work ID and creators, parsed from the preface
    books_from_db(db, ids)     -> the book records that plan_cleanup() needs
    plan_cleanup(books, links) -> dry-run rows (book, field, old, new, status, note)
    apply_changes(db, rows)    -> writes a JSON undo log first, then applies
    undo_from_log(db, path)    -> puts the old values back

Row statuses:
    add        the field is empty; the new value is set
    fix        a dragged-in HTML book's raw title or "Unknown" author is replaced
    normalize  an existing AO3 link is tidied (https, no www, pseud form)
    same       already correct; nothing to do
    check      names differ (paired by elimination); applied only if you say so
    conflict   two values disagree; never applied, so you can decide
    keep       deliberately left alone (non-AO3 link, Anonymous, orphan_account)
    manual     needs a hand fix (no preface, no matching author...)
"""

__license__ = "GPL v3"
__copyright__ = "2026, Jennifer Lyn Parsons"

import html
import json
import os
import posixpath
import re
import time
import urllib.parse
import zipfile

try:  # inside calibre
    from calibre_plugins.ao3_workskin import ao3_epub as core
except ImportError:  # tests and command line
    import ao3_epub as core

IDENT_KEY = "ao3"
APPLY_STATUSES = ("add", "normalize", "fix")
NO_LINK_USERS = {"orphan_account"}
NO_LINK_NAMES = {"anonymous", "unknown", "orphan_account"}
USER_URL_RE = re.compile(
    r"^(?:https?://(?:www\.|secure\.)?(?:archiveofourown\.org|ao3\.org))?"
    r"/users/([^/?#\s]+)(?:/pseuds/([^/?#\s]+))?", re.I)
SUMMARY_LABEL_RE = re.compile(r"(?i)>\s*(?:<[^>]+>\s*)*summary\s*:?\s*(?:<[^>]+>\s*)*<")


# --------------------------------------------------------------------------
# URLs
# --------------------------------------------------------------------------

def author_url(user, pseud=None):
    q = lambda s: urllib.parse.quote(s, safe="-._~")
    return f"https://archiveofourown.org/users/{q(user)}/pseuds/{q(pseud or user)}"


def parse_user_url(url, strict=False):
    """'https://www.archiveofourown.org/users/x/pseuds/y/works?view_adult=true' -> ('x', 'y').
    strict=True (for bylines): only a plain user or pseud page counts, so a gift
    link like /users/x/gifts is never read as an author."""
    url = (url or "").strip()
    m = USER_URL_RE.match(url)
    if not m:
        return None
    rest = url[m.end():]
    if strict and rest not in ("", "/") and not rest.startswith(("?", "#")):
        return None
    user = urllib.parse.unquote(m.group(1))
    pseud = urllib.parse.unquote(m.group(2)) if m.group(2) else user
    return user, pseud


def normalize_author_link(url):
    p = parse_user_url(url)
    return author_url(*p) if p else None


def work_id_from(text):
    m = core.AO3_WORK_RE.search(text or "")
    return m.group(1) if m else None


def work_id_from_identifiers(identifiers):
    """(work ID, which identifier) from calibre identifiers, or (None, None)."""
    identifiers = identifiers or {}
    value = (identifiers.get(IDENT_KEY) or "").strip()
    if value.isdigit():
        return value, IDENT_KEY
    for key, value in identifiers.items():
        wid = work_id_from(value)
        if wid:
            return wid, key
    return None, None


# --------------------------------------------------------------------------
# Reading the preface
# --------------------------------------------------------------------------

def _spine_docs(zf, limit=5):
    """The first few content documents in reading order, and the OPF text."""
    opf_path = core.find_opf(zf)
    opf = zf.read(opf_path).decode("utf-8", errors="replace")
    opf_dir = posixpath.dirname(opf_path)
    hrefs = {}
    for item in re.findall(r"<item\b[^>]*>", opf, re.I):
        i = re.search(r'\bid\s*=\s*"([^"]+)"', item)
        h = re.search(r'\bhref\s*=\s*"([^"]+)"', item)
        mt = re.search(r'media-type\s*=\s*"([^"]+)"', item)
        if i and h and mt and mt.group(1) in ("application/xhtml+xml", "text/html"):
            hrefs[i.group(1)] = posixpath.normpath(
                posixpath.join(opf_dir, urllib.parse.unquote(h.group(1))))
    order = [hrefs[i] for i in re.findall(r'<itemref\b[^>]*\bidref\s*=\s*"([^"]+)"', opf)
             if i in hrefs] or list(hrefs.values())
    names = set(zf.namelist())
    docs = [zf.read(n).decode("utf-8", errors="replace") for n in order[:limit] if n in names]
    return docs, opf


def _parse(text):
    tb = core.TreeBuilder()
    tb.feed(text)
    tb.close()
    return next(tb.root.iter("body"), tb.root)


def _creators_in(elements, rel_author_only=False):
    out, seen = [], set()
    for el in elements:
        for a in el.iter("a"):
            if rel_author_only and a.get("rel") != "author":
                continue
            p = parse_user_url(a.get("href"), strict=True)
            if not p:
                continue
            key = (p[0].lower(), p[1].lower())
            if key not in seen:
                seen.add(key)
                out.append({"user": p[0], "pseud": p[1], "display": core.text_of(a) or p[1]})
    return out


HEAD_END_RE = re.compile(
    r"(?i)>\s*(?:<[^>]+>\s*)*(?:summary|notes|work text|chapter\s+\d+)\s*:?\s*(?:<[^>]+>\s*)*<")
AO3_USERNAME_RE = re.compile(r"^[A-Za-z0-9_]+$")


def _preface_head(preface):
    """The part of the preface before the summary or notes: title, tags, byline.
    (A summary or notes can link other people, so they never count.)"""
    import xml.etree.ElementTree as ET
    text = ET.tostring(preface, encoding="unicode")
    head = HEAD_END_RE.split(text, maxsplit=1)[0]
    return _parse("<html><body>" + head + "</body></html>")


def _byline_element(head):
    """The smallest element whose text starts with "by " (AO3's "by pseud (user), user2")."""
    hits = [e for e in head.iter()
            if re.match(r"(?i)^by\s+\S", core.text_of(e)) and len(core.text_of(e)) < 400]
    return min(hits, key=lambda e: len(core.text_of(e))) if hits else None


def _creators_from_text(byline_text):
    """'by pseud (user), user2' -> creators. AO3 shows "pseud (username)" when the
    pseud differs from the username, so the text alone gives the link."""
    names = re.split(r",\s*|\s+and\s+|\s*&\s*", re.sub(r"(?i)^by\s+", "", byline_text).strip())
    out, anonymous = [], False
    for name in (n.strip().rstrip(".") for n in names):
        if not name:
            continue
        if name.lower() == "anonymous":
            anonymous = True
            continue
        m = re.match(r"^(.+?)\s*\(([^()]+)\)$", name)
        pseud, user = (m.group(1).strip(), m.group(2).strip()) if m else (name, name)
        if AO3_USERNAME_RE.match(user):
            out.append({"user": user, "pseud": pseud, "display": name, "from_text": True})
    return out, anonymous


def _preface_metadata(parts, page_title):
    """Title, tags, summary, series from the preface (all its split parts)."""
    import xml.etree.ElementTree as ET
    root = ET.Element("body")
    pre = ET.SubElement(root, "div", {"id": "preface"})
    for p in parts:
        pre.extend(list(p))
    m = core.parse_metadata(root, page_title)
    series = None
    if m.get("series"):
        hit = re.search(r"Part (\d+) of (.+?)(?:\s+Part \d+ of|$)", m["series"])
        if hit:
            series = (hit.group(2).strip(), float(hit.group(1)))
    return {"title": m.get("title"), "tags": m.get("tags") or [], "summary": m.get("summary"),
            "series": series, "publisher": "Archive of Our Own"}


def _first_work_link(elements):
    for el in elements:
        for a in el.iter("a"):
            wid = work_id_from(a.get("href"))
            if wid:
                return wid
    return None


def _kind(path, fmt=None):
    """'epub', 'zip' or 'html': from calibre's format name, else the file itself."""
    if fmt:
        return fmt.lower()
    ext = os.path.splitext(path)[1].lower().lstrip(".")
    if ext in ("epub", "zip"):
        return ext
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as zf:
            return "epub" if "META-INF/container.xml" in zf.namelist() else "zip"
    return "html"


def read_book_info(path, fmt=None):
    """Parse the AO3 work ID and creators from a book file. Reads only; no AO3 requests.

    Returns {"work_id", "work_id_from", "creators": [{"user", "pseud", "display"}],
             "anonymous", "found_in", "problem"}.
    """
    info = {"work_id": None, "work_id_from": None, "creators": [], "anonymous": False,
            "found_in": None, "problem": None, "byline_text": None}
    kind = _kind(path, fmt)
    opf = ""
    try:
        if kind == "epub":
            with zipfile.ZipFile(path) as zf:
                docs, opf = _spine_docs(zf)
        elif kind == "zip":
            docs = [core.html_from_zip(path)[1]]
        else:
            with open(path, encoding="utf-8", errors="replace") as f:
                docs = [f.read()]
    except Exception as e:
        info["problem"] = f"could not read the file ({e})"
        return info

    opf_meta = opf[opf.find("<metadata"):opf.find("</metadata>")] if "<metadata" in opf else ""
    opf_wid = work_id_from(opf_meta)

    # calibre splits AO3's preface across files: the "Posted originally" part and
    # the byline can be in different ones. Keep reading until the byline turns up.
    first_head = None
    preface_parts, page_title = [], ""
    for text in docs:
        body = _parse(text)
        # 1. An AO3 download preface (AO3's HTML, AO3's EPUB, or an EPUB built by
        #    this plugin). Only the preface byline counts: the afterword's
        #    "works inspired by this one" uses the same author links.
        preface = core.by_id(body, "preface")
        if preface is None and ("Posted originally on the" in text or
                                any(core.has_class(e, "byline") for e in body.iter())):
            preface = body
        if preface is not None:
            preface_parts.append(preface)
            if not page_title:
                t = re.search(r"<title[^>]*>(.*?)</title>", text, re.I | re.S)
                page_title = html.unescape(t.group(1).strip()) if t else ""
            bylines = [e for e in preface.iter() if core.has_class(e, "byline")]
            anonymous = any(re.search(r"(?i)\bby\s+anonymous\b", core.text_of(b)) for b in bylines)
            if bylines:
                creators = _creators_in(bylines)
                if not creators:
                    # The byline is there but has no links (plain "by pseud (user)"):
                    # build them from the names.
                    for b in bylines:
                        found, anon = _creators_from_text(core.text_of(b))
                        creators += found
                        anonymous = anonymous or anon
            else:
                creators = _creators_in([preface], rel_author_only=True)
            if not creators and not bylines:
                # calibre can also drop the byline class and rel="author".
                # Find the "by ..." line before the summary.
                head = _preface_head(preface)
                first_head = first_head if first_head is not None else head
                by_el = _byline_element(head)
                if by_el is not None:
                    creators = _creators_in([by_el])
                    if not creators:
                        creators, anonymous = _creators_from_text(core.text_of(by_el))
                anonymous = anonymous or bool(
                    re.search(r"(?i)\bby\s+anonymous\b", core.text_of(head)))
            messages = [e for e in preface.iter() if e.tag == "p" and core.has_class(e, "message")]
            wid = _first_work_link(messages) or _first_work_link(
                [e for e in preface.iter() if "Posted originally" in core.text_of(e)
                 and len(core.text_of(e)) < 600])
            info["found_in"] = "AO3 preface"
            if wid and not info["work_id"]:
                info.update(work_id=wid, work_id_from="preface")
            if creators or anonymous:
                info["creators"] = creators
                info["anonymous"] = not creators and anonymous
                break
            if bylines and info["byline_text"] is None:
                info["byline_text"] = core.text_of(bylines[0])[:80]
            continue  # no byline in this part: try the next file
        if info["found_in"]:
            continue  # a later part without a preface: keep looking a little further
        # 2. A FanFicFare title page: the author links come before the summary
        #    (a summary can link other people, so stop there).
        if "fff_titlepage" in text:
            head = SUMMARY_LABEL_RE.split(text, maxsplit=1)[0]
            head_body = _parse(head + "</body></html>")
            info.update(found_in="FanFicFare title page", creators=_creators_in([head_body]))
            wid = _first_work_link([head_body])
            if wid:
                info.update(work_id=wid, work_id_from="title page")
            info["anonymous"] = not info["creators"] and "anonymous" in head.lower()
            break

    if info["found_in"] == "AO3 preface" and not info["creators"] and info["byline_text"] is None:
        by_el = _byline_element(first_head) if first_head is not None else None
        info["byline_text"] = core.text_of(by_el)[:80] if by_el is not None else ""

    if preface_parts:
        info["meta"] = _preface_metadata(preface_parts, page_title)

    if not info["work_id"] and opf_wid:
        info.update(work_id=opf_wid, work_id_from="book metadata")
    elif info["work_id"] and opf_wid and opf_wid != info["work_id"]:
        info["problem"] = (f"the file names two works: {info['work_id']} in the "
                           f"{info['work_id_from']} and {opf_wid} in the book metadata")
    if not info["found_in"] and not info["work_id"]:
        info["problem"] = info["problem"] or "no AO3 preface or work link found in the file"
    return info


# --------------------------------------------------------------------------
# Book records from calibre
# --------------------------------------------------------------------------

def books_from_db(db, ids, progress=None):
    """Book records for plan_cleanup(). db is calibre's db.new_api (or a test stand-in).
    progress(n, title) may return True to stop early."""
    books = []
    for n, book_id in enumerate(ids):
        title = db.field_for("title", book_id)
        if progress and progress(n, title):
            break
        fmt = next((f for f in ("EPUB", "ZIP", "HTML", "HTMLZ") if db.has_format(book_id, f)), None)
        path = db.format_abspath(book_id, fmt) if fmt in ("EPUB", "ZIP", "HTML") else None
        if path:
            info = read_book_info(path, fmt)
        else:
            info = {"work_id": None, "creators": [], "anonymous": False, "found_in": None,
                    "work_id_from": None, "problem": "no EPUB, ZIP or HTML file to read"}
        def field(name):
            try:
                return db.field_for(name, book_id)
            except Exception:
                return None
        books.append({
            "id": book_id, "title": title,
            "authors": list(db.field_for("authors", book_id) or ()),
            "identifiers": dict(db.field_for("identifiers", book_id) or {}),
            "tags": list(field("tags") or ()), "comments": field("comments") or "",
            "series": field("series") or "", "publisher": field("publisher") or "",
            "info": info,
        })
    return books


# --------------------------------------------------------------------------
# The plan (dry run)
# --------------------------------------------------------------------------

def _key(name):
    return re.sub(r"[\W_]+", "", (name or "").casefold())


def _creator_keys(c):
    display = c.get("display") or ""
    bare = re.sub(r"\s*\([^)]*\)\s*$", "", display)  # "pseud (user)" -> "pseud"
    return {k for k in (_key(display), _key(bare), _key(c["pseud"]), _key(c["user"])) if k}


def match_authors(calibre_authors, creators):
    """Pair calibre author names with AO3 creators. Loose: case, spaces and
    punctuation are ignored, and "pseud (user)" matches either name.
    Returns (pairs [(name, creator, exact)], unmatched names, unmatched creators)."""
    names = [a for a in calibre_authors if _key(a) not in NO_LINK_NAMES]
    left_creators = list(creators)
    pairs, left_names = [], []
    for name in names:
        hit = next((c for c in left_creators if _key(name) in _creator_keys(c)), None)
        if hit:
            pairs.append((name, hit, True))
            left_creators.remove(hit)
        else:
            left_names.append(name)
    if len(left_names) == 1 and len(left_creators) == 1:  # by elimination: ask for a check
        pairs.append((left_names[0], left_creators[0], False))
        left_names, left_creators = [], []
    return pairs, left_names, left_creators


def _row(book, field, target, old, new, status, note="", value=None, calibre_field=None):
    return {"book_id": book["id"], "title": book["title"], "field": field, "target": target,
            "old": old or "", "new": new or "", "status": status, "note": note,
            "value": value, "calibre_field": calibre_field}


UNKNOWN_NAMES = {"unknown", ""}


def _is_page_title(current, title):
    """calibre's HTML to ZIP names the book after the page: "Title - authors - fandom"."""
    return bool(title) and current != title and (current or "").startswith(title + " - ")


def _drag_in_rows(book, info):
    """Rows that fix a dragged-in AO3 HTML book. Only for raw drag-ins: an "Unknown"
    author or a title that is still the AO3 page title. Returns (rows, fixed authors)."""
    meta = info.get("meta")
    if not meta:
        return [], None
    unknown = all(_key(a) in UNKNOWN_NAMES for a in book["authors"])
    raw_title = _is_page_title(book["title"], meta.get("title"))
    if not (unknown or raw_title):
        return [], None
    rows, authors = [], None
    note = "dragged-in HTML: from the AO3 preface"
    if raw_title:
        rows.append(_row(book, "Title", "", book["title"], meta["title"], "fix", note,
                         meta["title"], "title"))
    creators = info.get("creators") or []
    if unknown and (creators or info.get("anonymous")):
        authors = [c["display"] for c in creators] or ["Anonymous"]
        rows.append(_row(book, "Authors", "", " & ".join(book["authors"]), " & ".join(authors),
                         "fix", note, authors, "authors"))
    if not book.get("tags") and meta.get("tags"):
        rows.append(_row(book, "Tags", "", "", ", ".join(meta["tags"]), "add", note,
                         list(meta["tags"]), "tags"))
    if not book.get("comments") and meta.get("summary"):
        plain = re.sub(r"<[^>]+>", " ", meta["summary"])
        rows.append(_row(book, "Summary", "", "", re.sub(r"\s+", " ", html.unescape(plain)).strip(),
                         "add", note, meta["summary"], "comments"))
    if not book.get("series") and meta.get("series"):
        name, idx = meta["series"]
        rows.append(_row(book, "Series", "", "", f"{name} [{idx:g}]", "add", note,
                         [name, idx], "series"))
    if not book.get("publisher") and meta.get("publisher"):
        rows.append(_row(book, "Publisher", "", "", meta["publisher"], "add", note,
                         meta["publisher"], "publisher"))
    return rows, authors


def plan_cleanup(books, link_map):
    """Work out every change. Changes nothing. link_map: {author name: url} for the library."""
    rows = []
    for book in books:
        info = book["info"]
        idents = book["identifiers"]

        # --- dragged-in HTML: title, authors and empty fields from the preface ---
        meta_rows, fixed_authors = _drag_in_rows(book, info)
        rows += meta_rows
        if fixed_authors is not None:  # the links below use the fixed names
            book = dict(book, authors=fixed_authors)

        # --- AO3 work identifier ---
        wid, wid_from = info.get("work_id"), info.get("work_id_from")
        id_wid, id_key = work_id_from_identifiers(idents)
        if not wid and id_wid:
            wid, wid_from = id_wid, f"{id_key}: identifier"
        old = idents.get(IDENT_KEY, "")
        field = f"Identifier {IDENT_KEY}:"
        if not wid:
            rows.append(_row(book, field, "", old, "", "manual",
                             info.get("problem") or "no AO3 work link found"))
        elif id_wid and id_wid != wid:
            rows.append(_row(book, field, "", old, wid, "conflict",
                             f"the file ({wid_from}) says {wid}, but the {id_key}: "
                             f"identifier says {id_wid}"))
        elif old == wid:
            rows.append(_row(book, field, "", old, wid, "same"))
        else:
            rows.append(_row(book, field, "", old, wid, "add", f"from the {wid_from}"))
        if info.get("problem") and wid and "two works" in info["problem"]:
            rows[-1].update(status="conflict", note=info["problem"])

        # --- author links ---
        if info.get("anonymous"):
            rows.append(_row(book, "Author link", "Anonymous", "", "", "keep",
                             "Anonymous work: no author link"))
            continue
        creators = info.get("creators") or []
        usable = [a for a in book["authors"] if _key(a) not in NO_LINK_NAMES]
        if not creators and book["authors"] and not usable and \
                any(_key(a) == "anonymous" for a in book["authors"]):
            rows.append(_row(book, "Author link", "Anonymous", "", "", "keep",
                             "Anonymous work: no author link"))
            continue
        if not creators:
            if info.get("found_in"):
                seen = info.get("byline_text")
                detail = (f' (byline text: "{seen}")' if seen else
                          " (no byline found)" if seen == "" else "")
                rows.append(_row(book, "Author link", ", ".join(book["authors"]), "", "",
                                 "manual", f"no creator links in the {info['found_in']}{detail}"))
            elif wid or not info.get("problem"):
                rows.append(_row(book, "Author link", ", ".join(book["authors"]), "", "",
                                 "manual", "no AO3 preface in the file, so no creator links"))
            continue
        pairs, left_names, left_creators = match_authors(book["authors"], creators)
        for name, c, exact in pairs:
            new = author_url(c["user"], c["pseud"])
            current = link_map.get(name, "") or ""
            norm = normalize_author_link(current) if current else None
            drift = "" if exact else f"names differ: calibre \"{name}\", AO3 \"{c['display']}\""
            if c.get("from_text"):
                drift = (drift + "; " if drift else "") + "link built from the byline name"
            if c["user"].lower() in NO_LINK_USERS:
                rows.append(_row(book, "Author link", name, current, "", "keep",
                                 "orphan_account: no link"))
            elif not current:
                rows.append(_row(book, "Author link", name, "", new,
                                 "add" if exact else "check", drift))
            elif norm is None:
                rows.append(_row(book, "Author link", name, current, "", "keep",
                                 "existing link is not an AO3 link; left alone"))
            elif norm == new:
                status = "same" if current == new else ("normalize" if exact else "check")
                rows.append(_row(book, "Author link", name, current, new, status, drift))
            else:
                rows.append(_row(book, "Author link", name, current, new, "conflict",
                                 "the existing AO3 link points to a different creator"))
        for name in left_names:
            rows.append(_row(book, "Author link", name, link_map.get(name, ""), "", "manual",
                             "no AO3 creator in the byline matches this calibre author"))
        for c in left_creators:
            note = ("calibre lists the author as " + (", ".join(book["authors"]) or "nothing")
                    + f"; set it to \"{c['display']}\" first, then run the cleanup again"
                    if not usable else "no calibre author matches this AO3 creator")
            rows.append(_row(book, "Author link", c["display"], "", author_url(c["user"], c["pseud"]),
                             "manual", note))

    # --- pseud collisions: one calibre author name, two different AO3 creators ---
    wanted = {}
    for r in rows:
        if r["field"] == "Author link" and r["status"] in ("add", "normalize", "check", "same"):
            wanted.setdefault(r["target"], set()).add(r["new"])
    for r in rows:
        if r["field"] == "Author link" and len(wanted.get(r["target"], ())) > 1 \
                and r["status"] in ("add", "normalize", "check", "same"):
            r["status"] = "conflict"
            r["note"] = ("calibre keeps one link per author name, but this name matches "
                         "different AO3 creators: " + ", ".join(sorted(wanted[r["target"]])))
    return rows


def summarize(rows):
    counts = {}
    for r in rows:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    books = {r["book_id"] for r in rows}
    manual = {r["book_id"] for r in rows if r["status"] == "manual"}
    return {"books": len(books), "counts": counts, "manual_books": len(manual)}


def rows_as_tsv(rows):
    head = ["Book", "Field", "Author / target", "Old value", "New value", "Status", "Note"]
    lines = ["\t".join(head)]
    for r in rows:
        lines.append("\t".join(str(r[k]).replace("\t", " ") for k in
                               ("title", "field", "target", "old", "new", "status", "note")))
    return "\n".join(lines)


# --------------------------------------------------------------------------
# Apply and undo
# --------------------------------------------------------------------------

def changes_to_apply(rows, include_check=False):
    """({book_id: work_id}, {author name: url}, {book_id: {calibre field: value}})
    for the rows that will be written."""
    ok = APPLY_STATUSES + (("check",) if include_check else ())
    idents, links, meta = {}, {}, {}
    for r in rows:
        if r["status"] not in ok:
            continue
        if r["field"].startswith("Identifier"):
            idents[r["book_id"]] = r["new"]
        elif r["field"] == "Author link":
            links[r["target"]] = r["new"]
        elif r.get("calibre_field"):
            meta.setdefault(r["book_id"], {})[r["calibre_field"]] = r["value"]
    return idents, links, meta


def _jsonable(value):
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def _read_meta(db, book_id, field):
    if field == "series":
        return [db.field_for("series", book_id) or "", db.field_for("series_index", book_id) or 1.0]
    return _jsonable(db.field_for(field, book_id))


def _write_meta(db, changes):
    """changes: {book_id: {field: value}}; series values are [name, index]."""
    by_field = {}
    for book_id, fields in changes.items():
        for field, value in fields.items():
            if field == "series":
                by_field.setdefault("series", {})[book_id] = value[0] or None
                by_field.setdefault("series_index", {})[book_id] = float(value[1] or 1.0)
            else:
                by_field.setdefault(field, {})[book_id] = value
    for field in ("title", "authors", "tags", "comments", "series", "series_index", "publisher"):
        if field in by_field:
            db.set_field(field, by_field[field])


def apply_changes(db, rows, log_dir, include_check=False, library_path="", source="cleanup"):
    """Write the undo log, then the changes. Returns (log path, {"identifiers": n, "links": n})."""
    idents, links, meta = changes_to_apply(rows, include_check)
    if not idents and not links and not meta:
        return None, {"identifiers": 0, "links": 0, "metadata": 0}
    current_links = dict(db.get_link_map("authors") or {})
    meta_before = {str(b): {f: _read_meta(db, b, f) for f in fields} for b, fields in meta.items()}
    meta_after = {str(b): {f: _jsonable(v) for f, v in fields.items()} for b, fields in meta.items()}
    before_ids = {str(b): dict(db.field_for("identifiers", b) or {}) for b in idents}
    after_ids = {b: {**old, IDENT_KEY: idents[int(b)]} for b, old in before_ids.items()}
    log = {
        "tool": "AO3 Creator's Style cleanup", "version": 1,
        "created": time.strftime("%Y-%m-%d %H:%M:%S"), "library": library_path,
        "source": source,
        "identifiers_before": before_ids, "identifiers_after": after_ids,
        "author_links_before": {n: current_links.get(n, "") for n in links},
        "author_links_after": dict(links),
        "metadata_before": meta_before, "metadata_after": meta_after,
    }
    os.makedirs(log_dir, exist_ok=True)
    log_path = os.path.join(log_dir, time.strftime("cleanup-%Y%m%d-%H%M%S.json"))
    with open(log_path, "w", encoding="utf-8") as f:  # the undo log is written first
        json.dump(log, f, indent=2, ensure_ascii=False)
    if meta:  # titles and authors first, so the author links have names to attach to
        _write_meta(db, meta)
    if after_ids:
        db.set_field("identifiers", {int(b): v for b, v in after_ids.items()})
    if links:
        db.set_link_map("authors", links, only_set_if_no_existing_link=False)
    return log_path, {"identifiers": len(after_ids), "links": len(links), "metadata": len(meta)}


SOURCE_LABELS = {"cleanup": "ID and link fix", "automatic": "Automatic fix"}


def list_undo_logs(log_dir):
    """Summaries of the undo logs in a folder, newest first. Reads files only."""
    out = []
    try:
        names = [n for n in os.listdir(log_dir) if n.endswith(".json")]
    except OSError:
        return out
    for name in names:
        path = os.path.join(log_dir, name)
        try:
            with open(path, encoding="utf-8") as f:
                log = json.load(f)
        except (OSError, ValueError):
            continue
        books = set(log.get("identifiers_before", {})) | set(log.get("metadata_before", {}))
        out.append({
            "path": path,
            "created": log.get("created", ""),
            "what": SOURCE_LABELS.get(log.get("source"), "Fix"),
            "books": len(books),
            "links": len(log.get("author_links_before", {})),
            "library": log.get("library", ""),
            "undone": log.get("undone", ""),
        })
    out.sort(key=lambda r: (r["created"], r["path"]), reverse=True)
    return out


def mark_undone(log_path):
    """Record in the log that it was undone, so the list can show it."""
    with open(log_path, encoding="utf-8") as f:
        log = json.load(f)
    log["undone"] = time.strftime("%Y-%m-%d %H:%M:%S")
    with open(log_path, "w", encoding="utf-8") as f:
        json.dump(log, f, indent=2, ensure_ascii=False)


def undo_from_log(db, log_path):
    """Put back the old values. A value you changed by hand since then is left alone.
    Returns {"identifiers": n, "links": n, "skipped": [notes]}."""
    with open(log_path, encoding="utf-8") as f:
        log = json.load(f)
    skipped, restore_ids, restore_links = [], {}, {}
    for b, before in log.get("identifiers_before", {}).items():
        now = dict(db.field_for("identifiers", int(b)) or {})
        if now == log["identifiers_after"].get(b):
            restore_ids[int(b)] = before
        else:
            skipped.append(f"book {b}: identifiers changed since the cleanup")
    current = dict(db.get_link_map("authors") or {})
    for name, before in log.get("author_links_before", {}).items():
        if current.get(name, "") == log["author_links_after"].get(name):
            restore_links[name] = before or ""
        else:
            skipped.append(f"{name}: author link changed since the cleanup")
    restore_meta = {}
    for b, fields in log.get("metadata_before", {}).items():
        for field, before in fields.items():
            if _read_meta(db, int(b), field) == log["metadata_after"][b][field]:
                restore_meta.setdefault(int(b), {})[field] = before
            else:
                skipped.append(f"book {b}: {field} changed since the cleanup")
    if restore_links:  # links first: they hang on the author names being restored
        db.set_link_map("authors", restore_links, only_set_if_no_existing_link=False)
    if restore_meta:
        _write_meta(db, restore_meta)
    if restore_ids:
        db.set_field("identifiers", restore_ids)
    return {"identifiers": len(restore_ids), "links": len(restore_links),
            "metadata": len(restore_meta), "skipped": skipped}
