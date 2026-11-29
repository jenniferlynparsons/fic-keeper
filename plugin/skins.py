"""Saved creator's styles: the files the browser bookmarklet saves.

The bookmarklet saves ao3-skin-<work_id>.css (Firefox adds "(1)" to repeats).
The plugin copies each one into its own store, <store>/<work_id>.css, so a
cleared-out Downloads folder loses nothing. No network access here.
"""

__license__ = "GPL v3"
__copyright__ = "2026, Jennifer Lyn Parsons"

import os
import re
import shutil

# Repeat downloads: Firefox "(1)", Chrome and Edge " (1)", others "-1" or " 2".
FILE_RE = re.compile(r"^ao3-skin-(\d+)(?:\s*\(\d+\)|[-_ ]\d+)?\.css$", re.I)
STORE_RE = re.compile(r"^(\d+)\.css$")


def _looks_like_skin(text):
    return "#workskin" in text and "{" in text


def _read(path):
    with open(path, encoding="utf-8", errors="replace") as f:
        return f.read()


class SkinStore:
    def __init__(self, store_dir, inbox_dirs=()):
        self.store_dir = store_dir
        self.inbox_dirs = [d for d in inbox_dirs if d]
        self.problems = []  # (file name, reason) from the last collect()

    def _store_path(self, work_id):
        return os.path.join(self.store_dir, f"{work_id}.css")

    def collect(self):
        """Copy new or newer ao3-skin-<id>.css files from the inbox folders
        into the store. Return the work IDs that were added or updated.
        Files in the inbox folders are left where they are."""
        self.problems = []
        newest = {}
        for d in self.inbox_dirs:
            try:
                names = os.listdir(d)
            except OSError as e:
                self.problems.append((d, f"could not read the folder ({e.strerror or e})"))
                continue
            for name in names:
                m = FILE_RE.match(name)
                if not m:
                    continue
                path = os.path.join(d, name)
                try:
                    mtime = os.path.getmtime(path)
                except OSError:
                    continue
                wid = m.group(1)
                if wid not in newest or mtime > newest[wid][0]:
                    newest[wid] = (mtime, path)
        changed = []
        for wid, (mtime, path) in sorted(newest.items()):
            dest = self._store_path(wid)
            if os.path.exists(dest) and os.path.getmtime(dest) >= mtime:
                continue
            try:
                text = _read(path)
            except OSError as e:
                self.problems.append((os.path.basename(path), f"could not read it ({e})"))
                continue
            if not _looks_like_skin(text):
                self.problems.append((os.path.basename(path), "no #workskin rules in it"))
                continue
            os.makedirs(self.store_dir, exist_ok=True)
            shutil.copy2(path, dest)
            changed.append(wid)
        return changed

    def get(self, work_id):
        """The saved CSS (still scoped to #workskin) for a work, or None."""
        if not work_id:
            return None
        path = self._store_path(str(work_id))
        if not os.path.exists(path):
            return None
        text = _read(path)
        return text if _looks_like_skin(text) else None

    def has(self, work_id):
        return bool(work_id) and os.path.exists(self._store_path(str(work_id)))

    def ids(self):
        try:
            return {m.group(1) for m in map(STORE_RE.match, os.listdir(self.store_dir)) if m}
        except OSError:
            return set()


# ---------------------------------------------------------------------------
# The Firefox bookmarklet. It reads the style that is already in the open
# page and saves it as a file: it makes no request to AO3.
# ---------------------------------------------------------------------------

BOOKMARKLET_SOURCE = r"""
(function () {
  var host = /(^|\.)(archiveofourown\.(org|com|net)|ao3\.org)$/;
  var m = location.pathname.match(/\/works\/(\d+)/);
  if (!host.test(location.hostname) || !m) {
    alert("Save AO3 style: open an AO3 work page first.");
    return;
  }
  var id = m[1];
  var css = Array.prototype.map.call(document.querySelectorAll("style"),
      function (s) { return s.textContent; })
    .filter(function (t) { return t.indexOf("#workskin") > -1; })
    .join("\n\n")
    .replace(/^\s*<!--/, "").replace(/-->\s*$/, "").trim();
  if (!css) {
    alert("Save AO3 style: this work has no creator's style on the page.\n\n"
      + "If AO3 shows a \"Show Creator's Style\" button, click it and try again.");
    return;
  }
  if (/&(gt|lt|amp|quot|#\d+);/.test(css)) {
    var d = document.createElement("textarea");
    d.innerHTML = css;
    css = d.value;
  }
  function text(sel) {
    var e = document.querySelector(sel);
    return e ? e.textContent.replace(/\s+/g, " ").trim() : "";
  }
  var head = "/* AO3 work " + id + ": " + text("h2.title") + " by " + text("h3.byline")
    + "\n   https://archiveofourown.org/works/" + id
    + "\n   Saved " + new Date().toLocaleDateString("en-CA") + " by the Save AO3 style bookmarklet. */\n\n";
  head = head.replace(/\*\/(?!\n\n$)/g, "* /");
  var url = URL.createObjectURL(new Blob([head + css + "\n"], {type: "text/css"}));
  var a = document.createElement("a");
  a.href = url;
  a.download = "ao3-skin-" + id + ".css";
  document.body.appendChild(a);
  a.click();
  setTimeout(function () { URL.revokeObjectURL(url); a.remove(); }, 2000);
})();
"""


def bookmarklet():
    """The javascript: URL to paste into a bookmark's URL field."""
    lines = []
    for line in BOOKMARKLET_SOURCE.strip().splitlines():
        line = line.strip()
        if line:
            lines.append(line)
    from urllib.parse import quote
    return "javascript:" + quote(" ".join(lines), safe="(){}[];:,.!?'=+-*/<>|&^$@~_")
