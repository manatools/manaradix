Name:           manaradix
Version:        0.3.1
Release:        %mkrel 1
Summary:        Btrfs snapshot, subvolume, and filesystem management utility

License:        GPLv2+
Group:          System/Configuration
URL:            https://github.com/manatools/manaradix
Source0:        https://github.com/manatools/manaradix/archive/%{version}/%{name}-%{version}.tar.gz
# Desktop files: keep a single main category (no duplicate menu entries)
Patch0:         manaradix-0.3.1-desktop-single-main-category.patch

BuildArch:      noarch

# The GTK typelib is only named in a help string; the GTK frontend
# dependencies come from manaradix-gtk
%global __requires_exclude ^typelib\\(Gtk\\)

# Python build tools
BuildRequires:  python3-devel
BuildRequires:  python3-pip
BuildRequires:  python3-setuptools
BuildRequires:  python3-wheel

# Translations (msgfmt for .mo compilation)
BuildRequires:  gettext

# %%check: desktop file and AppStream metadata validation
BuildRequires:  desktop-file-utils
BuildRequires:  appstream-util

# Runtime Python deps
BuildRequires:  python3dist(tomlkit) >= 0.12.0
Requires:       python3dist(tomlkit) >= 0.12.0

# System runtime deps (not strictly required at build time)
Requires:       btrfs-progs >= 6.7
Requires:       systemd >= 255
Requires:       polkit >= 0.120

# D-Bus daemon: bus bindings + polkit GI checks
Requires:       python3-dbus >= 1.2
Requires:       python3-gobject

# UI (multi-frontend via python-manatools aui, ncurses out of the box);
# 0.99.4 is the first release with the chart widgets (createChartPie)
# the Dashboard uses
Requires:       python3dist(python-manatools) >= 0.99.4
# Suggest users to select a GUI
Recommends:     %{name}-gui = %{version}-%{release}

# Optional: boot-from-snapshot
Suggests:       grub2

%description
Manaradix is a system utility for Mageia providing a unified graphical
and text interface for managing Btrfs snapshots, subvolumes, and
filesystem parameters.

Features:
  - Snapshot management (create, list, delete, restore, browse, export)
  - Automated snapshot policies via systemd timers
    (hourly/daily/weekly/monthly)
  - Boot-time snapshots
  - GRUB integration for booting from snapshots
  - Policy-based retention and pruning
  - Filesystem maintenance (scrub, balance, defrag, compression)
  - Multi-frontend support via the python-manatools aui backend
    (Qt, GTK, ncurses)

%package qt
Summary:        Qt frontend for %{name}
Group:          System/Configuration
Provides:       %{name}-gui = %{version}-%{release}
Requires:       %{name}-common = %{version}-%{release}
Requires:       python3-manatools+qt
Supplements:    (%{name} and qtbase6-common)

%description qt
This package pulls in the dependencies to run %{name} with a Qt6 GUI.

%package gtk
Summary:        GTK frontend for %{name}
Group:          System/Configuration
Provides:       %{name}-gui = %{version}-%{release}
Requires:       %{name}-common = %{version}-%{release}
Requires:       python3-manatools+gtk
Supplements:    (%{name} and gtk4.0)

%description gtk
This package pulls in the dependencies to run %{name} with a GTK4 GUI.

%package common
Summary:        Shared files for Qt and GTK flavors of %{name}
Group:          System/Configuration
Requires:       %{name} = %{version}-%{release}
# Without a GUI the desktop files would launch nothing
Requires:       %{name}-gui = %{version}-%{release}
# Owns the icon directories and refreshes the icon cache (file triggers)
Requires:       hicolor-icon-theme

%description common
This package contains the files shared by the Qt and GTK flavors of
%{name}: the desktop launcher, the AppStream metadata, the icons and the
notification-area applet autostart entry. They are not needed for the
ncurses flavor of the main %{name} package.

%prep
%autosetup -n %{name}-%{version} -p1

%build
%pyproject_wheel

%install
%pyproject_install

# --- Polkit policy ---
install -D -m 0644 data/polkit/org.mageia.manaradix.policy \
    %{buildroot}%{_datadir}/polkit-1/actions/org.mageia.manaradix.policy

# --- Desktop launcher ---
install -D -m 0644 data/desktop/org.mageia.manaradix.desktop \
    %{buildroot}%{_datadir}/applications/org.mageia.manaradix.desktop

# --- AppStream metadata (software centers; id matches the desktop file) ---
install -D -m 0644 data/metainfo/org.mageia.manaradix.metainfo.xml \
    %{buildroot}%{_metainfodir}/org.mageia.manaradix.metainfo.xml

# --- Tray applet autostart (per-login user process, session bus) ---
install -D -m 0644 data/desktop/manaradix-tray.desktop \
    %{buildroot}%{_sysconfdir}/xdg/autostart/manaradix-tray.desktop

# --- Man pages ---
install -D -m 0644 data/man/man1/manaradix.1 \
    %{buildroot}%{_mandir}/man1/manaradix.1
install -D -m 0644 data/man/man5/manaradix-config.5 \
    %{buildroot}%{_mandir}/man5/manaradix-config.5

# --- Setup wizard profiles (TOML templates) ---
install -d %{buildroot}%{_datadir}/manaradix/templates
cp -a data/templates/*.toml %{buildroot}%{_datadir}/manaradix/templates/

# --- Logo (PNG raster, used for the About page and the window icon) ---
install -D -m 0644 data/images/manaradix.png \
    %{buildroot}%{_datadir}/manaradix/images/manaradix.png

# --- Desktop menu icon (hicolor theme; the .desktop file says Icon=manaradix) ---
install -d %{buildroot}%{_datadir}/icons/hicolor
cp -a data/icons/hicolor/* %{buildroot}%{_datadir}/icons/hicolor/

# --- Pre-upgrade snapshot trigger ---
# rpm runs this once at the START of every transaction touching /usr or
# /etc — before any file changes — so a snapshot of / can be taken ahead
# of package updates (distribution upgrades in particular). The script
# decides itself whether a snapshot is wanted (config flag) and must
# never fail the transaction (see data/libexec/manaradix-pre-upgrade).
install -D -m 0755 data/libexec/manaradix-pre-upgrade \
    %{buildroot}%{_libexecdir}/manaradix/pre-upgrade

# --- D-Bus service: unit + bus-activation + bus policy ---
# Bus-activated on demand; deliberately NOT enabled at boot.
install -D -m 0644 data/systemd/manaradix-dbus.service \
    %{buildroot}%{_unitdir}/manaradix-dbus.service
install -D -m 0644 data/dbus/org.mageia.manaradix.service \
    %{buildroot}%{_datadir}/dbus-1/system-services/org.mageia.manaradix.service
install -D -m 0644 data/dbus/org.mageia.manaradix.conf \
    %{buildroot}%{_datadir}/dbus-1/system.d/org.mageia.manaradix.conf

# --- Usage collector: systemd timer + oneshot service ---
# Runs daily to collect snapshot usage data into SQLite
install -D -m 0644 data/systemd/manaradix-usage.service \
    %{buildroot}%{_unitdir}/manaradix-usage.service
install -D -m 0644 data/systemd/manaradix-usage.timer \
    %{buildroot}%{_unitdir}/manaradix-usage.timer

# --- State directory ---
install -d -m 0755 %{buildroot}%{_sharedstatedir}/manaradix

# --- Locale files (translations ship as .mo, compiled from .po) ---
# Every locale/<lang>.po is shipped, so catalogs pulled from Transifex
# (locale/.tx/config) are picked up without touching the spec.
for po in locale/*.po; do
    lang=$(basename "$po" .po)
    install -d %{buildroot}%{_datadir}/locale/$lang/LC_MESSAGES
    msgfmt -o %{buildroot}%{_datadir}/locale/$lang/LC_MESSAGES/manaradix.mo "$po"
done
%find_lang %{name}

%check
desktop-file-validate \
    %{buildroot}%{_datadir}/applications/org.mageia.manaradix.desktop \
    %{buildroot}%{_sysconfdir}/xdg/autostart/manaradix-tray.desktop
appstream-util validate-relax --nonet \
    %{buildroot}%{_metainfodir}/org.mageia.manaradix.metainfo.xml

%files -f %{name}.lang
%license LICENSE
%doc README.md
%{_mandir}/man1/manaradix.1.*
%{_mandir}/man5/manaradix-config.5.*
%{_bindir}/manaradix
%{python3_sitelib}/manaradix/
%{python3_sitelib}/manaradix-%{version}*.dist-info/
%{_datadir}/polkit-1/actions/org.mageia.manaradix.policy
%{_datadir}/manaradix/
%{_libexecdir}/manaradix/
%{_unitdir}/manaradix-dbus.service
%{_unitdir}/manaradix-usage.service
%{_unitdir}/manaradix-usage.timer
%{_datadir}/dbus-1/system-services/org.mageia.manaradix.service
%{_datadir}/dbus-1/system.d/org.mageia.manaradix.conf
%dir %attr(0755, root, root) %{_sharedstatedir}/manaradix

%files qt
# No files

%files gtk
# No files

%files common
%{_datadir}/applications/org.mageia.manaradix.desktop
%{_metainfodir}/org.mageia.manaradix.metainfo.xml
%{_sysconfdir}/xdg/autostart/manaradix-tray.desktop
%{_datadir}/icons/hicolor/*/apps/%{name}*.png

%post
# D-Bus: pick up the bus policy. dbus-daemon watches system.d itself,
# dbus-broker only watches the service directories.
%{_bindir}/systemctl reload dbus >/dev/null 2>&1 || \
    %{_bindir}/systemctl reload dbus-broker >/dev/null 2>&1 || true

# Usage collector timer: enabled exactly once -- on a fresh install, or on
# the first upgrade from a release that did not ship it ($1 -eq 1 alone
# would miss that case). The marker keeps later upgrades from re-enabling
# a timer the admin disabled.
if [ ! -e %{_sharedstatedir}/manaradix/.usage-timer-enabled ]; then
    %{_bindir}/systemctl enable --now manaradix-usage.timer >/dev/null 2>&1 || true
    touch %{_sharedstatedir}/manaradix/.usage-timer-enabled 2>/dev/null || true
fi

%preun
# Clean up any systemd units generated by the user's policies
if [ "$1" -eq 0 ]; then
    for unit in %{_sysconfdir}/systemd/system/manaradix-snapshot-*.timer \
                %{_sysconfdir}/systemd/system/manaradix-snapshot-*.service; do
        [ -f "$unit" ] || continue
        %{_bindir}/systemctl stop "$(basename "$unit")" 2>/dev/null || true
        %{_bindir}/systemctl disable "$(basename "$unit")" 2>/dev/null || true
    done
    %{_bindir}/systemctl stop manaradix-dbus.service 2>/dev/null || true

    # Stop and disable the usage collection timer
    %{_bindir}/systemctl stop manaradix-usage.timer >/dev/null 2>&1 || true
    %{_bindir}/systemctl disable manaradix-usage.timer >/dev/null 2>&1 || true
fi

%postun
# Runs on upgrade and erasure (the bus policy may already be gone).
# Full erase: drop the usage cache and the enable marker so the state
# directory can be removed.
if [ "$1" -eq 0 ]; then
    rm -f %{_sharedstatedir}/manaradix/usage.sqlite \
          %{_sharedstatedir}/manaradix/usage.sqlite-journal \
          %{_sharedstatedir}/manaradix/.usage-timer-enabled 2>/dev/null || :
fi
%{_bindir}/systemctl reload dbus >/dev/null 2>&1 || \
    %{_bindir}/systemctl reload dbus-broker >/dev/null 2>&1 || true

# --- Pre-upgrade snapshot trigger ---
# Registered when manaradix is installed; rpm fires it once at the start
# of every transaction that removes/upgrades files under /usr or /etc —
# before any file changes — so urpmi, dnf, and direct rpm all snapshot /
# ahead of updates. The script itself decides whether a snapshot is
# wanted (snapshot_before_upgrade in /etc/manaradix/config.toml, btrfs
# root) and must never fail the transaction.
%transfiletriggerun -- /usr /etc
%{_libexecdir}/manaradix/pre-upgrade
