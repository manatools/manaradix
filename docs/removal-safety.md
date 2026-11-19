# Safe snapshot removal

On btrfs, *deleting* is a write.  Removing a snapshot does not simply
drop a directory: the filesystem walks the snapshot's tree and merges
its extents back — every reference it drops is a copy-on-write update
of a metadata block, and every rewritten block needs a free metadata
block first.

That creates the classic btrfs dead end: on a filesystem whose metadata
chunks are full and that has no unallocated space left to create a new
one, `btrfs subvolume delete` fails with `ENOSPC`.  You cannot free
space, because there is no space.

manaradix watches for that state and **warns before it is reached**,
while removing old snapshots is still the easy way out.

## The estimate

All figures come from `btrfs filesystem usage -b <mount>`:

```
headroom = (Metadata size − Metadata used − Global reserve)
           + Device unallocated / Metadata ratio
```

- *Metadata size − used* is what is still free inside the metadata
  chunks already allocated;
- the *global reserve* is carved out of those chunks by the kernel for
  emergencies, so it is not ordinary free space;
- *unallocated / ratio* is how much metadata could still be allocated
  (`DUP` or `RAID1` metadata costs two raw bytes per usable byte).

The headroom is compared against the global reserve itself — the
kernel's own measure of "the minimum needed to get out of trouble" on
that filesystem (512 MiB at most, less on small filesystems):

| Level | Condition | Meaning |
|---|---|---|
| ok | headroom ≥ 2 × reserve | nothing to report |
| **warning** | headroom < 2 × reserve | remove old snapshots now, while it still works |
| **critical** | headroom < ½ × reserve | a removal may fail; free space first |
| unknown | figures unavailable | treated as ok — a broken probe never raises an alarm |

It is an *estimate*: the real cost of a deletion depends on how much
the snapshot shares with the rest of the filesystem.  For that reason
manaradix never refuses outright — it warns and asks for confirmation.

## Where the warning appears

| Front end | Warning level | Critical level |
|---|---|---|
| **GUI**, Snapshots page | a *Warning* banner above the actions | same banner; *Delete* must be chosen twice on the same snapshot |
| **CLI**, `snapshot delete` | warning on stderr, the snapshot is deleted | warning on stderr, exit 1 unless `--force` |
| **D-Bus**, `DeleteSnapshot` | the snapshot is deleted | `Error.Failed` carrying the estimate, unless the `force` argument is true |
| **Tray applet** | notification *Space for snapshot removal is running out on /* | critical notification *Snapshot removal may fail on /* |
| **Pruning timers**, `snapshot prune` | one warning line in the journal | same — pruning is never blocked |

Automated pruning always goes ahead: pruning is exactly what frees the
space, and the kernel's global reserve exists so that deletions can
still succeed in a tight spot.  The check is for *people*, so that the
situation is noticed while there are still easy options.

The tray finding rides on the existing *space* check (same
`space_enabled` / `space_interval_min` settings in `[tray]`, same
24-hour nag cadence) with its own id, `removal:<mount>`, so it is
notified independently of the plain "disk almost full" finding — a
filesystem can be at 70 % used and still be out of metadata room.

## What to do when warned

1. **Warning** — delete snapshots you no longer need (or lower the
   `keep_*` retention counts and let the next prune do it).
2. **Critical** — make room first:
   - delete large files that no snapshot references (files a snapshot
     still holds do not free anything);
   - reclaim half-empty data chunks into unallocated space with a
     filtered balance: `btrfs balance start -dusage=5 /` (raise the
     number gradually: 10, 20, …);
   - then remove snapshots — `manaradix snapshot delete --id ID
     --force`, or *Delete* twice in the GUI.

## Context menu

With a python-manatools that provides context menus (current `main`),
the snapshot table has a row menu — right-click, or <kbd>F2</kbd> in the
ncurses front end — with *Delete*, *Restore*, *Browse*, *Export*.  The
entries are the same actions as the buttons (including the removal
confirmation); on older python-manatools releases the menu is simply
absent and the buttons remain.

## For developers

| Piece | Where |
|---|---|
| Estimate, levels, translated messages, tray findings | `manaradix/core/removal_safety.py` (pure) |
| `metadata_ratio` / `global_reserve` parsing | `BtrfsOps.filesystem_usage()` |
| `removal_safety()`, `delete(check_space=True)` → `InsufficientSpaceError` | `SnapshotManager` |
| `--force` | `manaradix/module.py` |
| Banner + two-step delete + context menu | `manaradix/ui/pages/snapshots.py` |
| `Widget.tree(context_menu=…)`, `Widget.menu_item()` | `manaradix/ui/model.py`, rendered by `AuiRenderer` |
| Tray finding | `run_space` in `manaradix/tray/checks.py` |

`SnapshotManager.delete()` checks nothing by default (`check_space=False`)
so that timers and `PruneSnapshots` always try.  The D-Bus
`DeleteSnapshot` method turns the check on unless its fourth argument,
`force`, is true (`ManaradixClient.delete_snapshot(..., force=True)`);
clients that want to warn *before* asking can run the same estimate on
the `FilesystemUsage` reply with `removal_safety.assess_removal()`.
