# Activity: safe snapshot removal

A write-up of the removal-safety work (November 2026), in the "what,
why, how" style used for the project's release posts.  Free to adapt
for websites and blog posts.

---

## The problem

Every btrfs user eventually meets the paradox: the disk is full, so you
delete something — and the delete fails with *No space left on device*.

It is not a bug.  Btrfs is copy-on-write all the way down, and removing
a snapshot is a write like any other: the snapshot's extents have to be
merged back into the filesystem's trees, and each updated metadata
block is written to a *new* location first.  If the metadata chunks are
full and there is no unallocated space left to add one, there is
nowhere to write, and the one operation that would free space cannot
run.

A snapshot manager makes this more likely, not less: it is very good at
filling a disk quietly, one hourly snapshot at a time.  And manaradix
already warned about "disk 85 % full" — but that is the wrong number.
Metadata room is independent of the percentage `df` shows; a filesystem
can be 70 % used and have no metadata headroom left.

## The change

manaradix now estimates, per filesystem, how much room is left *for
removing snapshots*, and raises a warning **before** that room runs
out — while deleting old snapshots is still the easy fix.

The estimate uses four numbers from `btrfs filesystem usage`:

```
headroom = (metadata size − metadata used − global reserve)
           + unallocated / metadata ratio
```

Free metadata, minus the kernel's emergency reserve, plus whatever
could still be allocated (halved for the usual `DUP` metadata).  The
result is compared with the global reserve itself, the kernel's own
yardstick for that filesystem: under twice the reserve is a
**warning**, under half is **critical**.

The warning shows up wherever a person is looking:

- **Snapshots page** — a *Warning* banner above the action buttons, as
  soon as the estimate degrades, not after a failed delete.  At the
  critical level the first *Delete* only explains what is about to
  happen; choosing it again on the same snapshot goes ahead.
- **Command line** — `manaradix snapshot delete` prints the warning; at
  the critical level it stops with exit 1 and asks for `--force`.
- **D-Bus** — `DeleteSnapshot` gained a `force` argument; without it a
  critical estimate comes back as an error that carries the figures.
- **Tray applet** — a notification, *Space for snapshot removal is
  running out on /*, separate from the plain low-disk-space one.
- **Pruning timers** — one line in the journal, and nothing else.

That last point is the design decision worth a paragraph.

## Design note: warn, never block

The obvious implementation — "refuse to delete when space is low" — is
exactly wrong.  Deleting snapshots *is* the remedy, and the kernel
keeps its global reserve precisely so that deletions can still squeeze
through.  A tool that blocks the cure at the moment it is needed would
turn an awkward situation into a hopeless one.

So the library check is opt-in (`SnapshotManager.delete(check_space=
True)`), used only by the interactive front ends, and always
overridable: `--force` in the CLI, a second click in the GUI, the
`force` argument over D-Bus.
Scheduled pruning never asks — it logs the warning and tries.  And
when the usage figures cannot be read at all, the level is *unknown*,
which is treated as fine: a broken probe must never raise an alarm or
get in the way.

The estimate is honest about being an estimate, too.  How much
metadata a deletion really needs depends on how much the snapshot
shares; nobody can know that cheaply.  Comparing against the global
reserve gives thresholds that scale with the filesystem instead of a
magic number of megabytes.

## Bonus: a context menu

python-manatools recently gained context menus on tables, trees and
selection boxes, on all its back ends.  The snapshot table uses them:
right-click a row (or press F2 in the ncurses UI) for *Delete*,
*Restore*, *Browse*, *Export* — the clicked row is selected first, so
the menu always acts on what you pointed at.

In manaradix's declarative UI layer it is one more key on the table
descriptor:

```python
Widget.tree(
    rows=...,
    context_menu=[
        Widget.menu_item(label=_("Delete"), callback=self.on_delete_snapshot),
        None,  # separator
        Widget.menu_item(label=_("Export"), callback=self.on_export_snapshot),
    ],
)
```

The renderer feature-detects the toolkit support, so the same package
runs on older python-manatools releases — the menu is absent there and
the buttons, which do the same things, remain.

## A bug found on the way

The tray applet runs unprivileged and reads everything through the
D-Bus daemon, so the estimate needed the `FilesystemUsage` method —
which turned out never to have worked on a real bus.  Its reply was a
nested dictionary with an empty sub-dictionary (dbus-python cannot
guess a signature for that) and byte counts far beyond the 32-bit
integers dbus-python assumes for a Python `int`.  The unit tests used a
fake bus and never noticed.  The reply is now flat and explicitly typed
(`int64`/`double`), the client rebuilds the familiar shape, and a test
pushes a real-sized reply through dbus-python's marshaller.

## In numbers

- 1 new pure module (`core/removal_safety.py`), no new dependencies,
  no new D-Bus method, no new configuration key;
- 60 new unit tests (980 in total);
- 13 new translatable strings, shipped in Italian and Chinese.

Reference documentation: [Safe snapshot removal](removal-safety.md).
