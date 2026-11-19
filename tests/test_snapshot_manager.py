"""Unit tests for SnapshotManager."""

import os
from datetime import datetime
from unittest.mock import MagicMock, patch

import pytest

from manaradix.core.btrfs_ops import (
    BtrfsError,
    BtrfsOps,
    InsufficientSpaceError,
    SnapshotNotFoundError,
)
from manaradix.core.snapshot_manager import SnapshotManager
from manaradix.model.snapshot import Snapshot, SnapshotType


def _make_snapshot(**kwargs) -> Snapshot:
    defaults = {
        "id": "2025-01-15_14-00-00",
        "subvolume": "/",
        "path": "/.snapshots/2025-01-15_14-00-00/root",
        "date": datetime(2025, 1, 15, 14, 0, 0),
        "type": SnapshotType.TIMED,
    }
    defaults.update(kwargs)
    return Snapshot(**defaults)


class TestSnapshotManagerCreate:
    @patch("subprocess.run")
    @patch("os.makedirs")
    @patch("builtins.open", new_callable=MagicMock)
    def test_create_writes_metadata(
        self,
        mock_file: MagicMock,
        mock_makedirs: MagicMock,
        mock_run: MagicMock,
    ) -> None:
        mock_run.return_value = MagicMock(
            returncode=0, stdout="", stderr=""
        )
        ops = BtrfsOps()
        mgr = SnapshotManager(ops)
        snap = mgr.create("/", description="test snapshot")

        assert snap.subvolume == "/"
        assert snap.description == "test snapshot"
        assert snap.type == SnapshotType.MANUAL
        assert len(mgr.get_journal()) == 1
        assert mgr.get_journal()[0]["action"] == "snapshot_created"

    def test_create_dry_run(self) -> None:
        ops = BtrfsOps()
        mgr = SnapshotManager(ops)
        snap = mgr.create("/", description="dry test", dry_run=True)
        assert snap.description == "dry test"
        # Journal should NOT have an entry for dry run
        assert len(mgr.get_journal()) == 0


class TestSnapshotManagerList:
    @patch.object(BtrfsOps, "list_snapshots")
    def test_list_all_delegates(self, mock_list: MagicMock) -> None:
        mock_list.return_value = [_make_snapshot(), _make_snapshot(id="snap2")]
        ops = BtrfsOps()
        mgr = SnapshotManager(ops)
        snaps = mgr.list_all("/")
        assert len(snaps) == 2

    def test_list_all_dry_run(self) -> None:
        ops = BtrfsOps()
        mgr = SnapshotManager(ops)
        snaps = mgr.list_all("/", dry_run=True)
        assert snaps == []


class TestSnapshotManagerGet:
    @patch.object(BtrfsOps, "list_snapshots")
    def test_get_found(self, mock_list: MagicMock) -> None:
        snap = _make_snapshot(id="target")
        mock_list.return_value = [snap, _make_snapshot(id="other")]
        ops = BtrfsOps()
        mgr = SnapshotManager(ops)
        assert mgr.get("target", "/") is snap

    @patch.object(BtrfsOps, "list_snapshots")
    def test_get_not_found(self, mock_list: MagicMock) -> None:
        mock_list.return_value = [_make_snapshot(id="other")]
        ops = BtrfsOps()
        mgr = SnapshotManager(ops)
        assert mgr.get("nonexistent", "/") is None


class TestSnapshotManagerDelete:
    @patch.object(BtrfsOps, "delete_snapshot")
    @patch("os.path.isdir", return_value=True)
    @patch("os.path.dirname", return_value="/.snapshots/2025-01-15_14-00-00")
    @patch("os.remove")
    @patch("os.listdir", return_value=[])
    @patch("shutil.rmtree")
    def test_delete_removes_metadata(
        self,
        mock_rmtree: MagicMock,
        mock_listdir: MagicMock,
        mock_remove: MagicMock,
        mock_dirname: MagicMock,
        mock_isdir: MagicMock,
        mock_delete: MagicMock,
    ) -> None:
        ops = BtrfsOps()
        mgr = SnapshotManager(ops)
        snap = _make_snapshot()
        mgr.delete(snap)
        mock_delete.assert_called_once_with(snap.path, dry_run=False)
        assert mgr.get_journal()[0]["action"] == "snapshot_deleted"

    def test_delete_missing_raises(self) -> None:
        ops = BtrfsOps()
        mgr = SnapshotManager(ops)
        snap = _make_snapshot(path="/nonexistent/path")
        with patch("os.path.isdir", return_value=False):
            with pytest.raises(SnapshotNotFoundError):
                mgr.delete(snap)


_GIB = 1024 ** 3


def _tight_usage(used: int = _GIB) -> dict:
    """A filesystem with full metadata chunks and nothing unallocated."""
    return {"device": {}, "overall": {
        "device_size": 100 * _GIB, "unallocated": 0, "metadata_ratio": 2.0,
        "global_reserve": 512 * 1024 ** 2,
        "metadata": {"size": _GIB, "used": used},
    }}


class TestSnapshotManagerRemovalSafety:
    def test_assesses_the_filesystem_usage(self) -> None:
        ops = MagicMock()
        ops.filesystem_usage.return_value = _tight_usage()
        safety = SnapshotManager(ops).removal_safety("/home")
        ops.filesystem_usage.assert_called_once_with("/home")
        assert safety.is_critical

    def test_probe_failure_is_unknown(self) -> None:
        ops = MagicMock()
        ops.filesystem_usage.side_effect = RuntimeError("boom")
        assert SnapshotManager(ops).removal_safety("/").level == "unknown"

    @patch("os.path.isdir", return_value=True)
    def test_check_space_refuses_before_touching_anything(
        self, _isdir: MagicMock
    ) -> None:
        ops = MagicMock()
        ops.filesystem_usage.return_value = _tight_usage()
        mgr = SnapshotManager(ops)
        snap = _make_snapshot()
        with pytest.raises(InsufficientSpaceError) as excinfo:
            mgr.delete(snap, check_space=True)
        assert excinfo.value.safety.is_critical
        assert "balance" in str(excinfo.value)
        ops.delete_snapshot.assert_not_called()
        assert mgr.get_journal() == []

    @patch("os.listdir", return_value=["root"])
    @patch("os.path.isfile", return_value=False)
    @patch("os.path.isdir", return_value=True)
    def test_check_space_lets_warning_level_through(
        self, _isdir, _isfile, _listdir
    ) -> None:
        ops = MagicMock()
        ops.filesystem_usage.return_value = _tight_usage(used=0)
        mgr = SnapshotManager(ops)
        assert mgr.removal_safety("/").level == "warning"
        mgr.delete(_make_snapshot(), check_space=True)
        ops.delete_snapshot.assert_called_once()

    @patch("os.listdir", return_value=["root"])
    @patch("os.path.isfile", return_value=False)
    @patch("os.path.isdir", return_value=True)
    def test_default_delete_never_checks_space(
        self, _isdir, _isfile, _listdir
    ) -> None:
        """Automated pruning must always try: it is what frees space."""
        ops = MagicMock()
        ops.filesystem_usage.return_value = _tight_usage()
        SnapshotManager(ops).delete(_make_snapshot())
        ops.delete_snapshot.assert_called_once()
        ops.filesystem_usage.assert_not_called()

    @patch("os.listdir", return_value=["root"])
    @patch("os.path.isfile", return_value=False)
    @patch("os.path.isdir", return_value=True)
    def test_prune_warns_but_proceeds(
        self, _isdir, _isfile, _listdir, caplog
    ) -> None:
        ops = MagicMock()
        ops.filesystem_usage.return_value = _tight_usage()
        ops.list_snapshots.return_value = [
            _make_snapshot(id=f"s{i}", path=f"/.snapshots/s{i}/root")
            for i in range(3)
        ]
        for snap in ops.list_snapshots.return_value:
            snap.schedule = "daily"
        mgr = SnapshotManager(ops)
        with caplog.at_level("WARNING"):
            deleted = mgr.prune("/", "daily", keep_count=1)
        assert len(deleted) == 2
        assert ops.delete_snapshot.call_count == 2
        assert any("removal" in r.getMessage() for r in caplog.records)


class TestSnapshotManagerRename:
    @patch.object(BtrfsOps, "write_snapshot_info")
    def test_rename_updates_description(self, mock_write: MagicMock) -> None:
        ops = BtrfsOps()
        mgr = SnapshotManager(ops)
        snap = _make_snapshot(description="old name")
        updated = mgr.rename(snap, "new name")
        assert updated.description == "new name"
        mock_write.assert_called_once()
        assert mgr.get_journal()[0]["action"] == "snapshot_renamed"


class TestSnapshotManagerJournal:
    def test_get_journal_is_copy(self) -> None:
        ops = BtrfsOps()
        mgr = SnapshotManager(ops)
        mgr._journal_op("test", {"key": "value"})
        journal = mgr.get_journal()
        journal.append({"mutated": True})
        assert len(mgr.get_journal()) == 1  # original unchanged


class TestSnapshotManagerExport:
    def test_export_read_only_snapshot(self) -> None:
        ops = BtrfsOps()
        mgr = SnapshotManager(ops)
        snap = _make_snapshot(type=SnapshotType.READ_ONLY)
        # Dry run — should not raise
        mgr.export_snapshot(snap, "/tmp/export.btrfs", dry_run=True)

    def test_export_read_write_raises(self) -> None:
        ops = BtrfsOps()
        mgr = SnapshotManager(ops)
        snap = _make_snapshot(type=SnapshotType.MANUAL)
        with pytest.raises(ValueError, match="read-only"):
            mgr.export_snapshot(snap, "/tmp/export.btrfs")

    @patch("subprocess.run")
    @patch("builtins.open", new_callable=MagicMock)
    def test_export_runs_btrfs_send(
        self,
        mock_file: MagicMock,
        mock_run: MagicMock,
    ) -> None:
        ops = BtrfsOps()
        mgr = SnapshotManager(ops)
        snap = _make_snapshot(type=SnapshotType.READ_ONLY)
        mgr.export_snapshot(snap, "/tmp/export.btrfs")
        mock_run.assert_called_once()
        args = mock_run.call_args[0][0]
        assert "send" in args


class TestSnapshotManagerBrowse:
    @patch("os.makedirs")
    def test_browse_mounts_snapshot(self, mock_makedirs: MagicMock) -> None:
        ops = MagicMock(spec=BtrfsOps)
        mgr = SnapshotManager(ops)
        snap = _make_snapshot()
        mgr.browse(snap, "/mnt/test-browse")
        ops.mount_subvolume.assert_called_once_with(
            snap.path, "/mnt/test-browse", dry_run=False
        )

    @patch("os.makedirs")
    def test_browse_dry_run(self, mock_makedirs: MagicMock) -> None:
        ops = MagicMock(spec=BtrfsOps)
        mgr = SnapshotManager(ops)
        snap = _make_snapshot()
        mgr.browse(snap, "/mnt/test-browse", dry_run=True)
        ops.mount_subvolume.assert_called_once_with(
            snap.path, "/mnt/test-browse", dry_run=True
        )

    @patch("os.makedirs")
    def test_browse_mount_failure(self, mock_makedirs: MagicMock) -> None:
        ops = MagicMock(spec=BtrfsOps)
        ops.mount_subvolume.side_effect = BtrfsError("mount: permission denied")
        mgr = SnapshotManager(ops)
        snap = _make_snapshot()
        with pytest.raises(BtrfsError, match="Failed to mount snapshot at /mnt/manaradix-snapshot"):
            mgr.browse(snap)

    def test_unbrowse_unmounts(self) -> None:
        ops = MagicMock(spec=BtrfsOps)
        mgr = SnapshotManager(ops)
        mgr.unbrowse("/mnt/test-browse")
        ops.umount.assert_called_once_with("/mnt/test-browse", dry_run=False)

    def test_unbrowse_failure(self) -> None:
        ops = MagicMock(spec=BtrfsOps)
        ops.umount.side_effect = BtrfsError("umount: target is busy")
        mgr = SnapshotManager(ops)
        with pytest.raises(BtrfsError, match="Failed to unmount /mnt/test-browse"):
            mgr.unbrowse("/mnt/test-browse")


class TestSnapshotManagerCreateWithSchedule:
    @patch("subprocess.run")
    @patch("os.makedirs")
    @patch("builtins.open", new_callable=MagicMock)
    def test_create_with_schedule(
        self,
        mock_file: MagicMock,
        mock_makedirs: MagicMock,
        mock_run: MagicMock,
    ) -> None:
        mock_run.return_value = MagicMock(returncode=0, stdout="", stderr="")
        ops = BtrfsOps()
        mgr = SnapshotManager(ops)
        snap = mgr.create(
            "/", description="daily snapshot",
            snapshot_type=SnapshotType.TIMED, schedule="daily",
        )
        assert snap.schedule == "daily"
        assert snap.type == SnapshotType.TIMED


class TestSnapshotManagerPrune:
    def _snap(self, id: str, schedule: str, days_ago: int = 0) -> Snapshot:
        """Helper to build a snapshot at a relative date."""
        from datetime import timedelta

        return Snapshot(
            id=id,
            subvolume="/",
            path=f"/.snapshots/{id}/root",
            date=datetime(2025, 1, 15, 14, 0, 0) - timedelta(days=days_ago),
            type=SnapshotType.TIMED,
            schedule=schedule,
        )

    @patch.object(BtrfsOps, "list_snapshots")
    @patch.object(BtrfsOps, "delete_snapshot")
    @patch("os.path.isdir", return_value=True)
    @patch("os.path.dirname")
    @patch("os.remove")
    @patch("os.listdir", return_value=[])
    @patch("shutil.rmtree")
    def test_prune_keeps_count(
        self,
        mock_rmtree: MagicMock,
        mock_listdir: MagicMock,
        mock_remove: MagicMock,
        mock_dirname: MagicMock,
        mock_isdir: MagicMock,
        mock_delete: MagicMock,
        mock_list: MagicMock,
    ) -> None:
        mock_list.return_value = [
            self._snap("s1", "daily", days_ago=0),
            self._snap("s2", "daily", days_ago=1),
            self._snap("s3", "daily", days_ago=2),
            self._snap("s4", "daily", days_ago=3),
            self._snap("s5", "daily", days_ago=4),
        ]
        ops = BtrfsOps()
        mgr = SnapshotManager(ops)
        deleted = mgr.prune("/", "daily", keep_count=3)

        assert len(deleted) == 2
        assert "s4" in deleted
        assert "s5" in deleted
        assert "s1" not in deleted
        assert mock_delete.call_count == 2

    @patch.object(BtrfsOps, "list_snapshots")
    @patch.object(BtrfsOps, "delete_snapshot")
    @patch("os.path.isdir", return_value=True)
    @patch("os.path.dirname")
    @patch("os.remove")
    @patch("os.listdir", return_value=[])
    @patch("shutil.rmtree")
    def test_prune_no_excess(
        self,
        mock_rmtree: MagicMock,
        mock_listdir: MagicMock,
        mock_remove: MagicMock,
        mock_dirname: MagicMock,
        mock_isdir: MagicMock,
        mock_delete: MagicMock,
        mock_list: MagicMock,
    ) -> None:
        mock_list.return_value = [self._snap("s1", "daily")]
        ops = BtrfsOps()
        mgr = SnapshotManager(ops)
        deleted = mgr.prune("/", "daily", keep_count=5)
        assert deleted == []
        mock_delete.assert_not_called()

    @patch.object(BtrfsOps, "list_snapshots")
    @patch.object(BtrfsOps, "delete_snapshot")
    @patch("os.path.isdir", return_value=True)
    @patch("os.path.dirname")
    @patch("os.remove")
    @patch("os.listdir", return_value=[])
    @patch("shutil.rmtree")
    def test_prune_different_schedule_unaffected(
        self,
        mock_rmtree: MagicMock,
        mock_listdir: MagicMock,
        mock_remove: MagicMock,
        mock_dirname: MagicMock,
        mock_isdir: MagicMock,
        mock_delete: MagicMock,
        mock_list: MagicMock,
    ) -> None:
        mock_list.return_value = [
            self._snap("s1", "daily", days_ago=0),
            self._snap("s2", "hourly", days_ago=1),
            self._snap("s3", "hourly", days_ago=2),
            self._snap("s4", "daily", days_ago=3),
        ]
        ops = BtrfsOps()
        mgr = SnapshotManager(ops)
        deleted = mgr.prune("/", "daily", keep_count=1)
        # Only daily snapshots should be considered; s4 is excess
        assert len(deleted) == 1
        assert "s4" in deleted
        # hourly snapshots untouched
        assert "s2" not in deleted
        assert "s3" not in deleted

    @patch.object(BtrfsOps, "list_snapshots")
    @patch.object(BtrfsOps, "delete_snapshot")
    @patch("os.path.isdir", return_value=True)
    @patch("os.path.dirname")
    @patch("os.remove")
    @patch("os.listdir", return_value=[])
    @patch("shutil.rmtree")
    def test_prune_dry_run(
        self,
        mock_rmtree: MagicMock,
        mock_listdir: MagicMock,
        mock_remove: MagicMock,
        mock_dirname: MagicMock,
        mock_isdir: MagicMock,
        mock_delete: MagicMock,
        mock_list: MagicMock,
    ) -> None:
        mock_list.return_value = [
            self._snap("s1", "daily", days_ago=0),
            self._snap("s2", "daily", days_ago=1),
        ]
        ops = BtrfsOps()
        mgr = SnapshotManager(ops)
        deleted = mgr.prune("/", "daily", keep_count=1, dry_run=True)
        assert len(deleted) == 1
        # delete_snapshot was called with dry_run=True (no real delete)
        call_kwargs = mock_delete.call_args
        assert call_kwargs[1].get("dry_run") is True

    def test_prune_negative_keep_count(self) -> None:
        ops = BtrfsOps()
        mgr = SnapshotManager(ops)
        with pytest.raises(ValueError, match="non-negative"):
            mgr.prune("/", "daily", keep_count=-1)


class TestSnapshotListCache:
    """PERF-01: list_all caches the subvolume list + sidecar reads when
    the snapshot set is unchanged."""

    def _manager(self, snapshot_dir: str = ".snapshots") -> SnapshotManager:
        return SnapshotManager(BtrfsOps(snapshot_dir=snapshot_dir))

    @patch.object(BtrfsOps, "list_snapshots")
    def test_cached_within_ttl(self, mock_list: MagicMock) -> None:
        mock_list.return_value = [_make_snapshot()]
        mgr = self._manager()
        first = mgr.list_all()
        second = mgr.list_all()
        assert first is second
        mock_list.assert_called_once()

    @patch.object(BtrfsOps, "list_snapshots")
    def test_mutation_invalidates(self, mock_list: MagicMock) -> None:
        mock_list.return_value = []
        mgr = self._manager()
        mgr.list_all()
        # An unrelated mutation must force a refetch on the next call.
        mgr._invalidate_list_cache()
        mgr.list_all()
        assert mock_list.call_count == 2

    @patch.object(BtrfsOps, "list_snapshots")
    def test_create_invalidates(self, mock_list: MagicMock, tmp_path) -> None:
        mock_list.return_value = []
        ops = BtrfsOps(snapshot_dir=str(tmp_path / "snaps"))
        mgr = SnapshotManager(ops)
        mgr.list_all()
        with patch.object(BtrfsOps, "create_snapshot") as mock_create, \
                patch("os.makedirs"), patch("builtins.open", new_callable=MagicMock):
            mock_create.return_value = _make_snapshot()
            mgr.create("/", description="x")
        mgr.list_all()
        assert mock_list.call_count == 2

    @patch.object(BtrfsOps, "list_snapshots")
    def test_dir_mtime_invalidates(self, mock_list: MagicMock, tmp_path) -> None:
        mock_list.return_value = []
        snap_dir = tmp_path / "snaps"
        snap_dir.mkdir()
        mgr = SnapshotManager(BtrfsOps(snapshot_dir=str(snap_dir)))
        mgr.list_all()
        os.utime(snap_dir)  # external directory change
        mgr.list_all()
        assert mock_list.call_count == 2

    @patch.object(BtrfsOps, "list_snapshots")
    def test_ttl_expiry_refetches(self, mock_list: MagicMock) -> None:
        mock_list.return_value = []
        mgr = self._manager()
        # TTL is 2 s: hits at 100.0 and 101.0, expires before 103.0.
        with patch("manaradix.core.snapshot_manager.time.monotonic",
                   side_effect=[100.0, 101.0, 103.0]):
            mgr.list_all()
            mgr.list_all()
            mgr.list_all()
        assert mock_list.call_count == 2

    @patch.object(BtrfsOps, "list_snapshots")
    def test_dry_run_not_cached(self, mock_list: MagicMock) -> None:
        mock_list.return_value = []
        mgr = self._manager()
        mgr.list_all(dry_run=True)
        mgr.list_all(dry_run=True)
        assert mock_list.call_count == 2
