"""calibre interface for the Fic Keeper plugin (AO3 fics for Calibre)."""

__license__ = "GPL v3"
__copyright__ = "2026, Jennifer Lyn Parsons"

import os
import time
import traceback

from qt.core import (
    QObject, QTimer, pyqtSignal, QDesktopServices, QFileDialog, QUrl,
    QAbstractItemView, QApplication, QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
    QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMenu, QPlainTextEdit, QProgressDialog,
    QPushButton, QRadioButton, Qt, QTableWidget, QTableWidgetItem, QVBoxLayout,
    QGroupBox, QScrollArea, QTabWidget, QWidget,
)

from calibre.constants import config_dir
from calibre.gui2 import choose_files, error_dialog, info_dialog, question_dialog
from calibre.gui2.actions import InterfaceAction
from calibre.ptempfile import PersistentTemporaryDirectory

from calibre.utils.config import JSONConfig

from calibre_plugins.ao3_workskin import ao3_epub as core
from calibre_plugins.ao3_workskin import cleanup
from calibre_plugins.ao3_workskin import skins

# Saved settings: the user's own class-name lists for the library scan.
# The plugin was first named "AO3 Creator's Style". Its settings, saved styles and
# undo files stay under that folder name, so nothing is lost after the rename.
prefs = JSONConfig("plugins/AO3 Creators Style")
prefs.defaults["ignore_classes"] = ""
prefs.defaults["keep_classes"] = ""
prefs.defaults["auto_fix_dragged"] = True
# Where the Save AO3 style bookmarklet's files land (the browser's download folder).
prefs.defaults["skin_folder"] = os.path.expanduser("~/Downloads")

# The user guide on the web. Set this when the plugin is published.
GUIDE_URL = "https://github.com/jenniferlynparsons/fic-keeper/blob/main/docs/user-guide.md"

# The Calibre rule that shows an ao3: identifier as a link in Book details.
LINK_RULE_KEY, LINK_RULE_NAME = "ao3", "AO3"
LINK_RULE_TEMPLATE = "https://archiveofourown.org/works/{id}"


def link_rule_present():
    """True when Calibre has a link rule for ao3: identifiers, None if unknown."""
    try:
        from calibre.ebooks.metadata.sources.prefs import msprefs
        return bool((msprefs["id_link_rules"] or {}).get(LINK_RULE_KEY))
    except Exception:
        return None


def add_link_rule():
    """Add the AO3 link rule. Never changes a rule that is already there."""
    from calibre.ebooks.metadata.sources.prefs import msprefs
    rules = dict(msprefs["id_link_rules"] or {})
    if rules.get(LINK_RULE_KEY):
        return False
    rules[LINK_RULE_KEY] = [[LINK_RULE_NAME, LINK_RULE_TEMPLATE]]
    msprefs["id_link_rules"] = rules
    return True


BOOKMARKLET_STEPS = (
    "<ol>"
    "<li>Click <b>Copy the bookmarklet</b> below.</li>"
    "<li>In your browser, show the bookmarks bar: press <b>Ctrl+Shift+B</b> on Windows "
    "or <b>Cmd+Shift+B</b> on a Mac.</li>"
    "<li>Open any web page, for example the AO3 home page, and bookmark it to the "
    "bookmarks bar.</li>"
    "<li>Right-click the new bookmark and select <b>Edit</b>. In Safari, select "
    "<b>Edit Address</b>.</li>"
    "<li>Replace the address with the bookmarklet: press <b>Ctrl+V</b> on Windows or "
    "<b>Cmd+V</b> on a Mac.</li>"
    "<li>Change the name to <b>Save AO3 style</b>, and save.</li>"
    "</ol>"
    "<p>For each new fic: open the work on AO3, click <b>Save AO3 style</b>, download "
    "the HTML, and drag it into Calibre. The bookmarklet reads the page that you have "
    "open. It sends nothing to AO3.</p>"
)

LINK_RULE_STEPS = (
    "<p>To add it yourself: open <b>Preferences → Look &amp; feel → Book details</b>, "
    "click <b>Create rules to convert identifiers into links</b>, and add a rule. "
    "Name: <b>AO3</b>. Identifier: <b>ao3</b>. "
    "Template: <b>https://archiveofourown.org/works/{id}</b>.</p>"
)

COPY_STEPS = (
    "<ol>"
    "<li>Quit Calibre.</li>"
    "<li>Copy your Calibre library folder. On a Mac, use <b>Duplicate</b> in Finder. "
    "On Windows, copy and paste the folder in File Explorer.</li>"
    "<li>Open Calibre. Click the library button in the toolbar and select "
    "<b>Switch/create library</b>.</li>"
    "<li>Select the copy, then <b>Use the previously existing library at the new "
    "location</b>.</li>"
    "</ol>"
    "<p>When you are happy with the results, switch back to your real library.</p>"
)

PASTE_HELP = (
    "On AO3, make sure the creator's style is on. Open the page source "
    "(Ctrl+U on Windows, Cmd+Option+U on a Mac), copy all of it, and paste it here."
)


# --------------------------------------------------------------------------
# The dialog: where does the creator's style come from?
# --------------------------------------------------------------------------

class SkinDialog(QDialog):
    """Ask for the work skin: pasted page source, fetch from AO3, or none."""

    def __init__(self, parent, heading, multi=False, allow_none=False, url=""):
        super().__init__(parent)
        self.setWindowTitle("Fic Keeper")
        self.resize(640, 480)
        self.multi = multi
        lay = QVBoxLayout(self)

        head = QLabel(heading)
        head.setWordWrap(True)
        lay.addWidget(head)

        self.group = QButtonGroup(self)

        # 1. Paste
        self.rb_paste = QRadioButton("Paste the AO3 page source (or only the CSS)")
        self.group.addButton(self.rb_paste)
        lay.addWidget(self.rb_paste)
        self.text = QPlainTextEdit(self)
        self.text.setPlaceholderText(PASTE_HELP)
        lay.addWidget(self.text, 1)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        lay.addWidget(self.status)

        # 2. Fetch
        self.rb_fetch = QRadioButton(
            "Get it from AO3 (public works only; AO3 can throttle this)")
        self.group.addButton(self.rb_fetch)
        lay.addWidget(self.rb_fetch)
        self.url = QLineEdit(url, self)
        self.url.setPlaceholderText(
            "Work URL. Leave blank to read it from each file.")
        lay.addWidget(self.url)

        # 3. None (HTML import only)
        self.rb_none = None
        if allow_none:
            self.rb_none = QRadioButton(
                "No creator's style: only convert, and pack images and emoji")
            self.group.addButton(self.rb_none)
            lay.addWidget(self.rb_none)

        if multi:
            self.rb_paste.setEnabled(False)
            self.text.setEnabled(False)
            self.status.setText(
                "Pasting works for one work at a time, because each work has its "
                "own style. For several works, get the styles from AO3.")
            self.url.setEnabled(False)
            self.url.setPlaceholderText("The URL is read from each file.")
            self.rb_fetch.setChecked(True)
        else:
            clip = QApplication.clipboard().text() or ""
            if "#workskin" in clip:
                self.text.setPlainText(clip)
            self.rb_paste.setChecked(True)
            self.text.textChanged.connect(self.check_text)
            self.check_text()

        self.images_cb = QCheckBox(
            "Download images and pack them into the EPUB (so they show offline)")
        self.images_cb.setChecked(True)
        lay.addWidget(self.images_cb)
        self.emoji_cb = QCheckBox(
            "Replace emoji with small images (Kobo and many e-readers show emoji as boxes)")
        self.emoji_cb.setChecked(True)
        lay.addWidget(self.emoji_cb)

        self.group.buttonToggled.connect(self.update_enabled)
        self.update_enabled()

        bb = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    @property
    def download_images(self):
        return self.images_cb.isChecked()

    @property
    def emoji(self):
        return self.emoji_cb.isChecked()

    @property
    def mode(self):
        if self.rb_none is not None and self.rb_none.isChecked():
            return "none"
        if self.rb_fetch.isChecked():
            return "fetch"
        return "paste"

    def update_enabled(self, *args):
        if not self.multi:
            self.text.setEnabled(self.mode == "paste")
            self.url.setEnabled(self.mode == "fetch")

    def check_text(self):
        text = self.text.toPlainText()
        if not text.strip():
            self.status.setText("Paste the page source above.")
            return
        try:
            css = core.css_from_text(text)
            self.status.setText(f"Found a creator's style with {css.count('{')} rules.")
        except core.SkinError as e:
            self.status.setText(str(e).splitlines()[0])

    def accept(self):
        if self.mode == "paste":
            try:
                self.pasted_css = core.css_from_text(self.text.toPlainText())
            except core.SkinError as e:
                error_dialog(self, "No creator's style found", str(e), show=True)
                return
        super().accept()

    def raw_css(self, file_url):
        """The skin CSS (still with #workskin) for one work, or None."""
        if self.mode == "none":
            return None
        if self.mode == "paste":
            return self.pasted_css
        url = self.url.text().strip() or file_url
        if not url:
            raise core.SkinError(
                "No AO3 link found in this file. Paste the page source instead.")
        return core.extract_workskin_from_html(core.fetch_page(url))


# --------------------------------------------------------------------------
# Scan results: which books need fixing
# --------------------------------------------------------------------------

MARK_LABEL = "ao3style"


class ClassListsDialog(QDialog):
    """Two saved lists that win over the automatic rule."""

    def __init__(self, parent, auto_ignored):
        super().__init__(parent)
        self.setWindowTitle("Fic Keeper: class name lists")
        self.resize(560, 360)
        lay = QVBoxLayout(self)
        intro = QLabel(
            "The scan ignores class names that appear in many of your books, because "
            "those come from FanFicFare, AO3 or calibre. Use these lists when it gets "
            "one wrong. Separate names with commas or spaces.")
        intro.setWordWrap(True)
        lay.addWidget(intro)
        lay.addWidget(QLabel("<b>Always ignore</b> (not from creators):"))
        self.ignore = QPlainTextEdit(prefs["ignore_classes"], self)
        lay.addWidget(self.ignore)
        lay.addWidget(QLabel("<b>Never ignore</b> (real creator's styles, even if common "
                             "in your library):"))
        self.keep = QPlainTextEdit(prefs["keep_classes"], self)
        lay.addWidget(self.keep)
        if auto_ignored:
            auto = QLabel("Ignored automatically right now: " + ", ".join(sorted(auto_ignored)))
            auto.setWordWrap(True)
            lay.addWidget(auto)
        bb = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def accept(self):
        prefs["ignore_classes"] = ", ".join(sorted(core.split_class_list(self.ignore.toPlainText())))
        prefs["keep_classes"] = ", ".join(sorted(core.split_class_list(self.keep.toPlainText())))
        super().accept()


class ScanResults(QDialog):
    """A table of the books that need something. Stays open while you work."""

    COLUMNS = ["Title", "Author", "Creator's style", "Classes", "Web images", "Emoji", "Notes"]

    def __init__(self, action, results, checked, scope, common=(), cutoff=0):
        super().__init__(action.gui)
        self.action = action
        self.setWindowTitle("Fic Keeper: books to fix")
        self.resize(900, 520)
        self.setModal(False)
        lay = QVBoxLayout(self)

        groups = {
            "all": [r[0] for r in results],
            "style": [r[0] for r in results if r[3].get("needs_style") or r[3].get("not_converted")],
            "images": [r[0] for r in results if r[3].get("web_images")],
            "emoji": [r[0] for r in results if r[3].get("emoji")],
        }
        head = QLabel(
            f"Checked {checked} of {scope}. <b>{len(results)}</b> could use Fic Keeper. "
            "Double-click a row to select that book. Hover over \"likely\" to see the "
            "class names that suggest a creator's style.")
        head.setWordWrap(True)
        lay.addWidget(head)
        if common:
            shown = ", ".join(sorted(common)[:15]) + (" ..." if len(common) > 15 else "")
            ignored = QLabel(
                f"Ignored {len(common)} class name(s) found in {cutoff} or more books. "
                f"They come from FanFicFare, AO3 or calibre, not from creators: {shown}")
            ignored.setWordWrap(True)
            ignored.setToolTip(", ".join(sorted(common)))
            lay.addWidget(ignored)

        table = QTableWidget(len(results), len(self.COLUMNS), self)
        table.setHorizontalHeaderLabels(self.COLUMNS)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.verticalHeader().setVisible(False)
        for row, (book_id, title, authors, r) in enumerate(results):
            if r.get("error"):
                style, notes = "?", f"could not read: {r['error']}"
            else:
                style = ("likely" if r["needs_style"] else
                         "added" if r["styled"] else "")
                notes = "HTML download, not an EPUB yet" if r["not_converted"] else ""
            n_classes = len(r.get("style_hints") or []) if style == "likely" else ""
            cells = [title, authors, style, n_classes, r.get("web_images") or "",
                     r.get("emoji") or "", notes]
            for col, value in enumerate(cells):
                item = QTableWidgetItem()
                if isinstance(value, int):
                    item.setData(Qt.ItemDataRole.DisplayRole, value)  # sorts as a number
                else:
                    item.setText(str(value))
                if col == 0:
                    item.setData(Qt.ItemDataRole.UserRole, book_id)
                if col == 2 and r.get("style_hints"):
                    item.setToolTip("Classes in the text: " + ", ".join(r["style_hints"]))
                table.setItem(row, col, item)
        table.setSortingEnabled(True)
        hdr = table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for col in range(1, len(self.COLUMNS)):
            hdr.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        table.cellDoubleClicked.connect(self.select_book)
        self.table = table
        lay.addWidget(table, 1)

        tip = QLabel("Click a group to show those books in your library, or click "
                     "Fix these books to add styles, images and emoji to all of them. "
                     "Clear the search bar to see your whole library again.")
        tip.setWordWrap(True)
        lay.addWidget(tip)
        row = QHBoxLayout()
        for key, label in (("all", "Show all"), ("style", "Creator's style"),
                           ("images", "Web images"), ("emoji", "Emoji")):
            btn = QPushButton(f"{label} ({len(groups[key])})", self)
            btn.setEnabled(bool(groups[key]))
            btn.clicked.connect(lambda checked=False, ids=groups[key]: action.show_in_library(ids))
            row.addWidget(btn)
        row.addStretch(1)
        fix = QPushButton(f"Fix these books ({len(groups['all'])})...", self)
        fix.setToolTip("Open Add creator's styles with every book in this list.")
        fix.clicked.connect(lambda checked=False, ids=groups["all"]: action.style_books(ids))
        row.addWidget(fix)
        lists = QPushButton("Class lists...", self)
        lists.setToolTip("Choose class names to always ignore or never ignore. "
                         "The results update without a new scan.")
        lists.clicked.connect(lambda: action.edit_class_lists(common))
        row.addWidget(lists)
        report = QPushButton("Copy class report", self)
        report.setToolTip("Copy every class name found and how many books use it, "
                          "to check the results or to share them.")
        report.clicked.connect(self.copy_report)
        row.addWidget(report)
        close = QPushButton("Close", self)
        close.clicked.connect(self.close)
        row.addWidget(close)
        lay.addLayout(row)

    def copy_report(self):
        QApplication.clipboard().setText(getattr(self.action, "_last_report", "") or "")
        self.setWindowTitle("Fic Keeper: books to fix (class report copied)")

    def select_book(self, row, col):
        item = self.table.item(row, 0)
        if item is not None:
            self.action.gui.library_view.select_rows([item.data(Qt.ItemDataRole.UserRole)])


# --------------------------------------------------------------------------
# Cleanup: dry run, review, apply
# --------------------------------------------------------------------------

STATUS_LABELS = {
    "add": "will add", "fix": "will fix", "normalize": "will tidy", "same": "already right",
    "check": "check names", "conflict": "conflict", "keep": "left alone", "manual": "manual fix",
}


class CleanupDialog(QDialog):
    """The dry-run table. Nothing changes until you click Apply."""

    COLUMNS = ["Book", "Field", "Author", "Old value", "New value", "Status", "Note"]
    FILTERS = [
        ("Changes and problems", lambda r: r["status"] != "same"),
        ("Will be applied", lambda r: r["status"] in cleanup.APPLY_STATUSES),
        ("Conflicts", lambda r: r["status"] == "conflict"),
        ("Name checks", lambda r: r["status"] == "check"),
        ("Manual fixes", lambda r: r["status"] == "manual"),
        ("Everything", lambda r: True),
    ]

    def __init__(self, action, rows, scope):
        super().__init__(action.gui)
        self.action, self.rows = action, rows
        self.setWindowTitle("Fic Keeper: fix AO3 IDs and author links (preview, nothing has changed yet)")
        self.resize(1050, 600)
        lay = QVBoxLayout(self)
        s = cleanup.summarize(rows)
        c = s["counts"]
        head = QLabel(
            f"Checked {s['books']} books ({scope}). Fic Keeper read each book's file. "
            f"It sent nothing to AO3. Nothing changes until you click Apply.<br>"
            f"<b>Will apply:</b> {c.get('add', 0)} new values, {c.get('fix', 0)} fixes to "
            f"dragged-in HTML, {c.get('normalize', 0)} tidied links. <b>Needs you:</b> {c.get('conflict', 0)} conflicts, {c.get('check', 0)} "
            f"name checks, {c.get('manual', 0)} manual fixes ({s['manual_books']} books). "
            f"<b>Left alone:</b> {c.get('keep', 0)}. <b>Already right:</b> {c.get('same', 0)}.")
        head.setWordWrap(True)
        lay.addWidget(head)

        top = QHBoxLayout()
        top.addWidget(QLabel("Show:"))
        self.filter = QComboBox(self)
        for label, _ in self.FILTERS:
            self.filter.addItem(label)
        self.filter.currentIndexChanged.connect(self.fill)
        top.addWidget(self.filter)
        top.addStretch(1)
        lay.addLayout(top)

        self.table = QTableWidget(0, len(self.COLUMNS), self)
        self.table.setHorizontalHeaderLabels(self.COLUMNS)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.verticalHeader().setVisible(False)
        self.table.cellDoubleClicked.connect(self.select_book)
        hdr = self.table.horizontalHeader()
        for col in range(len(self.COLUMNS)):
            hdr.setSectionResizeMode(col, QHeaderView.ResizeMode.Interactive)
        hdr.setSectionResizeMode(len(self.COLUMNS) - 1, QHeaderView.ResizeMode.Stretch)
        lay.addWidget(self.table, 1)

        n_check = c.get("check", 0)
        self.include_check = QCheckBox(
            f"Also apply the {n_check} \"check names\" row(s). The names differ, so "
            "look at them first.", self)
        self.include_check.setEnabled(bool(n_check))
        self.include_check.toggled.connect(self.update_apply)
        lay.addWidget(self.include_check)

        row = QHBoxLayout()
        copy = QPushButton("Copy table", self)
        copy.setToolTip("Copy every row as tab-separated text (paste into a spreadsheet).")
        copy.clicked.connect(lambda: QApplication.clipboard().setText(cleanup.rows_as_tsv(rows)))
        row.addWidget(copy)
        manual_ids = sorted({r["book_id"] for r in rows if r["status"] in ("manual", "conflict")})
        show = QPushButton(f"Show manual fixes and conflicts in library ({len(manual_ids)})", self)
        show.setEnabled(bool(manual_ids))
        show.clicked.connect(lambda: action.show_in_library(manual_ids))
        row.addWidget(show)
        row.addStretch(1)
        self.apply_btn = QPushButton("Apply", self)
        self.apply_btn.clicked.connect(self.apply)
        row.addWidget(self.apply_btn)
        close = QPushButton("Close", self)
        close.clicked.connect(self.close)
        row.addWidget(close)
        lay.addLayout(row)
        self.fill()
        self.update_apply()

    def fill(self, *args):
        keep = self.FILTERS[self.filter.currentIndex()][1]
        shown = [r for r in self.rows if keep(r)]
        self.table.setSortingEnabled(False)
        self.table.setRowCount(len(shown))
        for i, r in enumerate(shown):
            values = [r["title"], r["field"], r["target"], r["old"], r["new"],
                      STATUS_LABELS.get(r["status"], r["status"]), r["note"]]
            for col, value in enumerate(values):
                item = QTableWidgetItem(str(value))
                if col == 0:
                    item.setData(Qt.ItemDataRole.UserRole, r["book_id"])
                if col in (3, 4, 6) and value:
                    item.setToolTip(str(value))
                self.table.setItem(i, col, item)
        self.table.setSortingEnabled(True)

    def update_apply(self, *args):
        idents, links, meta = cleanup.changes_to_apply(self.rows, self.include_check.isChecked())
        n = len(idents) + len(links) + sum(len(f) for f in meta.values())
        self.apply_btn.setText(f"Apply {n} change(s)")
        self.apply_btn.setEnabled(n > 0)

    def select_book(self, row, col):
        item = self.table.item(row, 0)
        if item is not None:
            self.action.gui.library_view.select_rows([item.data(Qt.ItemDataRole.UserRole)])

    def apply(self):
        idents, links, meta = cleanup.changes_to_apply(self.rows, self.include_check.isChecked())
        extra = f", and fix the metadata of {len(meta)} dragged-in book(s)" if meta else ""
        if not question_dialog(
                self, "Apply these changes?",
                f"Set {len(idents)} AO3 identifier(s) and {len(links)} author link(s){extra}? "
                "An undo log with the old values is saved first."):
            return
        log_path, n = self.action.apply_cleanup(self.rows, self.include_check.isChecked())
        self.apply_btn.setEnabled(False)
        self.setWindowTitle("Fic Keeper: AO3 IDs and author links fixed")
        info_dialog(
            self, "Changes applied",
            f"Set {n['identifiers']} identifier(s) and {n['links']} author link(s)"
            + (f", and fixed {n['metadata']} dragged-in book(s)" if n.get("metadata") else "")
            + ". To undo, use Fic Keeper > Undo ID and link fixes...",
            det_msg=f"Undo log: {log_path}", show=True, show_copy_button=True)


def _wrap(text, rich=True):
    label = QLabel(text)
    label.setWordWrap(True)
    if rich:
        label.setTextFormat(Qt.TextFormat.RichText)
    return label


class StylesDialog(QDialog):
    """Add creator's styles: shows which books have a saved style, helps you save the
    missing ones, and asks what to do for books that still have none."""

    FALLBACKS = [
        ("none", "Leave the style out (add images and emoji only)"),
        ("paste", "Paste the AO3 page source (one book only)"),
        ("fetch", "Get the style from AO3 (slow, and AO3 can block it)"),
    ]

    def __init__(self, action, ids):
        super().__init__(action.gui)
        self.action, self.ids = action, list(ids)
        self.setWindowTitle("Fic Keeper: add creator's styles")
        self.resize(780, 620)
        lay = QVBoxLayout(self)
        self.head = _wrap("")
        lay.addWidget(self.head)
        lay.addWidget(_wrap(
            "Fic Keeper makes a new EPUB with the creator's style. If a book already has "
            "an EPUB, Calibre keeps the old one as ORIGINAL_EPUB, so you can go back."))

        self.table = QTableWidget(0, 3, self)
        self.table.setHorizontalHeaderLabels(["Book", "AO3 work", "Creator's style"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.cellDoubleClicked.connect(self.open_row)
        lay.addWidget(self.table, 1)

        self.missing_box = QGroupBox("Save the missing styles", self)
        mlay = QVBoxLayout(self.missing_box)
        self.missing_label = _wrap("")
        mlay.addWidget(self.missing_label)
        row = QHBoxLayout()
        self.open_btn = QPushButton("Open next work page", self)
        self.open_btn.setToolTip("Opens one AO3 work page in your browser. Double-click a "
                                 "row to open that book's page.")
        self.open_btn.clicked.connect(self.open_next)
        check = QPushButton("Check again", self)
        check.setToolTip("Look for styles that you saved since this window opened.")
        check.clicked.connect(self.fill)
        row.addWidget(self.open_btn)
        row.addWidget(check)
        row.addStretch(1)
        mlay.addLayout(row)
        frow = QHBoxLayout()
        frow.addWidget(QLabel("For books with no saved style:"))
        self.fallback = QComboBox(self)
        for _, label in self.FALLBACKS:
            self.fallback.addItem(label)
        self.fallback.currentIndexChanged.connect(self.update_fallback)
        frow.addWidget(self.fallback, 1)
        mlay.addLayout(frow)
        self.paste = QPlainTextEdit(self)
        self.paste.setPlaceholderText(PASTE_HELP)
        self.paste.textChanged.connect(self.check_paste)
        mlay.addWidget(self.paste)
        self.paste_status = _wrap("", rich=False)
        mlay.addWidget(self.paste_status)
        self.fetch_note = _wrap(
            "Fic Keeper waits 5 seconds between works. Use this for a few books only. "
            "The bookmarklet is the better way.")
        mlay.addWidget(self.fetch_note)
        lay.addWidget(self.missing_box)

        self.images_cb = QCheckBox("Put web images into the book, so they show offline", self)
        self.images_cb.setChecked(True)
        lay.addWidget(self.images_cb)
        self.emoji_cb = QCheckBox("Change emoji to small images, so e-readers can show them", self)
        self.emoji_cb.setChecked(True)
        lay.addWidget(self.emoji_cb)

        brow = QHBoxLayout()
        brow.addStretch(1)
        cancel = QPushButton("Cancel", self)
        cancel.clicked.connect(self.reject)
        self.go_btn = QPushButton("Add styles", self)
        self.go_btn.setDefault(True)
        self.go_btn.clicked.connect(self.go)
        brow.addWidget(cancel)
        brow.addWidget(self.go_btn)
        lay.addLayout(brow)

        self.opened = set()
        self.pasted_css = None
        self.fill()
        self.update_fallback()

    @property
    def mode(self):
        return self.FALLBACKS[max(self.fallback.currentIndex(), 0)][0]

    def fill(self, *args):
        db = self.action.gui.current_db.new_api
        self.rows = []
        for i in self.ids:
            fmt = "ZIP" if db.has_format(i, "ZIP") else ("EPUB" if db.has_format(i, "EPUB") else None)
            wid = self.action._work_id_for(db, i, fmt) if fmt else None
            self.rows.append((i, db.field_for("title", i), wid, fmt))
        self.saved = self.action._saved_skins({r[2] for r in self.rows if r[2]})
        self.table.setRowCount(len(self.rows))
        for n, (i, title, wid, fmt) in enumerate(self.rows):
            if fmt is None:
                state = "no EPUB or HTML file"
            elif wid in self.saved:
                state = "saved"
            elif wid:
                state = "not saved yet"
            else:
                state = "no AO3 work ID"
            cells = [title, f"archiveofourown.org/works/{wid}" if wid else "", state]
            for c, text in enumerate(cells):
                self.table.setItem(n, c, QTableWidgetItem(text))
        usable = [r for r in self.rows if r[3]]
        self.missing = [r for r in usable if r[2] not in self.saved]
        can_save = [r for r in self.missing if r[2]]
        n_saved = len(usable) - len(self.missing)
        skipped = len(self.rows) - len(usable)
        self.head.setText(
            f"<b>Add creator's styles to {len(usable)} book(s).</b> "
            f"{n_saved} have a saved style."
            + (f" {skipped} have no EPUB or HTML file, so Fic Keeper skips them." if skipped else ""))
        if can_save:
            self.missing_label.setText(
                f"{len(can_save)} book(s) have no saved style yet. To save one, click "
                "<b>Open next work page</b>, then click <b>Save AO3 style</b> in your "
                "browser. Come back here and click <b>Check again</b>.")
        else:
            self.missing_label.setText(
                "Fic Keeper cannot look up a style for these books, because they have no "
                "AO3 work ID. Run Fix AO3 IDs and author links first, or paste the page source.")
        self.missing_box.setVisible(bool(self.missing))
        self.open_btn.setEnabled(bool(can_save))
        self.go_btn.setText(f"Add styles to {len(usable)} book(s)")
        self.go_btn.setEnabled(bool(usable))

    def update_fallback(self, *args):
        self.paste.setVisible(self.mode == "paste")
        self.paste_status.setVisible(self.mode == "paste")
        self.fetch_note.setVisible(self.mode == "fetch")
        if self.mode == "paste":
            self.check_paste()

    def check_paste(self):
        text = self.paste.toPlainText()
        if not text.strip():
            self.paste_status.setText("Paste the page source above.")
            return
        try:
            css = core.css_from_text(text)
            self.paste_status.setText(f"Found a creator's style with {css.count('{')} rules.")
        except core.SkinError as e:
            self.paste_status.setText(str(e).splitlines()[0])

    def open_row(self, row, col=0):
        wid = self.rows[row][2]
        if wid:
            self.opened.add(wid)
            QDesktopServices.openUrl(QUrl(f"https://archiveofourown.org/works/{wid}"))

    def open_next(self):
        for n, (i, title, wid, fmt) in enumerate(self.rows):
            if fmt and wid and wid not in self.saved and wid not in self.opened:
                self.table.selectRow(n)
                return self.open_row(n)
        self.opened.clear()  # every missing page was opened once: start over

    def go(self):
        if self.missing and self.mode == "paste":
            if len(self.missing) > 1:
                return error_dialog(
                    self, "One book only",
                    f"{len(self.missing)} books have no saved style, and each work has its "
                    "own style. Save their styles with the bookmarklet, or choose another "
                    "option.", show=True)
            try:
                self.pasted_css = core.css_from_text(self.paste.toPlainText())
            except core.SkinError as e:
                return error_dialog(self, "No creator's style found", str(e), show=True)
        self.accept()

    def plan(self):
        usable = [r for r in self.rows if r[3]]
        return {
            "ids": [r[0] for r in usable],
            "source": {r[0]: r[3] for r in usable},
            "wids": {r[0]: r[2] for r in usable},
            "saved": dict(self.saved),
            "mode": self.mode if self.missing else "none",
            "pasted": self.pasted_css,
            "images": self.images_cb.isChecked(),
            "emoji": self.emoji_cb.isChecked(),
        }


class SetupDialog(QDialog):
    """Getting started steps and settings. Opens only from the menu."""

    def __init__(self, action, tab=0):
        super().__init__(action.gui)
        self.action = action
        self.setWindowTitle("Fic Keeper: setup and settings")
        self.resize(720, 660)
        lay = QVBoxLayout(self)
        self.tabs = QTabWidget(self)
        self.tabs.addTab(self._start_tab(), "Getting started")
        self.tabs.addTab(self._settings_tab(), "Settings")
        self.tabs.setCurrentIndex(tab)
        lay.addWidget(self.tabs, 1)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def _scroll(self, inner):
        area = QScrollArea(self)
        area.setWidgetResizable(True)
        area.setWidget(inner)
        return area

    def _step(self, lay, title, done, body):
        box = QGroupBox(title + ("   (done)" if done else ""), self)
        blay = QVBoxLayout(box)
        blay.addWidget(_wrap(body))
        lay.addWidget(box)
        return box, blay

    def _start_tab(self):
        inner = QWidget(self)
        lay = QVBoxLayout(inner)
        lay.addWidget(_wrap(
            "Setup takes about 15 minutes, and you do it only one time. Do the steps in "
            "order. Close this window at any time. To come back, select "
            "<b>Setup and settings</b> in the Fic Keeper menu."))

        self._step(lay, "1. Install Fic Keeper", True,
                   "Fic Keeper is installed. Click the arrow next to the <b>Fic Keeper</b> "
                   "button in the toolbar to see its menu.")

        present = link_rule_present()
        box, blay = self._step(
            lay, "2. Show AO3 links in Book details", bool(present),
            "Fic Keeper saves each book's AO3 work ID. A link rule tells Calibre to show "
            "that ID as a link to the work, in Book details.")
        row = QHBoxLayout()
        self.rule_btn = QPushButton("Add the AO3 link rule", self)
        self.rule_btn.setEnabled(present is False)
        self.rule_btn.clicked.connect(self.add_rule)
        self.rule_status = QLabel(
            "Calibre already has an AO3 link rule." if present else "")
        row.addWidget(self.rule_btn)
        row.addWidget(self.rule_status, 1)
        blay.addLayout(row)
        blay.addWidget(_wrap(LINK_RULE_STEPS))

        box, blay = self._step(
            lay, "3. Add the Save AO3 style button to your browser", False,
            "The <b>Save AO3 style</b> bookmarklet saves the creator's style from the AO3 "
            "page that you have open. It works in Firefox, Chrome, Edge, Safari, and other "
            "browsers." + BOOKMARKLET_STEPS)
        row = QHBoxLayout()
        copy = QPushButton("Copy the bookmarklet", self)
        copy.clicked.connect(self.copy_bookmarklet)
        self.copy_status = QLabel("")
        row.addWidget(copy)
        row.addWidget(self.copy_status, 1)
        blay.addLayout(row)

        self._step(lay, "4. Try Fic Keeper on a copy of your library", False,
                   "Fic Keeper can change many books at one time. Try it on a copy of your "
                   "library first." + COPY_STEPS)
        if GUIDE_URL:
            guide = QPushButton("Open the user guide", self)
            guide.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(GUIDE_URL)))
            lay.addWidget(guide)
        lay.addStretch(1)
        return self._scroll(inner)

    def _settings_tab(self):
        inner = QWidget(self)
        lay = QVBoxLayout(inner)

        box = QGroupBox("Saved styles", self)
        blay = QVBoxLayout(box)
        blay.addWidget(_wrap(
            "Fic Keeper looks for the files that the Save AO3 style bookmarklet saves. "
            "This is usually your browser's download folder."))
        row = QHBoxLayout()
        self.folder = QLabel(prefs["skin_folder"])
        self.folder.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        change = QPushButton("Change folder...", self)
        change.clicked.connect(self.change_folder)
        row.addWidget(self.folder, 1)
        row.addWidget(change)
        blay.addLayout(row)
        lay.addWidget(box)

        box = QGroupBox("Drag and drop", self)
        blay = QVBoxLayout(box)
        self.auto_fix = QCheckBox("Fix AO3 HTML files that I drag into Calibre", self)
        self.auto_fix.setChecked(bool(prefs["auto_fix_dragged"]))
        self.auto_fix.toggled.connect(self.action._toggle_auto_fix)
        blay.addWidget(self.auto_fix)
        blay.addWidget(_wrap(
            "Fic Keeper sets the title, authors, tags, summary, series, AO3 work ID and "
            "author links, and adds the saved style if there is one."))
        lay.addWidget(box)

        box = QGroupBox("Check my library", self)
        blay = QVBoxLayout(box)
        blay.addWidget(_wrap(
            "The check ignores class names that are in many of your books, because they "
            "come from AO3, Calibre, or FanFicFare. If the check gets a book wrong, change "
            "these lists."))
        lists = QPushButton("Class name lists...", self)
        lists.clicked.connect(lambda: self.action.edit_class_lists(parent=self))
        row = QHBoxLayout()
        row.addWidget(lists)
        row.addStretch(1)
        blay.addLayout(row)
        lay.addWidget(box)

        plugin = getattr(self.action, "interface_action_base_plugin", None)
        version = ".".join(map(str, getattr(plugin, "version", ()) or ()))
        lay.addWidget(_wrap(
            f"Fic Keeper {version} by Jennifer Lyn Parsons. Free software under the GPL v3 "
            "license. It comes as is, with no support."))
        lay.addStretch(1)
        return self._scroll(inner)

    def add_rule(self):
        try:
            added = add_link_rule()
        except Exception as e:
            return error_dialog(self, "Could not add the rule", str(e), show=True)
        self.rule_btn.setEnabled(False)
        self.rule_status.setText(
            "Added. Click a book to see its AO3 link in Book details." if added
            else "Calibre already has an AO3 link rule.")

    def copy_bookmarklet(self):
        QApplication.clipboard().setText(skins.bookmarklet())
        self.copy_status.setText("Copied. Now do steps 2 to 6 above.")

    def change_folder(self):
        folder = QFileDialog.getExistingDirectory(
            self, "Folder where your browser saves the style files", prefs["skin_folder"])
        if folder:
            prefs["skin_folder"] = folder
            self.folder.setText(folder)


class UndoDialog(QDialog):
    """The list of past ID and link fixes. Undo one at a time."""

    COLUMNS = ["Date", "What", "Books", "Author links", "Status"]

    def __init__(self, action):
        super().__init__(action.gui)
        self.action = action
        self.setWindowTitle("Fic Keeper: undo ID and link fixes")
        self.resize(760, 440)
        lay = QVBoxLayout(self)
        lay.addWidget(_wrap(
            "Before Fic Keeper changes AO3 IDs, author links, or the details of a "
            "dragged-in fic, it saves the old values. Select a fix and click "
            "<b>Undo this fix</b>. Values that you changed since then stay as they are. "
            "(To go back to an older EPUB, use the ORIGINAL_EPUB format in Calibre.)"))
        self.table = QTableWidget(0, len(self.COLUMNS), self)
        self.table.setHorizontalHeaderLabels(self.COLUMNS)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self.table.itemSelectionChanged.connect(self.update_button)
        lay.addWidget(self.table, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        self.undo_btn = QPushButton("Undo this fix", self)
        self.undo_btn.clicked.connect(self.undo)
        close = QPushButton("Close", self)
        close.clicked.connect(self.reject)
        row.addWidget(self.undo_btn)
        row.addWidget(close)
        lay.addLayout(row)
        self.fill()

    def fill(self):
        here = os.path.normcase(self.action._library_path() or "")
        self.logs = cleanup.list_undo_logs(self.action._undo_dir())
        self.table.setRowCount(len(self.logs))
        for n, log in enumerate(self.logs):
            if log["undone"]:
                status = f"undone {log['undone'][:16]}"
            elif log["library"] and here and os.path.normcase(log["library"]) != here:
                status = "from another library"
            else:
                status = ""
            cells = [log["created"][:16], log["what"], log["books"], log["links"], status]
            for c, value in enumerate(cells):
                item = QTableWidgetItem()
                item.setData(Qt.ItemDataRole.DisplayRole, value)
                self.table.setItem(n, c, item)
        self.update_button()

    def selected(self):
        row = self.table.currentRow()
        return self.logs[row] if 0 <= row < len(self.logs) else None

    def update_button(self):
        log = self.selected()
        self.undo_btn.setEnabled(bool(log) and not log["undone"])

    def undo(self):
        log = self.selected()
        if log and not log["undone"]:
            self.action._undo_log(log["path"], parent=self)
            self.fill()


class _EventBridge(QObject):
    """calibre sends database events on a worker thread; this moves them to the GUI thread."""
    books_added = pyqtSignal(object)


class ReimportDialog(QDialog):
    """Asked when an import is a work that is already in the library."""

    def __init__(self, parent, new_title, existing_title, existing_authors, work_id, n_more):
        super().__init__(parent)
        self.setWindowTitle("AO3 work already in your library")
        self.choice, self.remember = "skip", False
        lay = QVBoxLayout(self)
        msg = QLabel(
            f"<b>{new_title}</b> is AO3 work {work_id}, which is already in your library as "
            f"<b>{existing_title}</b> by {existing_authors}."
            + (f"<br>({n_more} other book(s) in the library also have this work ID.)"
               if n_more else ""))
        msg.setWordWrap(True)
        lay.addWidget(msg)
        self.same = QCheckBox("Do the same for the rest of this import", self)
        lay.addWidget(self.same)
        row = QHBoxLayout()
        for key, label, tip in (
                ("update", "Update the existing book",
                 "Replace its EPUB. Your metadata edits stay; the old EPUB is kept "
                 "as ORIGINAL_EPUB."),
                ("new", "Add as a new book", "Keep both books."),
                ("skip", "Skip", "Do not import this file.")):
            b = QPushButton(label, self)
            b.setToolTip(tip)
            b.clicked.connect(lambda checked=False, k=key: self.pick(k))
            row.addWidget(b)
        lay.addLayout(row)

    def pick(self, key):
        self.choice, self.remember = key, self.same.isChecked()
        self.accept()


# --------------------------------------------------------------------------
# The toolbar button and its menu
# --------------------------------------------------------------------------

def _log(msg):
    """One line in calibre-debug -g output."""
    try:
        print("Fic Keeper:", msg.replace("Fic Keeper: ", ""), flush=True)
    except Exception:
        pass


class AO3WorkskinAction(InterfaceAction):
    name = "Fic Keeper"
    action_spec = ("Fic Keeper", "polish.png",
                   "Add an AO3 creator's style to the selected book", None)
    action_type = "current"
    dont_add_to = frozenset(["context-menu-device"])

    def genesis(self):
        # Plain state first, then the menu, attached to the button right away.
        # (calibre runs genesis before the library is open: no database here.)
        self._results_dialog = None
        self._last_report = ""
        self._inspected = []
        self._scan_info = (0, "")
        self._pending = set()
        self._listening_db = None
        self._bridge = None
        self._fix_timer = None
        # calibre keeps only a weak reference to a listener, so hold the bound
        # method here: a temporary one would be discarded at once.
        self._db_callback = self._db_event

        self.menu = QMenu(self.gui)
        self.qaction.setMenu(self.menu)
        self.qaction.triggered.connect(self.style_selected)
        try:
            self.menu.setToolTipsVisible(True)  # shows each item's description
        except Exception:
            pass
        m = self.create_menu_action
        m(self.menu, "fic-keeper-styles", "Add creator's styles...", icon="polish.png",
          description="Add the creator's style, web images, and emoji to the selected books.",
          triggered=self.style_selected)
        m(self.menu, "fic-keeper-ids", "Fix AO3 IDs and author links...", icon="edit-clear.png",
          description="Fill in AO3 work IDs and author links from each selected book's "
                      "file. You see every change before it happens.",
          triggered=self.cleanup_selected)
        m(self.menu, "fic-keeper-import", "Import AO3 downloads...", icon="add_book.png",
          description="Add AO3 HTML files from your computer as EPUB books.",
          triggered=self.import_html)
        m(self.menu, "fic-keeper-check", "Check my library...", icon="search.png",
          description="Find books that need a creator's style, web images, or emoji. "
                      "This changes nothing.",
          triggered=self.find_books)
        self.menu.addSeparator()
        m(self.menu, "fic-keeper-undo", "Undo ID and link fixes...", icon="edit-undo.png",
          description="Put back the AO3 IDs, author links, and book details from before "
                      "a fix.",
          triggered=self.undo_cleanup)
        self.menu.addSeparator()
        m(self.menu, "fic-keeper-setup", "Setup and settings...", icon="config.png",
          description="Setup steps, the Save AO3 style bookmarklet, and settings.",
          triggered=self.open_setup)
        if GUIDE_URL:
            m(self.menu, "fic-keeper-guide", "User guide", icon="help.png",
              description="Opens the user guide in your browser.",
              triggered=lambda: QDesktopServices.openUrl(QUrl(GUIDE_URL)))

        # Drag-ins: calibre reports new books on a worker thread. Collect them, wait
        # until calibre has finished adding (about 2 seconds of quiet), then fix them.
        try:
            self._bridge = _EventBridge()
            self._bridge.books_added.connect(self._queue_books)
            self._fix_timer = QTimer()
            self._fix_timer.setSingleShot(True)
            self._fix_timer.setInterval(2000)
            self._fix_timer.timeout.connect(self._fix_pending)
        except Exception:
            self._bridge = self._fix_timer = None  # the automatic fix is off; menus still work
            traceback.print_exc()

    def initialization_complete(self):
        """calibre has finished starting and the library is open: start listening."""
        self._listen(getattr(self.gui, "current_db", None))

    # ---- helpers ---------------------------------------------------------

    def _progress(self, total, label):
        if total < 2:
            return None
        pd = QProgressDialog(label, "Cancel", 0, total, self.gui)
        pd.setWindowModality(Qt.WindowModality.WindowModal)
        pd.setMinimumDuration(0)
        pd.setValue(0)
        return pd

    def _report(self, done, failed, what, notes=()):
        note_text = "\n\n".join(f"{t}:\n" + "\n".join(lines) for t, lines in notes)
        if failed:
            details = "\n\n".join(f"{t}:\n{e}" for t, e in failed)
            if note_text:
                details += "\n\n--- Images ---\n\n" + note_text
            error_dialog(
                self.gui, "Fic Keeper",
                f"{len(done)} {what}, {len(failed)} failed. "
                "Click 'Show details' to see why.",
                det_msg=details, show=True)
        elif done:
            msg = f"{len(done)} {what}."
            if note_text:
                msg += (" Some images or emoji could not be packed into the book. "
                        "Click 'Show details' to see which.")
            info_dialog(self.gui, "Fic Keeper", msg, det_msg=note_text,
                        show=True, show_copy_button=bool(note_text))

    @staticmethod
    def _image_notes(title, result):
        lines = [l for l in core.image_summary(result)
                 if l.startswith(("image not embedded", "emoji not replaced"))]
        return [(title, lines)] if lines else []

    # ---- dragged-in AO3 HTML: fix it as soon as calibre has added it -------

    def _toggle_auto_fix(self, on):
        prefs["auto_fix_dragged"] = bool(on)

    def _listen(self, db):
        self._listen_stop()
        self._listening_db = None
        if db is None or self._bridge is None:
            return
        try:
            db.new_api.add_listener(self._db_callback)
            self._listening_db = db
            _log("listening for dragged-in books")
        except Exception:
            traceback.print_exc()  # older calibre: use Clean up selected books instead

    def library_changed(self, db):
        self._pending.clear()
        self._listen(db)

    def shutting_down(self):
        self._listen_stop()
        return True

    def _listen_stop(self):
        try:
            if self._listening_db is not None:
                self._listening_db.new_api.remove_listener(self._db_callback)
        except Exception:
            pass

    def _db_event(self, event_type, library_id, event_data):
        """calibre calls this on its event thread as (EventType, library id, args).
        Only hand the book ids to the GUI thread."""
        try:
            name = getattr(event_type, "name", str(event_type))
            if name not in ("book_created", "format_added"):
                return
            if name == "format_added" and str(event_data[1]).upper() != "ZIP":
                return
            ids = event_data if name == "book_created" else (event_data[0],)
            ids = [int(i) for i in (ids if isinstance(ids, (list, tuple, set)) else [ids])]
            if self._bridge is not None:
                _log(f"{name} for book {ids}")
                self._bridge.books_added.emit(ids)
        except Exception:
            traceback.print_exc()

    def _queue_books(self, ids):
        if prefs["auto_fix_dragged"] and self._fix_timer is not None:
            self._pending.update(ids)
            self._fix_timer.start()  # restarts while calibre keeps adding

    def _fix_pending(self):
        ids, self._pending = sorted(self._pending), set()
        if not ids or not prefs["auto_fix_dragged"]:
            return
        db = self.gui.current_db.new_api
        try:
            # Only dragged-in HTML: a ZIP and no EPUB yet.
            ids = [i for i in ids if db.has_format(i, "ZIP") and not db.has_format(i, "EPUB")]
        except Exception:
            traceback.print_exc()
            return
        if not ids:
            _log("no dragged-in HTML among the new books; nothing to fix")
            return
        _log(f"fixing dragged-in book(s) {ids}")
        problems = self._auto_cleanup(ids)
        fixed = len(ids)
        styled = self._style_dragged(db, ids)
        try:
            self.gui.tags_view.recount()
        except Exception:
            pass
        msg = (f"Fic Keeper: fixed {fixed} dragged-in AO3 book(s)"
               + (f"; added the saved style to {styled}" if styled else "")
               + (f"; {len(problems)} item(s) need you (run Fix AO3 IDs and author links)"
                  if problems else ""))
        _log(msg)
        try:
            self.gui.status_bar.show_message(msg, 8000)
        except Exception:
            pass

    def _style_dragged(self, db, ids):
        """Build a styled EPUB for each dragged-in book that has a saved style."""
        try:
            wids = {i: self._work_id_for(db, i, "ZIP") for i in ids}
            saved = self._saved_skins(set(wids.values()))
        except Exception:
            traceback.print_exc()
            return 0
        todo = [i for i in ids if wids[i] in saved]
        if not todo:
            _log("no saved style for the dragged-in book(s)")
            return 0
        styled = 0
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            for i in todo:
                try:
                    self._style_book(db, i, "ZIP", lambda url, css=saved[wids[i]]: css)
                    styled += 1
                    _log(f"added the saved style for work {wids[i]} to book {i}")
                except Exception:
                    traceback.print_exc()
        finally:
            QApplication.restoreOverrideCursor()
        try:
            self.gui.library_view.model().refresh_ids(todo)
        except Exception:
            pass
        return styled

    @staticmethod
    def _url_from_identifiers(identifiers):
        """The work URL from the ao3: identifier (or an AO3 url: identifier)."""
        wid, _ = cleanup.work_id_from_identifiers(identifiers)
        return f"https://archiveofourown.org/works/{wid}" if wid else ""

    def _undo_dir(self):
        return os.path.join(config_dir, "plugins", "AO3 Creators Style", "undo")

    def _library_path(self):
        path = getattr(self.gui.current_db, "library_path", "")
        return path if isinstance(path, str) else ""

    # ---- saved styles (from the Save AO3 style bookmarklet) ----------------

    def _skin_store(self):
        return skins.SkinStore(
            os.path.join(config_dir, "plugins", "AO3 Creators Style", "skins"),
            [prefs["skin_folder"]])

    def _saved_skins(self, work_ids):
        """{work_id: css} for the works that have a saved creator's style.
        Picks up new files from the saved-styles folder first."""
        store = self._skin_store()
        try:
            new = store.collect()
            if new:
                _log(f"picked up saved styles for work(s) {new}")
            for name, why in store.problems:
                _log(f"skipped {name}: {why}")
        except Exception:
            traceback.print_exc()
        found = {}
        for wid in work_ids:
            css = store.get(wid) if wid else None
            if css:
                found[wid] = css
        return found

    def _work_id_for(self, db, book_id, fmt=None):
        wid, _ = cleanup.work_id_from_identifiers(db.field_for("identifiers", book_id))
        if wid or not fmt:
            return wid
        try:
            return cleanup.read_book_info(db.format_abspath(book_id, fmt), fmt)["work_id"]
        except Exception:
            return None

    def open_setup(self, tab=0):
        SetupDialog(self, tab).exec()

    def apply_cleanup(self, rows, include_check=False, source="cleanup"):
        db = self.gui.current_db.new_api
        log_path, n = cleanup.apply_changes(db, rows, self._undo_dir(), include_check,
                                            self._library_path(), source=source)
        self.gui.library_view.model().refresh_ids(sorted({r["book_id"] for r in rows}))
        return log_path, n

    def _auto_cleanup(self, ids):
        """After an import: set the safe changes, return the rows that need you."""
        if not ids:
            return []
        db = self.gui.current_db.new_api
        try:
            rows = cleanup.plan_cleanup(cleanup.books_from_db(db, ids),
                                        db.get_link_map("authors"))
            self.apply_cleanup(rows, source="automatic")
        except Exception as e:  # never undo a finished import or styling job
            traceback.print_exc()
            return [{"title": "AO3 IDs and author links", "field": "", "target": "",
                     "note": f"not set ({e}). Run Fix AO3 IDs and author links later.",
                     "status": "manual"}]
        return [r for r in rows if r["status"] in ("conflict", "check", "manual")]

    # ---- 1. add style to EPUBs already in the library ----------------------

    def style_selected(self):
        view = self.gui.library_view
        rows = view.selectionModel().selectedRows()
        if not rows:
            return error_dialog(self.gui, "No book selected",
                                "Select one or more books first.", show=True)
        self.style_books([view.model().id(r) for r in rows])

    def style_books(self, ids):
        if not ids:
            return
        dlg = StylesDialog(self, ids)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        self._run_styles(dlg.plan())

    def _run_styles(self, plan):
        """Style each book: its saved style first, then the window's choice for the rest."""
        db = self.gui.current_db.new_api
        ids = plan["ids"]

        def fetch(url):
            if not url:
                raise core.SkinError(
                    "No AO3 link found in this book. Save its style with the bookmarklet.")
            return core.extract_workskin_from_html(core.fetch_page(url))

        done, failed, notes, from_zip = [], [], [], []
        used_saved, fetched = 0, 0
        progress = self._progress(len(ids), "Adding creator's styles...")
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            for n, book_id in enumerate(ids):
                title = db.field_for("title", book_id)
                if progress:
                    if progress.wasCanceled():
                        break
                    progress.setLabelText(f"{title}...")
                    progress.setValue(n)
                QApplication.processEvents()
                try:
                    css = plan["saved"].get(plan["wids"].get(book_id))
                    if css is not None:
                        get_raw = lambda url, css=css: css
                    elif plan["mode"] == "paste":
                        get_raw = lambda url, css=plan["pasted"]: css
                    elif plan["mode"] == "fetch":
                        if fetched:
                            time.sleep(5)  # be polite to AO3 between works
                        fetched += 1
                        get_raw = fetch
                    else:
                        get_raw = lambda url: None
                    r = self._style_book(db, book_id, plan["source"][book_id], get_raw,
                                         plan["images"], plan["emoji"])
                    done.append(title)
                    used_saved += css is not None
                    notes += self._image_notes(title, r)
                    if plan["source"][book_id] == "ZIP":
                        from_zip.append(book_id)
                except Exception as e:
                    failed.append((title, str(e)))
        finally:
            QApplication.restoreOverrideCursor()
            if progress:
                progress.close()

        # New arrivals (dragged-in HTML): set the AO3 identifier and author links.
        for r in self._auto_cleanup(from_zip):
            notes.append((r["title"], [f"{r['field']} {r['target']}: {r['note']}".strip()]))
        self.gui.library_view.model().refresh_ids(ids)
        what = "book(s) done"
        if used_saved:
            what += f" ({used_saved} with a saved style)"
        self._report(done, failed, what, notes)

    def _style_book(self, db, book_id, fmt, get_raw, download_images=True, emoji=True):
        """Build (from a ZIP) or patch (an EPUB) one book's EPUB with the style that
        get_raw(work_url) returns (None = no style). Returns the build result."""
        src = out = None
        try:
            src = db.format(book_id, fmt, as_path=True)
            id_url = self._url_from_identifiers(db.field_for("identifiers", book_id))
            out = src + ".new.epub"
            if fmt == "ZIP":
                inner, page = core.html_from_zip(src)
                m = core.AO3_WORK_RE.search(page)
                file_url = id_url or (
                    f"https://archiveofourown.org/works/{m.group(1)}" if m else "")
                raw = get_raw(file_url)
                css = core.skin_keep_scope(raw) if raw else None
                r = core.build_epub(
                    src, out, css, page,
                    local_reader=core.local_reader_for_zip(src, inner),
                    download_images=download_images, emoji=emoji)
            else:
                raw = get_raw(id_url or core.find_work_url(src))
                css = core.clean_css(raw) if raw else None
                r = core.apply_skin(src, out, css, download_images=download_images,
                                    emoji=emoji)
            if db.has_format(book_id, "EPUB"):
                try:
                    db.save_original_format(book_id, "EPUB")
                except Exception:
                    pass  # an ORIGINAL_EPUB already exists; keep that one
            db.add_format(book_id, "EPUB", out, replace=True, run_hooks=False)
            return r
        finally:
            for p in (src, out):
                if p and os.path.exists(p):
                    os.remove(p)

    # ---- 2. import AO3 HTML downloads as styled EPUBs ----------------------

    def import_html(self):
        paths = choose_files(
            self.gui, "ao3-workskin-import-html", "Choose AO3 HTML downloads",
            filters=[("AO3 HTML downloads", ["html", "htm"])],
            all_files=False, select_only_single_file=False)
        if not paths:
            return

        pages, embedded, needs_skin = {}, {}, []
        for p in paths:
            with open(p, encoding="utf-8", errors="replace") as f:
                pages[p] = f.read()
            try:
                embedded[p] = core.extract_workskin_from_html(pages[p])
            except core.SkinError:
                needs_skin.append(p)
        page_wid = {}
        for p in needs_skin:
            m = core.AO3_WORK_RE.search(pages[p])
            page_wid[p] = m.group(1) if m else None
        saved = self._saved_skins(set(page_wid.values()))
        for p in list(needs_skin):
            if page_wid[p] in saved:
                embedded[p] = saved[page_wid[p]]
                needs_skin.remove(p)

        dlg = None
        if needs_skin:
            if len(needs_skin) == 1:
                heading = f"Import <b>{os.path.basename(needs_skin[0])}</b>."
                m = core.AO3_WORK_RE.search(pages[needs_skin[0]])
                url = f"https://archiveofourown.org/works/{m.group(1)}" if m else ""
            else:
                heading = f"Import <b>{len(needs_skin)} HTML downloads</b>."
                url = ""
            heading += ("<br>Tip: click <b>Save AO3 style</b> on the work page before you "
                        "import, and Fic Keeper adds the style for you.")
            dlg = SkinDialog(self.gui, heading, multi=len(needs_skin) > 1,
                             allow_none=True, url=url)
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return

        tdir = PersistentTemporaryDirectory("_ao3_workskin")
        built, failed, notes, fetched = [], [], [], 0
        built_names = {}
        download_images = dlg.download_images if dlg is not None else True
        emoji = dlg.emoji if dlg is not None else True
        progress = self._progress(len(paths), "Building EPUBs...")
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            for n, p in enumerate(paths):
                name = os.path.basename(p)
                if progress:
                    if progress.wasCanceled():
                        break
                    progress.setLabelText(f"{name}...")
                    progress.setValue(n)
                QApplication.processEvents()
                try:
                    if p in embedded:
                        raw = embedded[p]
                    else:
                        if dlg.mode == "fetch" and fetched:
                            time.sleep(5)
                        m = core.AO3_WORK_RE.search(pages[p])
                        file_url = f"https://archiveofourown.org/works/{m.group(1)}" if m else ""
                        raw = dlg.raw_css(file_url)
                        fetched += dlg.mode == "fetch"
                    css = core.skin_keep_scope(raw) if raw else None
                    out = os.path.join(tdir, os.path.splitext(name)[0] + ".epub")
                    r = core.build_epub(p, out, css, pages[p],
                                        download_images=download_images, emoji=emoji)
                    built.append(out)
                    built_names[out] = name
                    notes += self._image_notes(name, r)
                except Exception as e:
                    failed.append((name, str(e)))
        finally:
            QApplication.restoreOverrideCursor()
            if progress:
                progress.close()

        added, updated, skipped = self._intake(built, built_names, notes) if built else ([], [], [])
        summary = f"{len(added)} added, {len(updated)} updated"
        if skipped:
            summary += f", {len(skipped)} skipped"
        if failed or notes:
            self._report(added + updated, failed, f"EPUB(s) imported ({summary})", notes)
        elif built:
            info_dialog(self.gui, "Fic Keeper",
                        f"Imported: {summary}. AO3 IDs and author links are set.",
                        show=True, show_copy_button=False)

    def _intake(self, paths, names, notes):
        """Add built EPUBs. A work already in the library (same AO3 work ID) asks
        each time. Then set the AO3 identifier and author links. No AO3 requests."""
        from calibre.ebooks.metadata.meta import get_metadata
        db = self.gui.current_db.new_api
        index = {}
        for book_id, idents in db.all_field_for("identifiers", db.all_book_ids()).items():
            wid, _ = cleanup.work_id_from_identifiers(idents)
            if wid:
                index.setdefault(wid, []).append(book_id)
        added, updated, skipped, remembered = [], [], [], None
        for n, path in enumerate(paths):
            name = names.get(path, os.path.basename(path))
            wid = cleanup.read_book_info(path)["work_id"]
            existing = index.get(wid, []) if wid else []
            choice = "new"
            if existing:
                choice = remembered
                if choice is None:
                    target = existing[0]
                    dlg = ReimportDialog(
                        self.gui, name, db.field_for("title", target),
                        " & ".join(db.field_for("authors", target) or ()), wid,
                        len(existing) - 1)
                    dlg.exec()
                    choice = dlg.choice
                    if dlg.remember:
                        remembered = choice
            try:
                if choice == "update":
                    target = existing[0]
                    if db.has_format(target, "EPUB"):
                        try:
                            db.save_original_format(target, "EPUB")
                        except Exception:
                            pass  # an ORIGINAL_EPUB already exists; keep that one
                    db.add_format(target, "EPUB", path, replace=True, run_hooks=False)
                    updated.append(target)
                elif choice == "new":
                    with open(path, "rb") as f:
                        mi = get_metadata(f, "epub")
                    ids, _ = db.add_books([(mi, {"EPUB": path})], add_duplicates=True)
                    added += list(ids)
                    if wid:
                        index.setdefault(wid, []).extend(ids)
                else:
                    skipped.append(name)
            except Exception as e:
                notes.append((name, [f"could not import: {e}"]))
        model = self.gui.library_view.model()
        if added:
            model.books_added(len(added))
            try:
                self.gui.tags_view.recount()
            except Exception:
                pass
        for r in self._auto_cleanup(added + updated):
            notes.append((r["title"], [f"{r['field']} {r['target']}: {r['note']}".strip()]))
        model.refresh_ids(added + updated)
        return added, updated, skipped

    # ---- 3. find books that need fixing (reads only, changes nothing) ----

    def find_books(self):
        view = self.gui.library_view
        model = view.model()
        rows = view.selectionModel().selectedRows()
        if len(rows) > 1:
            ids = [model.id(r) for r in rows]
            scope = f"the {len(ids)} selected books"
        else:
            ids = [model.id(r) for r in range(model.rowCount(None))]
            scope = f"the {len(ids)} books in the current view"
        if not ids:
            return error_dialog(self.gui, "No books", "There are no books to check.", show=True)

        db = self.gui.current_db.new_api
        inspected, checked = [], 0
        progress = QProgressDialog(f"Checking {scope}...", "Stop", 0, len(ids), self.gui)
        progress.setWindowModality(Qt.WindowModality.WindowModal)
        progress.setMinimumDuration(0)
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            for n, book_id in enumerate(ids):
                if progress.wasCanceled():
                    break
                progress.setValue(n)
                if n % 5 == 0:
                    QApplication.processEvents()
                fmt = ("EPUB" if db.has_format(book_id, "EPUB") else
                       "ZIP" if db.has_format(book_id, "ZIP") else None)
                if fmt is None:
                    continue
                path = db.format_abspath(book_id, fmt)  # the library file itself, read only
                if not path:
                    continue
                checked += 1
                try:
                    r = core.inspect_file(path)
                except Exception as e:
                    r = {"error": str(e)}
                inspected.append((book_id, r))
        finally:
            QApplication.restoreOverrideCursor()
            progress.close()

        self._inspected = []
        for book_id, r in inspected:
            authors = db.field_for("authors", book_id) or ()
            self._inspected.append((book_id, db.field_for("title", book_id),
                                    " & ".join(authors), r))
        self._scan_info = (checked, scope)
        self._show_scan_results()

    def _show_scan_results(self):
        """Apply the filters to the last scan and show the table (no new scan)."""
        checked, scope = self._scan_info
        always = core.split_class_list(prefs["ignore_classes"])
        never = core.split_class_list(prefs["keep_classes"])
        all_results = [r for _, _, _, r in self._inspected if not r.get("error")]
        # Class names found in many books come from FanFicFare, AO3 or calibre.
        common, _, cutoff = core.common_classes(all_results, always_ignore=always,
                                                never_ignore=never)
        results = []
        for book_id, title, authors, r in self._inspected:
            if not r.get("error"):
                core.apply_common_filter(r, common)
            if r.get("error") or r.get("needs_any"):
                results.append((book_id, title, authors, r))
        self._last_report = core.class_report(all_results, always, never)

        if self._results_dialog is not None:
            self._results_dialog.close()
            self._results_dialog = None
        if not results:
            return info_dialog(
                self.gui, "Fic Keeper",
                f"Checked {checked} EPUB/ZIP books in {scope}. None of them need fixing.",
                show=True, show_copy_button=False)
        self._results_dialog = ScanResults(self, results, checked, scope, common, cutoff)
        self._results_dialog.show()

    def edit_class_lists(self, auto_ignored=(), parent=None):
        parent = parent or self._results_dialog or self.gui
        if ClassListsDialog(parent, auto_ignored).exec() == QDialog.DialogCode.Accepted:
            if self._inspected:  # a check ran this session: update its results
                self._show_scan_results()

    def show_in_library(self, ids):
        """Show only these books, using a calibre mark (search: marked:ao3style)."""
        db = self.gui.current_db
        try:
            marks = {k: v for k, v in dict(db.data.marked_ids).items() if v != MARK_LABEL}
            marks.update({i: MARK_LABEL for i in ids})
            db.data.set_marked_ids(marks)
            self.gui.search.set_search_string(f"marked:{MARK_LABEL}")
        except Exception:
            # Older calibre: search by id instead.
            self.gui.search.set_search_string(" or ".join(f"id:{i}" for i in ids))


    # ---- 4. cleanup: AO3 identifiers and author links (offline) ----------

    def cleanup_selected(self):
        view = self.gui.library_view
        rows = view.selectionModel().selectedRows()
        if not rows:
            return error_dialog(
                self.gui, "No books selected",
                "Select the books to fix first. Ctrl+A on Windows or Cmd+A on a Mac "
                "selects every book in the current view.", show=True)
        ids = [view.model().id(r) for r in rows]
        db = self.gui.current_db.new_api
        progress = QProgressDialog(f"Reading {len(ids)} book file(s)...", "Stop", 0,
                                   len(ids), self.gui)
        progress.setWindowModality(Qt.WindowModality.WindowModal)
        progress.setMinimumDuration(0)

        def tick(n, title):
            progress.setValue(n)
            if n % 5 == 0:
                QApplication.processEvents()
            return progress.wasCanceled()

        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            books = cleanup.books_from_db(db, ids, tick)
            plan = cleanup.plan_cleanup(books, db.get_link_map("authors"))
        finally:
            QApplication.restoreOverrideCursor()
            progress.close()
        scope = f"{len(books)} of {len(ids)} selected" if len(books) < len(ids) else "selected"
        self._cleanup_dialog = CleanupDialog(self, plan, scope)
        self._cleanup_dialog.show()

    def undo_cleanup(self):
        if not cleanup.list_undo_logs(self._undo_dir()):
            return info_dialog(
                self.gui, "Nothing to undo",
                "Fic Keeper has not changed any AO3 IDs or author links in this Calibre "
                "yet.", show=True, show_copy_button=False)
        UndoDialog(self).exec()

    def _undo_log(self, path, parent=None):
        import json
        parent = parent or self.gui
        try:
            with open(path, encoding="utf-8") as f:
                log = json.load(f)
            lib = log.get("library", "")
            here = self._library_path()
            if lib and here and os.path.normcase(lib) != os.path.normcase(here):
                if not question_dialog(
                        parent, "Different library",
                        f"This fix was made in another library ({lib}). Undo it here anyway?"):
                    return
            res = cleanup.undo_from_log(self.gui.current_db.new_api, path)
            cleanup.mark_undone(path)
        except Exception as e:
            return error_dialog(parent, "Undo failed", str(e), show=True)
        ids = {int(b) for b in log.get("identifiers_before", {})}
        ids |= {int(b) for b in log.get("metadata_before", {})}
        self.gui.library_view.model().refresh_ids(sorted(ids))
        msg = (f"Put back {res['identifiers']} AO3 ID(s) and {res['links']} author link(s)"
               + (f", and the details of {res['metadata']} book(s)" if res.get("metadata") else "")
               + ".")
        if res["skipped"]:
            msg += f" Left {len(res['skipped'])} alone, because you changed them after the fix."
        info_dialog(parent, "Fix undone", msg, det_msg="\n".join(res["skipped"]),
                    show=True, show_copy_button=bool(res["skipped"]))
