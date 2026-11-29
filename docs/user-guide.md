# Fic Keeper: user guide

This guide shows you how to use Fic Keeper: AO3 fics for Calibre on Windows or Mac, with any web browser. You do not need to know how to code.

## What the plugin does for you

The plugin turns an AO3 HTML download into an EPUB book for Calibre and your e-reader. It does these tasks:

- Adds the creator's style, so text messages and social media posts look the way the creator designed them.
- Puts the images into the book, so they show when you read offline.
- Changes each emoji into a small image that your e-reader can show, Kobo included.
- Fills in the title, authors, tags, summary, and series.
- Adds the AO3 work ID and a link to each author's AO3 page.

The plugin does not send requests to AO3, so it avoids hitting Cloudflare. It reads your files and the page that is open in your browser.

The steps are the same on Windows and Mac, and in every browser. Where a key or a menu name is different, this guide shows both.

## Words in this guide

| Word | Meaning |
| --- | --- |
| Creator's style | The design that a creator adds to an AO3 work, for example text-message bubbles. AO3 also calls this a "work skin." |
| Saved style | A creator's style that the bookmarklet saved to your computer. |
| Bookmarklet | A bookmark that does a task when you click it. The **Save AO3 style** bookmarklet saves the creator's style from the page. |
| Bookmarks bar | The row of bookmarks under the address bar in your browser. Safari calls it the Favorites Bar. Edge calls it the favorites bar. |
| AO3 work ID | The number in the address of an AO3 work. For `archiveofourown.org/works/12345`, the ID is 12345. |
| Pseud | A name that an AO3 user writes under. One AO3 account can have many pseuds. |
| Dry run | A list of the changes the plugin will make. Nothing changes until you click **Apply**. |
| Ctrl / Cmd | On Windows, use the Ctrl key. On a Mac, use the Command (Cmd) key. |

## Set up the plugin

Do these steps one time.

### Setup at a glance

Setup takes about 15 minutes, and you do it only one time. Here is what is coming:

1. **Install the plugin in Calibre.** About 2 minutes.
2. **Tell Calibre to show AO3 links.** About 2 minutes.
3. **Add the Save AO3 style button to your browser.** About 5 minutes.
4. **Try the plugin on a copy of your library.** About 5 minutes. This step keeps your real library safe while you learn.

Each step has short instructions below. You do not need to know how to code. After setup, a new fic takes three clicks and one drag.

The same steps are in the Fic Keeper menu, in **Setup and settings**.

### Install the plugin

1. In Calibre, open **Preferences → Plugins**.
2. Click **Load plugin from file**.
3. Select `fic_keeper_plugin.zip`.
4. Restart Calibre.

The **Fic Keeper** button shows in the toolbar. Click the arrow next to the button to open the plugin menu.

> **Screenshot to add:** the Fic Keeper button in the Calibre toolbar, with its menu open.

### Show AO3 links in Book details

Calibre needs a rule to show the AO3 work ID as a link.

The fastest way: in the Fic Keeper menu, click **Setup and settings**, then click **Add the AO3 link rule**. To add the rule yourself, do these steps.

1. Open **Preferences → Look & feel → Book details**.
2. Click **Create rules to convert identifiers into links**.
3. Add a rule with these values:
   - Name: `AO3`
   - Identifier: `ao3`
   - Template: `https://archiveofourown.org/works/{id}`
4. Click **OK**, then click **Apply**.

> **Screenshot to add:** the identifier link rule dialog, with the three values filled in.

### Add the bookmarklet to your browser

These steps work in Firefox, Chrome, Edge, Safari, and other browsers. You make a normal bookmark, then you change its address to the bookmarklet.

1. In the Fic Keeper menu, click **Setup and settings**. On the **Getting started** tab, click **Copy the bookmarklet**. The bookmarklet is now on your clipboard.
2. In your browser, show the bookmarks bar. Press **Ctrl+Shift+B** on Windows or **Cmd+Shift+B** on a Mac.
3. Open any web page, for example the AO3 home page.
4. Bookmark the page, and save the bookmark to the bookmarks bar.
5. Right-click the new bookmark and select **Edit**. In Safari, select **Edit Address**.
6. Delete the address and paste the bookmarklet. Press **Ctrl+V** on Windows or **Cmd+V** on a Mac.
7. Change the name to `Save AO3 style`. In Safari, right-click the bookmark and select **Rename**.
8. Save the change.

> **Screenshot to add:** the edit bookmark window, with the name "Save AO3 style" and an address that starts with `javascript:`.

The bookmarklet was tested in Firefox. It uses only features that all current browsers have.

### Test on a copy of your library first

The plugin can change many books at one time. Make a copy of your library and try the plugin on the copy first.

1. Quit Calibre.
2. Copy your Calibre library folder. On a Mac, use **Duplicate** in Finder. On Windows, copy and paste the folder in File Explorer.
3. Open Calibre.
4. Click the library button in the toolbar and select **Switch/create library**.
5. Select the copy of the folder.
6. Select **Use the previously existing library at the new location**.

When you are satisfied with the result, switch back to your real library.

## Add a new fic

Use this procedure for each new fic from AO3.

1. Open the work on AO3 in your browser.
2. Click **Save AO3 style** in the bookmarks bar. Your browser saves a file named `ao3-skin-` and the work ID, for example `ao3-skin-12345.css`.
3. Download the work as HTML.
4. Drag the HTML file into Calibre.

> **Screenshot to add:** an AO3 work page, with Save AO3 style in the bookmarks bar and the Download menu open on HTML.

After a few seconds, the status bar at the bottom of Calibre shows a message. The book now has its title, authors, tags, AO3 work ID, author links, and an EPUB with the creator's style.

> **Screenshot to add:** the message in the Calibre status bar after a drag-in.

Click **Save AO3 style** before you drag the file into Calibre. If you drag the file in first, the book gets no style. To fix this, follow "Add the creator's style to a book in your library."

If the work has no creator's style, the bookmarklet tells you. You can still download and drag in the fic.

Safari asks for permission the first time you click a bookmarklet on a website. Click **Allow**, or click **Always Allow** to stop the question for AO3.

The plugin looks for the saved style in your Downloads folder. If your browser saves files to a different folder, follow "Settings" to tell the plugin which folder to use.

### Import instead of drag

You can also use the menu to add fics.

1. In the Fic Keeper menu, click **Import AO3 downloads**.
2. Select one or more HTML files.
3. Click **Open**.

If a work is already in your library, the plugin asks what to do:

- **Update the existing book** replaces the EPUB. Your metadata edits stay. Calibre keeps the old EPUB as ORIGINAL_EPUB.
- **Add as a new book** keeps both books.
- **Skip** does not import the file.

> **Screenshot to add:** the "AO3 work already in your library" dialog.

To use the same answer for the rest of the files, select **Do the same for the rest of this import**.

## Add the creator's style to a book in your library

Use the **Add creator's styles** window for fics that are already in your library.

1. Select one or more books in Calibre.
2. Click the **Fic Keeper** button. The Add creator's styles window opens.
3. Look at the **Creator's style** column. "saved" means that the plugin has the style.
4. Click **Add styles**.

> **Screenshot to add:** the Add creator's styles window, with some books that say "saved" and some that say "not saved yet."

Fic Keeper makes a new EPUB with the creator's style, the images, and emoji. If a book already has an EPUB, Calibre keeps the old one as ORIGINAL_EPUB.

For books with no saved style, select one of these options in **For books with no saved style**:

- **Leave the style out.** The plugin adds only the images and emoji.
- **Paste the AO3 page source.** Use this option for one book at a time. To get the page source, open the work on AO3 and press **Ctrl+U** on Windows or **Cmd+Option+U** on a Mac. Then copy all the text.
- **Get the style from AO3.** The plugin downloads the work page from AO3. Use this option only for a small number of books.

To leave out images or emoji, clear their checkboxes.

## Save styles for many books

Use this procedure when many books in your library need a creator's style.

1. Select the books in Calibre and click the **Fic Keeper** button.
2. In the Add creator's styles window, click **Open next work page**. The work opens in your default browser.
3. On the AO3 page, click **Save AO3 style**.
4. Do steps 2 and 3 again for each book that you want to fix.
5. Click **Check again**. The books now say "saved."
6. Click **Add styles**.

The plugin opens one page at a time. Go at a normal reading pace. Many page loads in a short time look like automated traffic to AO3.

## Check my library

The scan looks at your library and lists books that could use the plugin. It changes nothing.

1. In the Fic Keeper menu, click **Check my library**. If you select more than one book first, the check looks only at those books.
2. Look at the results table. These columns show what each book needs:
   - **Creator's style**: "likely" means the text uses class names that a creator's style probably controls. Hold the pointer over "likely" to see the class names.
   - **Web images**: the book has images from websites.
   - **Emoji**: the book has emoji.
3. To fix every book in the list, click **Fix these books**. The Add creator's styles window opens.
4. To see only one group in your library, click **Creator's style**, **Web images**, or **Emoji**.

> **Screenshot to add:** the scan results window.

The check ignores class names that are in many of your books, because those names usually come from AO3, Calibre, or FanFicFare. If the check shows wrong results, click **Class lists**. Type class names to always ignore or to never ignore, and click **Save**. You can also change these lists in **Setup and settings**, on the **Settings** tab.

## Add AO3 IDs and author links to your library

This fix adds AO3 work IDs and author links to books that are already in your library. It reads each book's file. It does not send requests to AO3.

1. Select the books. To fix your full library, press **Ctrl+A** on Windows or **Cmd+A** on a Mac.
2. In the Fic Keeper menu, click **Fix AO3 IDs and author links**.
3. Read the dry run table. Nothing has changed yet.
4. Use the **Show** list to see groups of rows.
5. Click **Apply** to make the changes.

> **Screenshot to add:** the cleanup dry run table, with the Show list and the Apply button.

The **Status** column shows what the plugin will do with each row:

| Status | Meaning |
| --- | --- |
| will add | The book gets a value that it does not have yet. |
| will fix | A dragged-in fic gets its correct title or authors. |
| will tidy | An AO3 link changes to the standard form. |
| already right | No change is necessary. |
| check names | The names in Calibre and on AO3 are different. The plugin applies these rows only if you select the checkbox. |
| conflict | The plugin found two different answers. It does not apply these rows. Fix them yourself. |
| left alone | The plugin does not change this value, for example an Anonymous author. |
| manual fix | The plugin could not find the information in the file. Fix these books yourself. |

To keep a copy of the table, click **Copy table** and paste it into a spreadsheet.

To see the books that need your attention, click **Show manual fixes and conflicts in library**.

## Undo ID and link fixes

Before Fic Keeper changes AO3 IDs, author links, or the details of a dragged-in fic, it saves the old values.

1. In the Fic Keeper menu, click **Undo ID and link fixes**.
2. Select a fix in the list. The **What** column shows if you ran the fix, or if it happened automatically after a drag-in.
3. Click **Undo this fix**.

The plugin puts the old values back. If you edited a value after the fix, the plugin keeps your edit. If the fix is from a different library, the plugin asks before it continues.

To go back to an older EPUB, use the ORIGINAL_EPUB format in Calibre.

## Choices the plugin makes for you

The plugin follows one person's way of keeping a fanfic library. Read these choices before you run a cleanup on your full library.

- **AO3 work IDs** go in the Ids field as `ao3:12345`. The plugin keeps old FanFicFare `url:` IDs.
- **Author names** follow the AO3 byline: `pseud (username)`, or only `username` when the pseud and the username are the same.
- **Author links** go to the author's pseud page on AO3. Links to other websites stay as they are.
- **Anonymous and orphan_account** authors get no link.
- **One name, two AO3 accounts:** the plugin shows a conflict and lets you decide.
- **Tags:** a dragged-in fic gets all its AO3 tags as Calibre tags. This includes rating, warnings, category, fandom, relationships, characters, and additional tags. The plugin adds tags only when the book has none.
- **Summary, series, and publisher:** the plugin fills these only when they are empty. The publisher is "Archive of Our Own."
- **Titles:** the plugin changes a title only when it still has the long form from a drag-in. A title that you edited stays.
- **Emoji** become Twemoji images in every book.

If these choices do not fit your library, ask someone who can code to change them before you run a cleanup.

## Settings

In the Fic Keeper menu, click **Setup and settings**, then click the **Settings** tab.

| Setting | What it does |
| --- | --- |
| Saved styles | The folder where your browser saves the style files. At the start, this is your Downloads folder. Click **Change folder** to choose another folder. |
| Fix AO3 HTML files that I drag into Calibre | When this is on, Fic Keeper fixes each fic that you drag into Calibre. It is on at the start. |
| Class name lists | Class names that **Check my library** always ignores or never ignores. |

If your browser asks where to save each download, save the style files to the saved styles folder.

The plugin keeps its own copy of each saved style. You can delete the files in your Downloads folder after you add the fic.

## Problems and solutions

The plugin comes as is, and there is no support. This table has the solutions to the most common problems.

| Problem | Solution |
| --- | --- |
| A dragged-in fic still has the long title and "Unknown" author. | Select the book and click **Fix AO3 IDs and author links**. Also make sure that **Fix AO3 HTML files that I drag into Calibre** is on, in **Setup and settings**. |
| A dragged-in fic has no creator's style. | Open the work in your browser and click **Save AO3 style**. Then select the book and click **Fic Keeper**. |
| Nothing happens when you click **Save AO3 style**. | Edit the bookmark and make sure that its address starts with `javascript:`. In Safari, click **Allow** when Safari asks. If the bookmarklet still does not work, use **Paste the AO3 page source** in the Add creator's styles window. |
| The bookmarklet says that the work has no creator's style, but the work has one. | On the AO3 page, click **Show Creator's Style**. Then click **Save AO3 style** again. |
| The bookmarklet says "open an AO3 work page first." | Open the page of the work, not a search page or a list of works. |
| The plugin does not find a style that you saved. | Find the `ao3-skin-` file on your computer. In **Setup and settings**, on the **Settings** tab, click **Change folder** and select the folder that has the file. |
| On a Mac, macOS asks if Calibre can get access to your Downloads folder. | Click **Allow**. The plugin reads the saved style files there. |
| The AO3 link does not show in Book details. | Add the link rule in "Show AO3 links in Book details." |
| Emoji still show as boxes on your e-reader. | Select the book and click **Fic Keeper**. Then send the book to your e-reader again. |
| The cleanup shows a conflict. | Open the work on AO3 and compare it with the book. Correct the book's metadata yourself. |
