"""Fic Keeper: AO3 fics for Calibre. A calibre plugin.

Adds an AO3 creator's style (work skin) to EPUBs in your library, and imports
AO3 HTML downloads as EPUBs with the creator's style included.

The real work happens in ao3_epub.py, which is also a standalone command-line
script. This plugin only adds the calibre interface around it.
"""

__license__ = "GPL v3"
__copyright__ = "2026, Jennifer Lyn Parsons"

from calibre.customize import InterfaceActionBase


class AO3WorkskinPlugin(InterfaceActionBase):
    name = "Fic Keeper"
    description = (
        "AO3 fics for Calibre, offline: add creator's styles (work skins), "
        "build EPUBs from AO3 HTML downloads, pack images and emoji, and set AO3 work "
        "IDs and author links from each book's preface."
    )
    supported_platforms = ["windows", "osx", "linux"]
    author = "Jennifer Lyn Parsons"
    version = (0, 10, 0)
    minimum_calibre_version = (6, 0, 0)
    actual_plugin = "calibre_plugins.ao3_workskin.ui:AO3WorkskinAction"

    def is_customizable(self):
        return False
