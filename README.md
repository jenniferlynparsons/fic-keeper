# Fic Keeper: AO3 fics for Calibre

Fic Keeper is a Calibre plugin for fanfic from Archive of Our Own (AO3). It turns AO3 HTML downloads into clean EPUB books. It keeps the creator's style, packs images and emoji into the book, and fills in metadata from the fic itself.

The plugin reads your files and does not send requests to AO3. AO3 limits automated traffic, and that is a main reason FanFicFare stopped working for many people. This plugin is built to stay out of that problem.

> **Note:** This plugin follows one person's way of keeping a fanfic library. Read [How this plugin is opinionated](#how-this-plugin-is-opinionated) before you use it on your own library.

## What the plugin does

- **Keeps the creator's style.** AO3 creators can add a style (a "work skin") to a work, for example text-message bubbles or social media posts. AO3 HTML downloads do not include this style. The plugin adds it back.
- **Saves the style from your browser.** A bookmarklet saves the style from the AO3 page you already have open. The plugin then finds the saved file and uses it.
- **Builds EPUB books from AO3 HTML downloads.** It makes chapters and a table of contents.
- **Packs images into the book.** Images that link to other websites go into the EPUB, so they show when you read offline.
- **Shows emoji on e-readers.** Many e-readers, Kobo included, show emoji as empty boxes. The plugin replaces each emoji with a small image.
- **Fixes fics that you drag into Calibre.** Calibre gives a dragged-in HTML file a long title and the author "Unknown." The plugin sets the correct title, authors, tags, summary, and series.
- **Adds AO3 work IDs and author links.** Each book gets its AO3 work ID, and each author gets a link to their AO3 page.
- **Finds books that need help.** A library scan finds books that probably have a creator's style, web images, or emoji.
- **Lets you check before it changes anything.** Cleanup shows every change in a table first. It writes an undo file before it applies the changes.

## How this plugin is opinionated

The plugin makes choices that fit one library. These choices may not fit yours. The table shows each choice and where it applies.

| Choice | What the plugin does |
| --- | --- |
| No AO3 requests | The plugin reads only your files. The one exception is "Get it from AO3" in the style dialog, and you must select it yourself. |
| AO3 HTML downloads | The plugin expects HTML downloads from AO3. It also works with EPUB books that are already in your library. |
| Work ID | The plugin stores the AO3 work ID as the identifier `ao3:<work id>`. It leaves `url:` identifiers from FanFicFare in place and reads them if no `ao3:` identifier exists. |
| Author names | The plugin writes authors as AO3 shows them in the byline: `pseud (username)`, or `username` when the two are the same. |
| Author links | Each author gets a link to `https://archiveofourown.org/users/<username>/pseuds/<pseud>`. The plugin changes existing AO3 links to this form. It does not change links to other websites. |
| Anonymous works | Anonymous and orphan_account authors get no link. |
| Two authors, one name | If one Calibre author name matches two AO3 accounts, the plugin shows a conflict. It never chooses one for you. |
| Tags | For a dragged-in fic, all AO3 tags become Calibre tags: rating, warnings, category, fandom, relationships, characters, and additional tags. The plugin adds tags only when the book has no tags yet. |
| Publisher | For a dragged-in fic, the publisher becomes "Archive of Our Own" when the field is empty. |
| Titles you edited | The plugin changes a title only when it still has the long form that Calibre gives to dragged-in HTML. |
| Old EPUB files | When the plugin replaces an EPUB, Calibre keeps the old file as ORIGINAL_EPUB. |
| Same work again | When you import a work that is already in your library, the plugin asks what to do each time. |
| Emoji | The plugin always uses Twemoji images, so emoji look the same on every reader. |
| Browser | The bookmarklet works in any current browser. It was tested in Firefox. |

If you keep your library in a different way, change these rules in the code before you run a cleanup on your library. The code that sets each rule is in `cleanup.py` and `ui.py`.

## Support

Fic Keeper comes as is, and there is no support. The [user guide](docs/user-guide.md) has solutions to the most common problems. You are welcome to change the code for your own library.

## Requirements

- Calibre 6.0 or later. The plugin was tested on Calibre 9.18.
- Windows or macOS.
- A web browser, for example Firefox, Chrome, Edge, or Safari. You use it for the Save AO3 style bookmarklet.

## Install

1. Download `fic_keeper_plugin.zip` from the [Releases page](https://github.com/jenniferlynparsons/fic-keeper/releases).
2. In Calibre, open **Preferences → Plugins**.
3. Click **Load plugin from file** and select the zip file.
4. Restart Calibre.
5. Add the **Fic Keeper** button to a toolbar if Calibre does not add it for you.

For the setup steps after you install, read the [user guide](docs/user-guide.md).

## Quick start

1. In the Fic Keeper menu, click **Setup and settings**. Follow the steps on the **Getting started** tab. They add the Save AO3 style bookmarklet to your browser.
2. Open an AO3 work in your browser. Click **Save AO3 style**.
3. Download the work as HTML.
4. Drag the HTML file into Calibre.

After a few seconds, the book has its title, authors, tags, AO3 ID, author links, and a styled EPUB.

## Network use

The plugin connects to these websites:

| Website | When |
| --- | --- |
| AO3 | Only when you select "Get the style from AO3" in the Add creator's styles window, or when you open a work page from the plugin. |
| Image hosts | When it packs images that a fic links to. You can turn this off in the Add creator's styles window. |
| cdn.jsdelivr.net | When it gets Twemoji images. The plugin keeps a copy of each image, so it gets each one only once. |

The Save AO3 style bookmarklet does not send anything to AO3. It reads the page that is open in your browser.

## Safety

- Test the plugin on a copy of your library first. The user guide tells you how to make a copy.
- **Fix AO3 IDs and author links** shows every change first. Nothing changes until you click **Apply**.
- Before each fix, the plugin saves the old values. **Undo ID and link fixes** puts them back. It does not change values that you edited after the fix.
- When the plugin replaces an EPUB, Calibre keeps the old file as ORIGINAL_EPUB.

## Standalone script

`plugin/ao3_epub.py` also works from the command line, without Calibre. It builds or updates an EPUB from an AO3 HTML download or an EPUB file.

```
python3 plugin/ao3_epub.py "My Fic.html" --css skin.css
python3 plugin/ao3_epub.py "My Fic.epub" --in-place --no-skin
python3 plugin/ao3_epub.py --help
```

## Files

| File | Contents |
| --- | --- |
| `plugin/__init__.py` | The plugin name, version, and Calibre settings |
| `plugin/ui.py` | The menu, the windows, and the drag-in listener |
| `plugin/ao3_epub.py` | EPUB building, styles, images, emoji, and the library scan. This file is also the standalone script. |
| `plugin/cleanup.py` | AO3 work IDs, author links, and metadata from the book files |
| `plugin/skins.py` | Saved styles and the bookmarklet |
| `docs/user-guide.md` | The user guide |
| `build.py` | Builds the plugin zip file |
| `LICENSE` | The full text of the GPL v3 license |

## Build the plugin zip

Run this command in the repository folder. It makes `dist/fic_keeper_plugin.zip`.

```
python3 build.py
```

## Credits

- Emoji images: [Twemoji](https://github.com/jdecked/twemoji), licensed under CC-BY 4.0.
- [Calibre](https://calibre-ebook.com) by Kovid Goyal.

## Author

Jennifer Lyn Parsons

## License

Copyright 2026 Jennifer Lyn Parsons.

This plugin is free software. You can share it and change it under the terms of the GNU General Public License, version 3 (GPL v3). The full text is in the [LICENSE](LICENSE) file.

If you share a changed version, you must share your source code under GPL v3 too.
