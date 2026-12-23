# Activity: redesigning the About tab

A short write-up of the About-tab redesign shipped after 0.3.2
(December 2026), in the "what, why, how" style used for the project's
release posts.  Free to adapt for websites and blog posts.

---

## The problem

The original About tab was two columns: the project logo on the left,
everything else on the right.  It worked, but it aged badly as the
rest of the UI matured:

- the logo rendered at its raster size — 491×361 pixels — and owned
  half the page; the actual information was squeezed beside it.
  Decoration dominated content;
- the name appeared three times in one viewport (window title, frame
  title, the wordmark inside the PNG), and the license twice ("License:
  GPLv3+" in the info list, then the License frame right below);
- the GPL notice wrapped at full window width, past any comfortable
  reading measure;
- the one thing users actually open an About page for — *where do I
  report a problem?* — was nowhere.

## The change

The page is now a 2×2 grid of sections:

|  |  |
|---|---|
| **Manaradix** — small logo + one-line description | **Details** — version, author, email, © line |
| **License** — GPLv3+ + the full notice | **Resources** — website, bug tracker, man page, translators credit |

The grid does double duty: it kills the empty strip the tall logo used
to leave under itself, and it hands the GPL notice a half-width column,
which fixes its reading measure for free.

Each fact is stated exactly once.  The license line moved inside the
License section; the copyright line dropped its "Copyright:" prefix
(© already says it).  The new Resources section answers the help
questions: the website, the GitHub issue tracker, `man manaradix`, and
a one-line credit to the Mageia translation community.

## The logo: scale the asset, not the widget

python-manatools recently reworked its `YImage` widget (the
`fix/yimage` branch, merged for the next release): validation, proper
natural-size hints on Qt, intrinsic SVG sizing, an auto-scale mode.
The tempting fix was `setAutoScale()` plus a size cap — but that API
is brand new, and manaradix still supports the released manatools.

So the logo is scaled where it is cheapest: in the repository.  A
pre-scaled 180-pixel raster ships as `manaradix-about.png` next to the
full-size logo, resolved by `assets.about_logo_path()` with the old
behaviour as fallback.  Every backend shows rasters at their pixel
size, so the About logo is now identical on Qt and GTK — no scaling
API, no backend-specific paths, nothing to break on 0.99.4.

Why 180 pixels?  The wordmark inside the logo stays legible down to
roughly 150 px of width; 180 keeps it comfortable while the image
yields the page to the text.

## URLs are text, not buttons

The website and bug-tracker lines are plain labels, not "Open website"
buttons.  manaradix renders the same page model on Qt, GTK **and
ncurses** — and on a server console `xdg-open` fails silently.  A
button that sometimes does nothing is worse than a URL that can always
be read and typed.  For the same reason the description sits beside
the logo in the identity section: on ncurses the image degrades to a
placeholder frame, and the section must still identify the program.

## Verifying on three backends

The redesign was validated against python-manatools `main` with the
`YImage` rework merged, on all three backends: Qt (offscreen capture,
also the screenshot in the README), GTK 4, and ncurses through a pty
with a terminal-emulator check of the drawn screen.  The ncurses view
is the quiet win: four framed sections, the placeholder where the
logo would be, and every URL readable — the whole point of keeping
the About page honest about its least graphical backend.
