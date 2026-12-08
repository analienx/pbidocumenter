"""Normalization and deduplication for Power BI data."""

import logging
import re
import typing
from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Any

import pandas as pd

logger = logging.getLogger(__name__)


@dataclass
class NormalizedReport:
    """Normalized Power BI report record."""

    report_id: str
    name: str
    web_url: str | None
    embed_url: str | None
    dataset_id: str | None
    workspace_id: str
    workspace_name: str
    app_id: str | None
    app_name: str | None
    report_type: str | None
    created_at: datetime | None
    modified_at: datetime | None
    is_original_report: bool
    original_report_id: str | None
    static_source: bool


class PowerBINormalizer:
    """Normalizes and deduplicates Power BI admin API responses."""

    REPORT_TYPE_MAPPINGS: dict[typing.Any, typing.Any] = {
        "PaginatedReport": "paginated",
        "PowerBIReport": "powerbi",
        "": None,
    }

    def normalize_reports(
        self: typing.Any,
        reports: list[dict[str, Any]],
        groups: list[dict[str, Any]],
        apps: list[dict[str, Any]],
    ) -> typing.Any:
        """
        Normalize reports and join with workspace/app context.

        Handles:
        - Deduplication (report copies in multiple workspaces)
        - Workspace/app attribution
        - Field normalization
        - Type mapping
        """
        logger.info(f"Normalizing {len(reports)} reports from {len(groups)} workspaces")

        # Build lookup maps (skip items without valid IDs)
        group_map = {str(g["id"]): str(g.get("name") or "Unknown") for g in groups if g.get("id")}
        app_map = {str(a["id"]): str(a.get("name") or "Unknown") for a in apps if a.get("id")}

        # Track seen reports for deduplication
        seen_ids: set[str] = set()
        normalized: list[NormalizedReport] = []

        for report in reports:
            record = self._normalize_single_report(report, group_map, app_map, seen_ids)
            if record:
                normalized.append(record)

        logger.info(f"Normalized {len(normalized)} unique reports")
        return self._to_dataframe(normalized)

    def _normalize_single_report(
        self: typing.Any,
        report: dict[str, Any],
        group_map: dict[str, str],
        app_map: dict[str, str],
        seen_ids: set[str],
    ) -> typing.Any:
        """Normalize a single report record."""
        report_id = report.get("id")
        if not report_id:
            return None

        # Determine workspace
        workspace_id = str(report.get("groupId") or report.get("workspaceId") or "")
        workspace_name = group_map.get(workspace_id, "Unknown")

        # Track seen report IDs and preserve originalReportId when present (e.g., app report copies)
        original_report_id = report.get("originalReportId") or None
        is_original = report_id not in seen_ids and original_report_id is None
        seen_ids.add(report_id)

        # Extract report type
        raw_type = report.get("reportType") or ""
        report_type = self.REPORT_TYPE_MAPPINGS.get(raw_type, str(raw_type).lower() if raw_type else None)

        # Parse timestamps
        created_at = self._parse_datetime(report.get("createdDateTime"))
        modified_at = self._parse_datetime(report.get("modifiedDateTime"))

        # Synthetic app attribution (reports don't have appId directly; apps reference reports)
        app_id = report.get("appId")
        app_name = app_map.get(app_id) if app_id else None

        return NormalizedReport(
            report_id=report_id,
            name=str(report.get("name") or "").strip(),
            web_url=report.get("webUrl"),
            embed_url=report.get("embedUrl"),
            dataset_id=report.get("datasetId"),
            workspace_id=workspace_id,
            workspace_name=workspace_name,
            app_id=app_id,
            app_name=app_name,
            report_type=report_type,
            created_at=created_at,
            modified_at=modified_at,
            is_original_report=is_original,
            original_report_id=original_report_id,
            static_source=self._is_static_report(report),
        )

    def _parse_datetime(self: typing.Any, value: str | None) -> typing.Any:
        """Parse ISO datetime string (including 7-digit .NET fractional seconds on Python 3.10+)."""
        if not value:
            return None
        try:
            text = str(value).strip()
            if text.endswith("Z"):
                text = text[:-1] + "+00:00"
            text = re.sub(r"([+-]\d{2})(\d{2})$", r"\1:\2", text)
            text = re.sub(r"\.(\d{6})\d+", r".\1", text)
            return datetime.fromisoformat(text)
        except (ValueError, TypeError) as e:
            logger.warning(f"Failed to parse datetime: {value}, error: {e}")
            return None

    def _is_static_report(self: typing.Any, report: dict[str, Any]) -> typing.Any:
        """Determine if this is a static/Paginated report."""
        report_type = report.get("reportType", "")
        return report_type == "PaginatedReport"

    def _to_dataframe(self: typing.Any, records: list[NormalizedReport]) -> typing.Any:
        """Convert normalized records to DataFrame."""
        if not records:
            return pd.DataFrame(
                columns=[
                    "report_id",
                    "name",
                    "web_url",
                    "embed_url",
                    "dataset_id",
                    "workspace_id",
                    "workspace_name",
                    "app_id",
                    "app_name",
                    "report_type",
                    "created_at",
                    "modified_at",
                    "is_original_report",
                    "original_report_id",
                    "static_source",
                ]
            )

        data = [asdict(r) for r in records]
        df = pd.DataFrame(data)

        # Optimize types
        for col in [
            "name",
            "web_url",
            "embed_url",
            "dataset_id",
            "workspace_id",
            "workspace_name",
            "app_id",
            "app_name",
        ]:
            if col in df.columns:
                df[col] = df[col].astype("string")

        # Reorder columns for readability
        column_order: list[typing.Any] = [
            "report_id",
            "name",
            "workspace_name",
            "app_name",
            "report_type",
            "static_source",
            "dataset_id",
            "workspace_id",
            "app_id",
            "web_url",
            "embed_url",
            "created_at",
            "modified_at",
            "is_original_report",
            "original_report_id",
        ]
        available_cols = [c for c in column_order if c in df.columns]
        remaining_cols = [c for c in df.columns if c not in available_cols]
        df = df[available_cols + remaining_cols]

        return df
