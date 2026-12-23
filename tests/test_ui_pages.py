"""Page behaviour tests (dashboard navigation, snapshots error surfacing).

The page callbacks are plain methods over the core services, so they can
be exercised directly with a stubbed ``AppContext`` (no renderer, no
display) — the renderer itself is covered by ``test_ui_renderer``.
"""

from unittest.mock import MagicMock

from manaradix.model.snapshot import SnapshotType
from manaradix.ui.pages.about import AboutPage
from manaradix.ui.pages.dashboard import DashboardPage
from manaradix.ui.pages.settings import SettingsPage
from manaradix.ui.pages.snapshots import SnapshotsPage


class FakeRenderer:
    """Minimal renderer stub recording navigation calls."""

    def __init__(self):
        self.navigations = []

    def navigate(self, page_id):
        self.navigations.append(page_id)


# ---------------------------------------------------------------------------
# About page
# ---------------------------------------------------------------------------


class TestAboutPageLayout:
    def test_grid_identity_details_license_resources(self) -> None:
        """2×2 grid: identity (small logo + description) | details,
        license notice | resources — the GPL notice wraps at a readable
        half-width measure."""
        page = AboutPage(app_context=None)
        model = page.build_model()
        assert model.rows == [
            ["identity", "details"],
            ["license", "resources"],
        ]
        by_id = {s["id"]: s for s in model.sections}
        # Identity: the pre-scaled About logo plus a wrapped description.
        identity = [f["widget"] for f in by_id["identity"]["fields"]]
        assert identity == ["image", "label"]
        assert by_id["identity"]["fields"][-1]["wrap"] is True
        # License: stated once, inside the License section.
        license_ids = [f["id"] for f in by_id["license"]["fields"]]
        assert license_ids == ["about_license", "about_gpl"]
        details_ids = [f["id"] for f in by_id["details"]["fields"]]
        assert "about_license" not in details_ids
        # Resources: website, bug tracker, manual, translators credit.
        resource_ids = [f["id"] for f in by_id["resources"]["fields"]]
        assert resource_ids == [
            "about_website", "about_bugs", "about_manual", "about_translators",
        ]

    def test_small_about_logo_preferred(self) -> None:
        """The identity section uses the pre-scaled 180px raster, not the
        full-size logo."""
        page = AboutPage(app_context=None)
        model = page.build_model()
        image = next(
            f for s in model.sections for f in s["fields"]
            if f["widget"] == "image"
        )
        assert image["path"].endswith("manaradix-about.png")


# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------


class TestDashboardQuickActions:
    def test_create_snapshot_navigates_to_snapshots_page(self) -> None:
        page = DashboardPage(app_context=None)
        page.renderer = FakeRenderer()
        page.on_create_snapshot()
        assert page.renderer.navigations == [SnapshotsPage.page_id]

    def test_create_snapshot_without_renderer_is_noop(self) -> None:
        page = DashboardPage(app_context=None)
        page.on_create_snapshot()  # must not raise


# ---------------------------------------------------------------------------
# Snapshots page
# ---------------------------------------------------------------------------


def _app(snapshot_manager=None) -> MagicMock:
    app = MagicMock()
    app.snapshot_manager = snapshot_manager or MagicMock()
    app.snapshot_manager.list_all.return_value = []
    return app


def _mounts_app() -> MagicMock:
    """An app whose system exposes two btrfs mounts (/ and /home)."""
    app = _app()
    app.btrfs_ops.btrfs_mounts.return_value = [
        {"target": "/", "source": "/dev/nvme0n1p3", "uuid": "u1"},
        {"target": "/home", "source": "/dev/mapper/crypt", "uuid": "u2"},
    ]
    return app


def _mounts_with_browse_app() -> MagicMock:
    """The same, plus a stale browse mount of a snapshot."""
    app = _mounts_app()
    app.btrfs_ops.btrfs_mounts.return_value.append(
        {
            "target": "/mnt/manaradix-snapshot",
            "source": "/.snapshots/2026-08-04_12-31-46/root",
            "uuid": "u1",
        },
    )
    return app


class TestSnapshotsPageLayout:
    def test_actions_are_first_row_and_horizontal(self) -> None:
        page = SnapshotsPage(app_context=_app())
        model = page.build_model()
        actions = model.sections[0]
        assert actions["title"] == "Actions"
        assert actions["horizontal"] is True
        buttons = [f for f in actions["fields"] if f["widget"] == "button"]
        assert [b["id"] for b in buttons] == [
            "btn_create", "btn_delete", "btn_restore",
            "btn_browse", "btn_export",
        ]

    def test_error_banner_precedes_actions(self) -> None:
        app = _app()
        app.snapshot_manager.create.side_effect = PermissionError(13, "nope")
        page = SnapshotsPage(app_context=app)
        page.on_create_snapshot()
        model = page.build_model()
        assert model.sections[0]["title"] == "Error"
        assert model.sections[1]["title"] == "Actions"
        assert model.sections[1]["horizontal"] is True


def _safety_app(level: str) -> MagicMock:
    """An app with one snapshot whose filesystem is at *level*."""
    from manaradix.core.removal_safety import RemovalSafety

    app = _app()
    snap = MagicMock(id="s1", path="/.snapshots/s1/root")
    app.snapshot_manager.list_all.return_value = []
    app.snapshot_manager.get.return_value = snap
    app.snapshot_manager.removal_safety.return_value = RemovalSafety(
        level=level, headroom=0, reserve=1, metadata_free=0, unallocated=0,
    )
    return app


class TestSnapshotsPageRemovalSafety:
    """Warn before free space gets too low to remove snapshots."""

    def test_no_banner_when_safe_or_unknown(self) -> None:
        for level in ("ok", "unknown"):
            model = SnapshotsPage(app_context=_safety_app(level)).build_model()
            assert model.sections[0]["title"] == "Actions"

    def test_unassessable_filesystem_shows_no_banner(self) -> None:
        app = _app()
        app.snapshot_manager.removal_safety.side_effect = RuntimeError("x")
        model = SnapshotsPage(app_context=app).build_model()
        assert model.sections[0]["title"] == "Actions"

    def test_warning_banner_precedes_actions(self) -> None:
        app = _safety_app("warning")
        page = SnapshotsPage(app_context=app)
        model = page.build_model()
        assert model.sections[0]["title"] == "Warning"
        assert model.sections[1]["title"] == "Actions"
        label = model.sections[0]["fields"][0]
        assert label["id"] == "removal_warning_label"
        assert "/" in label["text"]
        app.snapshot_manager.removal_safety.assert_called_with("/")

    def test_banner_follows_the_target(self) -> None:
        app = _safety_app("critical")
        page = SnapshotsPage(app_context=app)
        page.on_create_target_change("/home")
        model = page.build_model()
        app.snapshot_manager.removal_safety.assert_called_with("/home")
        assert "/home" in model.sections[0]["fields"][0]["text"]

    def test_warning_level_deletes_at_once(self) -> None:
        app = _safety_app("warning")
        page = SnapshotsPage(app_context=app)
        page.on_select_snapshot({"ID": "s1"})
        page.on_delete_snapshot()
        app.snapshot_manager.delete.assert_called_once()

    def test_critical_level_needs_a_second_request(self) -> None:
        app = _safety_app("critical")
        page = SnapshotsPage(app_context=app)
        page.on_select_snapshot({"ID": "s1"})

        page.on_delete_snapshot()
        app.snapshot_manager.delete.assert_not_called()
        ids = [f["id"] for f in page.build_model().sections[0]["fields"]]
        assert ids == ["removal_warning_label", "removal_confirm_label"]

        page.on_delete_snapshot()
        app.snapshot_manager.delete.assert_called_once()
        ids = [f["id"] for f in page.build_model().sections[0]["fields"]]
        assert ids == ["removal_warning_label"]

    def test_selecting_another_row_disarms_the_confirmation(self) -> None:
        app = _safety_app("critical")
        page = SnapshotsPage(app_context=app)
        page.on_select_snapshot({"ID": "s1"})
        page.on_delete_snapshot()
        page.on_select_snapshot({"ID": "s2"})
        app.snapshot_manager.get.return_value = MagicMock(id="s2")
        page.on_delete_snapshot()
        app.snapshot_manager.delete.assert_not_called()

    def test_snapshot_table_has_a_context_menu(self) -> None:
        page = SnapshotsPage(app_context=_app())
        model = page.build_model()
        tree = next(
            f for s in model.sections for f in s["fields"]
            if f.get("id") == "snapshot_tree"
        )
        menu = tree["context_menu"]
        assert [m and m["label"] for m in menu] == [
            "Delete", "Restore", None, "Browse", "Export",
        ]
        assert menu[0]["callback"] == page.on_delete_snapshot


class TestSnapshotsPageTarget:
    """The page works on a chosen btrfs mount (default /)."""

    def test_target_dropdown_lists_mounts(self) -> None:
        page = SnapshotsPage(app_context=_mounts_app())
        model = page.build_model()
        actions = model.sections[0]
        target = next(
            f for f in actions["fields"] if f["id"] == "create_target"
        )
        assert target["widget"] == "dropdown"
        assert target["options"] == ["/", "/home"]
        assert target["selected"] == "/"

    def test_create_defaults_to_root(self) -> None:
        app = _mounts_app()
        page = SnapshotsPage(app_context=app)
        page.on_create_snapshot()
        app.snapshot_manager.create.assert_called_once_with(
            subvolume="/",
            mount="/",
            description="Manual snapshot",
            read_only=True,
            snapshot_type=SnapshotType.MANUAL,
        )

    def test_create_uses_selected_target(self) -> None:
        app = _mounts_app()
        page = SnapshotsPage(app_context=app)
        page.on_create_target_change("/home")
        page.on_create_snapshot()
        app.snapshot_manager.create.assert_called_once_with(
            subvolume="/home",
            mount="/home",
            description="Manual snapshot",
            read_only=True,
            snapshot_type=SnapshotType.MANUAL,
        )

    def test_list_follows_selected_target(self) -> None:
        app = _mounts_app()
        page = SnapshotsPage(app_context=app)
        page.on_create_target_change("/home")
        page.build_model()
        app.snapshot_manager.list_all.assert_called_with(mount="/home")

    def test_targets_fallback_to_root_when_mounts_unreadable(self) -> None:
        # _app() leaves btrfs_mounts returning a non-iterable MagicMock
        page = SnapshotsPage(app_context=_app())
        assert page._create_targets() == ["/"]

    def test_browse_mount_is_not_a_target(self) -> None:
        """A snapshot mounted for browsing must not appear in the target
        list: it is a temporary view, not a place to create snapshots."""
        page = SnapshotsPage(app_context=_mounts_with_browse_app())
        assert page._create_targets() == ["/", "/home"]

    def test_every_action_resolves_on_selected_target(self) -> None:
        """Delete/restore/browse/export/rename must look the snapshot up
        on the chosen mount — ``get()`` defaults to "/", which silently
        misses snapshots of other mounts (e.g. /home)."""
        app = _mounts_app()
        page = SnapshotsPage(app_context=app)
        page.on_create_target_change("/home")
        for action in (
            page.on_delete_snapshot,
            page.on_restore_snapshot,
            page.on_browse_snapshot,
            page.on_export_snapshot,
            page.on_rename_snapshot,
        ):
            page.on_select_snapshot({"ID": "s1"})
            app.snapshot_manager.get.reset_mock()
            action()
            app.snapshot_manager.get.assert_called_once_with(
                "s1", mount="/home",
            )


class TestSnapshotsPageErrors:
    def test_failed_create_is_surfaced_in_model(self) -> None:
        app = _app()
        app.snapshot_manager.create.side_effect = PermissionError(
            13, "Permission denied"
        )
        page = SnapshotsPage(app_context=app)
        page.on_create_snapshot()

        model = page.build_model()
        assert model.sections[0]["title"] == "Error"
        labels = [
            f for f in model.sections[0]["fields"] if f["widget"] == "label"
        ]
        assert "Permission denied" in labels[0]["text"]

    def test_successful_create_clears_previous_error(self) -> None:
        app = _app()
        page = SnapshotsPage(app_context=app)
        # First attempt fails, then succeeds.
        app.snapshot_manager.create.side_effect = PermissionError(13, "nope")
        page.on_create_snapshot()
        assert page.build_model().sections[0]["title"] == "Error"

        app.snapshot_manager.create.side_effect = None
        page.on_create_snapshot()
        assert all(
            s["title"] != "Error" for s in page.build_model().sections
        )

    def test_vanished_selection_is_surfaced_not_silent(self) -> None:
        """A selected snapshot that no longer resolves must show an
        error banner instead of a silent no-op (the old behaviour hid
        the /home lookup bug completely)."""
        app = _app()
        app.snapshot_manager.get.return_value = None
        page = SnapshotsPage(app_context=app)
        page.on_select_snapshot({"ID": "gone"})
        page.on_delete_snapshot()
        app.snapshot_manager.delete.assert_not_called()
        assert page._selected_snapshot_id is None
        model = page.build_model()
        assert model.sections[0]["title"] == "Error"
        assert "gone" in model.sections[0]["fields"][0]["text"]


# ---------------------------------------------------------------------------
# Settings page
# ---------------------------------------------------------------------------


class TestSettingsPreUpgradeToggle:
    def test_toggle_on_installs_missing_script(self, tmp_path, monkeypatch) -> None:
        """A development checkout has no RPM: enabling installs the
        trigger script on demand (same contract as the Triggers page)."""
        import manaradix.core.pre_upgrade as pre_upgrade_mod

        script = tmp_path / "libexec" / "manaradix" / "pre-upgrade"
        monkeypatch.setattr(pre_upgrade_mod, "SCRIPT_PATH", str(script))
        page = SettingsPage(app_context=_app())
        page.on_snapshot_before_upgrade_toggle(True)
        assert script.is_file()
        assert page.app.config_store.snapshot_before_upgrade is True

    def test_toggle_on_with_script_present_skips_install(
        self, tmp_path, monkeypatch
    ) -> None:
        monkeypatch.setattr("manaradix.ui.pages.settings.is_installed", lambda: True)
        page = SettingsPage(app_context=_app())
        page.on_snapshot_before_upgrade_toggle(True)
        assert page.app.config_store.snapshot_before_upgrade is True

    def test_toggle_off_never_installs(self, tmp_path, monkeypatch) -> None:
        page = SettingsPage(app_context=_app())
        page.app.config_store.snapshot_before_upgrade = True
        page.on_snapshot_before_upgrade_toggle(False)
        assert page.app.config_store.snapshot_before_upgrade is False

    def test_install_failure_keeps_flag_off(self, tmp_path, monkeypatch) -> None:
        """Without the script the trigger cannot fire: a failed install
        must not leave the flag on promising snapshots that cannot
        happen."""
        # The host may already carry the RPM-installed script: force the
        # missing-script path so the failing install is actually reached.
        monkeypatch.setattr("manaradix.ui.pages.settings.is_installed", lambda: False)
        monkeypatch.setattr(
            "manaradix.ui.pages.settings.install_script",
            MagicMock(side_effect=PermissionError(13, "nope")),
        )
        page = SettingsPage(app_context=_app())
        page.app.config_store.snapshot_before_upgrade = False
        page.on_snapshot_before_upgrade_toggle(True)
        # The failed install left the flag untouched.
        assert page.app.config_store.snapshot_before_upgrade is False
