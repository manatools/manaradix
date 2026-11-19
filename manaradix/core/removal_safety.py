"""Snapshot removal safety — is there room left to delete snapshots?

Btrfs is copy-on-write all the way down: *removing* a snapshot is itself
a write.  Dropping the snapshot's references rewrites metadata tree
blocks (the snapshot's extents are merged back into the extent tree),
and every rewritten block needs a free metadata block first.  On a
filesystem whose metadata chunks are full and that has no unallocated
space left to create a new one, ``btrfs subvolume delete`` fails with
``ENOSPC`` — the user cannot free space *because* there is no space.

This module estimates how close a filesystem is to that state from the
dict returned by :meth:`BtrfsOps.filesystem_usage`, so every front end
(CLI, GUI, tray applet) can warn **before** removal becomes impossible.

The estimate::

    headroom = (metadata.size - metadata.used - global_reserve)
               + unallocated / metadata_ratio

i.e. the metadata bytes still writable: what is free inside the
allocated metadata chunks (minus the kernel's global reserve, which is
carved out of them) plus what new metadata chunks could still be
allocated (``DUP``/``RAID1`` metadata costs ``metadata_ratio`` raw
bytes per usable byte).  It is compared against the global reserve —
the kernel's own measure of "the minimum needed to get out of
trouble" on this filesystem:

==========  =============================================
level       condition
==========  =============================================
ok          ``headroom >= 2 * reserve``
warning     ``reserve / 2 <= headroom < 2 * reserve``
critical    ``headroom < reserve / 2``
unknown     the usage dict lacks the metadata figures
==========  =============================================

Pure logic: no subprocess, no UI imports.  It is an *estimate* — the
exact cost of a deletion depends on how much the snapshot shares — so
it never blocks an operation on its own; callers decide (the CLI asks
for ``--force``, the GUI for a second confirmation, pruning timers
just log it, because pruning is what frees the space).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional

from manaradix.i18n import _

#: Assessment levels, safest first.
LEVEL_OK = "ok"
LEVEL_WARNING = "warning"
LEVEL_CRITICAL = "critical"
LEVEL_UNKNOWN = "unknown"

#: Global reserve assumed when ``btrfs filesystem usage`` does not report
#: one (the kernel caps the real reserve at 512 MiB).
DEFAULT_GLOBAL_RESERVE = 512 * 1024 * 1024

#: The assumed reserve never exceeds this fraction of the device, so a
#: tiny filesystem is not flagged forever.
_RESERVE_DEVICE_FRACTION = 32

#: ``headroom < reserve * WARNING_FACTOR`` → warning.
WARNING_FACTOR = 2.0
#: ``headroom < reserve * CRITICAL_FACTOR`` → critical.
CRITICAL_FACTOR = 0.5


@dataclass(frozen=True)
class RemovalSafety:
    """Estimated room left for snapshot removal on one filesystem.

    Attributes:
        level: ``"ok"``, ``"warning"``, ``"critical"`` or ``"unknown"``.
        headroom: Metadata bytes still writable (may be negative when
            the filesystem is already eating into its global reserve).
        reserve: The reference amount *headroom* is compared against.
        metadata_free: Free bytes inside the allocated metadata chunks.
        unallocated: Raw bytes not yet allocated to any chunk.
    """

    level: str
    headroom: int = 0
    reserve: int = 0
    metadata_free: int = 0
    unallocated: int = 0

    @property
    def is_safe(self) -> bool:
        """True unless the level is ``warning`` or ``critical``."""
        return self.level not in (LEVEL_WARNING, LEVEL_CRITICAL)

    @property
    def is_critical(self) -> bool:
        """True when removal is estimated to fail (or nearly so)."""
        return self.level == LEVEL_CRITICAL


UNKNOWN = RemovalSafety(level=LEVEL_UNKNOWN)


def _int(value: Any) -> Optional[int]:
    """*value* as a non-bool int, or None (tolerates mocks/garbage)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return int(value)


def assess_removal(usage: Any) -> RemovalSafety:
    """Estimate whether snapshots can still be removed safely.

    Args:
        usage: The dict returned by
            :meth:`~manaradix.core.btrfs_ops.BtrfsOps.filesystem_usage`
            (or its D-Bus ``FilesystemUsage`` twin).  Anything else —
            an empty dict, a failed query — yields ``unknown``.

    Returns:
        The assessment; ``level == "unknown"`` when the metadata
        figures are missing, so a broken probe never raises an alarm.
    """
    if not isinstance(usage, dict):
        return UNKNOWN
    overall = usage.get("overall")
    if not isinstance(overall, dict):
        return UNKNOWN
    metadata = overall.get("metadata")
    if not isinstance(metadata, dict):
        return UNKNOWN
    size = _int(metadata.get("size"))
    used = _int(metadata.get("used"))
    if size is None or used is None:
        return UNKNOWN

    unallocated = max(_int(overall.get("unallocated")) or 0, 0)
    ratio = overall.get("metadata_ratio")
    if isinstance(ratio, bool) or not isinstance(ratio, (int, float)) or ratio < 1:
        ratio = 1.0

    reserve = _int(overall.get("global_reserve"))
    if reserve is None or reserve <= 0:
        reserve = DEFAULT_GLOBAL_RESERVE
        device_size = _int(overall.get("device_size"))
        if device_size and device_size > 0:
            reserve = min(reserve, device_size // _RESERVE_DEVICE_FRACTION)

    metadata_free = max(size - used, 0)
    headroom = metadata_free - reserve + int(unallocated / ratio)

    if headroom < reserve * CRITICAL_FACTOR:
        level = LEVEL_CRITICAL
    elif headroom < reserve * WARNING_FACTOR:
        level = LEVEL_WARNING
    else:
        level = LEVEL_OK
    return RemovalSafety(
        level=level,
        headroom=headroom,
        reserve=reserve,
        metadata_free=metadata_free,
        unallocated=unallocated,
    )


def _format_bytes(n: int) -> str:
    """Human-readable *n* bytes; a negative headroom prints as zero."""
    # Imported lazily: health imports nothing from here, but keeping the
    # dependency one-way at import time avoids a cycle if that changes.
    from manaradix.core.health import format_bytes

    return format_bytes(max(n, 0))


def removal_summary(safety: RemovalSafety, mount: str) -> str:
    """One-line translated headline for *safety* (empty when safe)."""
    if safety.level == LEVEL_CRITICAL:
        return _("Snapshot removal may fail on %s") % mount
    if safety.level == LEVEL_WARNING:
        return _("Space for snapshot removal is running out on %s") % mount
    return ""


def removal_details(safety: RemovalSafety) -> str:
    """Translated explanation with the estimate's figures (empty when safe)."""
    if safety.is_safe:
        return ""
    return _(
        "Removing a snapshot needs free metadata space to merge it back "
        "into the filesystem: about %(headroom)s left "
        "(%(metadata_free)s free metadata, %(unallocated)s unallocated)."
    ) % {
        "headroom": _format_bytes(safety.headroom),
        "metadata_free": _format_bytes(safety.metadata_free),
        "unallocated": _format_bytes(safety.unallocated),
    }


def removal_advice(safety: RemovalSafety) -> str:
    """Translated suggested action (empty when safe)."""
    if safety.level == LEVEL_CRITICAL:
        return _(
            "Free space first: delete large files that no snapshot "
            "references, or run a filtered balance (btrfs balance start "
            "-dusage=5) to reclaim unallocated space."
        )
    if safety.level == LEVEL_WARNING:
        return _(
            "Remove old snapshots now, while it is still possible."
        )
    return ""


def removal_message(safety: RemovalSafety, mount: str) -> str:
    """Headline + details + advice as one translated paragraph.

    Returns:
        The full warning text, or ``""`` when *safety* is ok/unknown.
    """
    if safety.is_safe:
        return ""
    return " ".join(
        part for part in (
            removal_summary(safety, mount) + ".",
            removal_details(safety),
            removal_advice(safety),
        ) if part
    )


def removal_findings(assessments: dict) -> list:
    """Turn per-mount assessments into tray health findings.

    Args:
        assessments: ``{mount: RemovalSafety}``.

    Returns:
        One :class:`~manaradix.core.health.HealthFinding` (check
        ``"space"``, id ``"removal:<mount>"``) per mount whose level is
        ``warning`` or ``critical``.
    """
    from manaradix.core.health import HealthFinding

    findings = []
    for mount, safety in assessments.items():
        if safety.is_safe:
            continue
        findings.append(
            HealthFinding(
                check="space",
                finding_id=f"removal:{mount}",
                severity=safety.level,
                summary=removal_summary(safety, mount),
                details=removal_details(safety),
                action=removal_advice(safety),
            )
        )
    return findings
