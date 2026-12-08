"""Refresh policy for inventory cache."""

import typing
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import Enum
from pathlib import Path

from pbip_documenter.cache.manifest import ManifestEntry, ManifestStatus


class RefreshDecision(Enum):
    """Decision for cache refresh."""

    USE_CACHE = "use_cache"
    REFRESH = "refresh"
    FORCE_REFRESH = "force_refresh"


@dataclass
class RefreshPolicy:
    """Policy for determining when to refresh cached data."""

    max_age_hours: int = 24
    force_refresh: bool = False
    prefer_cache: bool = False

    def decide(
        self: typing.Any,
        entry: ManifestEntry | None,
        cache_file: Path | None = None,
    ) -> typing.Any:
        """Decide whether to use cache or refresh.

        Args:
            entry: Manifest entry for the cached data
            cache_file: Path to the cached file

        Returns:
            RefreshDecision indicating what action to take
        """
        if self.force_refresh:
            return RefreshDecision.FORCE_REFRESH

        if not entry or entry.status != ManifestStatus.COMPLETED:
            return RefreshDecision.REFRESH

        # Check if cache file exists
        if cache_file and not cache_file.exists():
            return RefreshDecision.REFRESH

        # Check age using timezone-aware UTC timestamps
        updated = (
            entry.updated_at.replace(tzinfo=timezone.utc)
            if entry.updated_at.tzinfo is None
            else entry.updated_at.astimezone(timezone.utc)
        )
        age = datetime.now(timezone.utc) - updated
        if age > timedelta(hours=self.max_age_hours):
            return RefreshDecision.REFRESH

        if self.prefer_cache:
            return RefreshDecision.USE_CACHE

        # Default: use cache if fresh
        return RefreshDecision.USE_CACHE

    def should_refresh(
        self: typing.Any,
        entry: ManifestEntry | None,
        cache_file: Path | None = None,
    ) -> typing.Any:
        """Check if refresh is needed.

        Args:
            entry: Manifest entry for the cached data
            cache_file: Path to the cached file

        Returns:
            True if refresh is needed
        """
        return self.decide(entry, cache_file) != RefreshDecision.USE_CACHE
