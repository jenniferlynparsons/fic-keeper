"""Build the Fic Keeper plugin zip that Calibre installs.

Run from the repository folder:  python3 build.py
The zip goes to dist/fic_keeper_plugin.zip.
"""

import os
import re
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.join(HERE, "plugin")
FILES = ["__init__.py", "ui.py", "ao3_epub.py", "cleanup.py", "skins.py",
         "plugin-import-name-ao3_workskin.txt"]


def main():
    init = open(os.path.join(PLUGIN, "__init__.py"), encoding="utf-8").read()
    version = ".".join(re.search(r"version = \((\d+), (\d+), (\d+)\)", init).groups())
    os.makedirs(os.path.join(HERE, "dist"), exist_ok=True)
    out = os.path.join(HERE, "dist", "fic_keeper_plugin.zip")
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name in FILES:
            z.write(os.path.join(PLUGIN, name), name)
        z.write(os.path.join(HERE, "LICENSE"), "LICENSE")
    print(f"Built Fic Keeper {version}: {out}")


if __name__ == "__main__":
    main()
