# Installation

## From the distribution repositories

Install the `manaradix` package with your package manager, e.g. on
Mageia:

```bash
urpmi manaradix
```

(or a graphical software center). On Mageia the graphical frontends are
separate packages: `manaradix-qt` or `manaradix-gtk` (one is pulled in
automatically, matching the installed toolkit); the bare `manaradix`
package still runs in a terminal (ncurses). Distributions without a package can
build one from [Packaging for other distributions](packaging.md). The
package installs:

- `/usr/bin/manaradix` — the CLI and GUI launcher
- `man manaradix` and `man 5 manaradix-config` — reference pages
- `/usr/share/polkit-1/actions/org.mageia.manaradix.policy` — privilege rules
- `/usr/share/manaradix/templates/` — the desktop/server/kiosk setup profiles
- the bus-activated system D-Bus service
  (`manaradix-dbus.service`, `/usr/share/dbus-1/system-services/`)
- `/usr/libexec/manaradix/pre-upgrade` — the pre-upgrade snapshot trigger,
  fired by the package manager before every package transaction (an rpm
  file trigger on RPM distributions)

## System requirements

| Dependency | Minimum | Notes |
|---|---|---|
| Python | 3.11+ | Core runtime |
| `btrfs-progs` | 6.7+ | `/usr/bin/btrfs` for all filesystem operations |
| `python-manatools` | with the `aui` backend | UI abstraction layer (GUI) |
| systemd | 255+ | Timers for automated snapshots |
| polkit | 0.120+ | Privilege escalation for non-root users |
| grub2 | — | Boot-from-snapshot support |

## After install

Run `manaradix` as your user. On a fresh btrfs install the GUI opens
on the **Setup Wizard** tab proposing a profile for this system — see
[Quick start](quickstart.md) and [Setup profiles](profiles.md).

The **tray applet** (`manaradix tray serve`) starts automatically at
your next login via `/etc/xdg/autostart/manaradix-tray.desktop`; it
keeps the tray clean while everything is fine and notifies about disk
space, device errors, and snapshots due for pruning (see
[Tray applet](tray-applet.md)).  Check it with
`manaradix tray status`.

## From source (development)

See [Development](development.md) for the virtualenv workflow.
