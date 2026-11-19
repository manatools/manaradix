"""Tests for the snapshot removal-safety estimate (pure logic)."""

from unittest.mock import MagicMock

import pytest

from manaradix.core import removal_safety as rs

MIB = 1024 * 1024
GIB = 1024 * MIB


def usage(*, size=GIB, used=0, unallocated=0, ratio=2.0, reserve=512 * MIB,
          device_size=200 * GIB):
    overall = {
        "device_size": device_size,
        "unallocated": unallocated,
        "metadata": {"size": size, "used": used},
    }
    if ratio is not None:
        overall["metadata_ratio"] = ratio
    if reserve is not None:
        overall["global_reserve"] = reserve
    return {"device": {}, "overall": overall}


class TestAssessRemoval:
    def test_plenty_of_unallocated_is_ok(self) -> None:
        safety = rs.assess_removal(usage(used=900 * MIB, unallocated=100 * GIB))
        assert safety.level == rs.LEVEL_OK
        assert safety.is_safe and not safety.is_critical
        # 124 MiB free - 512 MiB reserve + 100 GiB / 2 (DUP)
        assert safety.headroom == 124 * MIB - 512 * MIB + 50 * GIB

    def test_full_metadata_no_unallocated_is_critical(self) -> None:
        # The classic btrfs dead end: metadata chunk half used, nothing
        # left to allocate — only the global reserve remains.
        safety = rs.assess_removal(usage(used=512 * MIB, unallocated=0))
        assert safety.level == rs.LEVEL_CRITICAL
        assert safety.headroom == 0
        assert safety.is_critical and not safety.is_safe

    def test_negative_headroom_is_critical(self) -> None:
        safety = rs.assess_removal(usage(used=GIB - 10 * MIB))
        assert safety.headroom < 0
        assert safety.level == rs.LEVEL_CRITICAL

    def test_warning_band(self) -> None:
        # headroom = 1 GiB - 512 MiB = 512 MiB = 1x reserve -> warning
        safety = rs.assess_removal(usage(used=0, unallocated=0))
        assert safety.headroom == 512 * MIB
        assert safety.level == rs.LEVEL_WARNING
        assert not safety.is_safe and not safety.is_critical

    @pytest.mark.parametrize(
        "headroom_factor, level",
        [(0.49, rs.LEVEL_CRITICAL), (0.5, rs.LEVEL_WARNING),
         (1.99, rs.LEVEL_WARNING), (2.0, rs.LEVEL_OK)],
    )
    def test_thresholds(self, headroom_factor, level) -> None:
        reserve = 100 * MIB
        free = int(reserve * (1 + headroom_factor))
        safety = rs.assess_removal(
            usage(size=GIB, used=GIB - free, reserve=reserve)
        )
        assert safety.level == level

    def test_metadata_ratio_halves_unallocated(self) -> None:
        dup = rs.assess_removal(usage(used=GIB, unallocated=2 * GIB, ratio=2.0))
        single = rs.assess_removal(
            usage(used=GIB, unallocated=2 * GIB, ratio=1.0)
        )
        assert single.headroom - dup.headroom == GIB

    def test_missing_ratio_defaults_to_one(self) -> None:
        safety = rs.assess_removal(
            usage(used=GIB, unallocated=4 * GIB, ratio=None)
        )
        assert safety.headroom == 4 * GIB - 512 * MIB

    def test_missing_reserve_uses_capped_default(self) -> None:
        big = rs.assess_removal(usage(reserve=None))
        assert big.reserve == rs.DEFAULT_GLOBAL_RESERVE
        small = rs.assess_removal(usage(reserve=None, device_size=GIB))
        assert small.reserve == GIB // 32

    @pytest.mark.parametrize(
        "bad",
        [None, {}, {"overall": {}}, {"overall": {"metadata": {}}},
         {"overall": {"metadata": {"size": "x", "used": 1}}},
         {"overall": {"metadata": {"size": True, "used": 1}}},
         "garbage", MagicMock()],
    )
    def test_unusable_input_is_unknown(self, bad) -> None:
        safety = rs.assess_removal(bad)
        assert safety.level == rs.LEVEL_UNKNOWN
        assert safety.is_safe and not safety.is_critical


class TestMessages:
    def test_safe_levels_have_no_text(self) -> None:
        for safety in (rs.UNKNOWN, rs.RemovalSafety(level=rs.LEVEL_OK)):
            assert rs.removal_summary(safety, "/") == ""
            assert rs.removal_details(safety) == ""
            assert rs.removal_advice(safety) == ""
            assert rs.removal_message(safety, "/") == ""

    def test_critical_message_names_mount_and_figures(self) -> None:
        safety = rs.assess_removal(usage(used=600 * MIB, unallocated=20 * MIB))
        text = rs.removal_message(safety, "/home")
        assert "/home" in text
        assert "424.0 MiB" in text      # free metadata
        assert "20.0 MiB" in text       # unallocated
        assert "balance" in text

    def test_negative_headroom_prints_as_zero(self) -> None:
        safety = rs.assess_removal(usage(used=GIB))
        assert "about 0 B left" in rs.removal_details(safety)

    def test_warning_message_differs_from_critical(self) -> None:
        warning = rs.assess_removal(usage())
        critical = rs.assess_removal(usage(used=GIB))
        assert rs.removal_summary(warning, "/") != rs.removal_summary(
            critical, "/"
        )
        assert rs.removal_advice(warning) != rs.removal_advice(critical)


class TestFindings:
    def test_only_unsafe_mounts_reported(self) -> None:
        findings = rs.removal_findings({
            "/": rs.assess_removal(usage(unallocated=100 * GIB)),
            "/home": rs.assess_removal(usage()),
            "/data": rs.assess_removal(usage(used=GIB)),
            "/mnt": rs.UNKNOWN,
        })
        assert [(f.finding_id, f.severity) for f in findings] == [
            ("removal:/home", "warning"),
            ("removal:/data", "critical"),
        ]
        assert all(f.check == "space" for f in findings)
        assert all(f.summary and f.details and f.action for f in findings)
