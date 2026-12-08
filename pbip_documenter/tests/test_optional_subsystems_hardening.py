"""Regression tests for Batch 4 hardening across optional subsystems."""

from __future__ import annotations

import json
import os
import sys
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Literal
from unittest.mock import Mock, patch

import pytest

from pbip_documenter.augmentation.config import AugmentationSettings
from pbip_documenter.augmentation.service import _build_warning
from pbip_documenter.cache.manifest import Manifest, ManifestEntry, ManifestStatus
from pbip_documenter.cache.paths import CachePaths
from pbip_documenter.cache.refresh_policy import RefreshDecision, RefreshPolicy
from pbip_documenter.dependencies import DEPENDENCY_PROFILES
from pbip_documenter.docx_render.msip import inject_msip_label
from pbip_documenter.downloads.config import DownloadConfig, DownloadConfigError
from pbip_documenter.downloads.service import DownloadService
from pbip_documenter.inventory.config import InventoryConfig
from pbip_documenter.inventory.jira.auth import JiraAuth
from pbip_documenter.inventory.jira.client import JiraClient, _retry_delay
from pbip_documenter.inventory.jira.normalize import JiraNormalizer
from pbip_documenter.inventory.jira.service import JiraService
from pbip_documenter.inventory.matching.service import MatchResult, _safe_get
from pbip_documenter.inventory.matching.text import (
    _generate_variants,
    calculate_name_similarity,
    sanitize_for_display,
)
from pbip_documenter.inventory.powerbi.auth import PowerBIAuth
from pbip_documenter.inventory.powerbi.client import PowerBIClient
from pbip_documenter.inventory.powerbi.normalize import PowerBINormalizer
from pbip_documenter.inventory.powerbi.service import PowerBIService
from pbip_documenter.prepare import prepare_downloads
from pbip_documenter.quality import quality


def _make_download_config(cache_root: Path, site_url: str = "https://contoso.sharepoint.com/sites/bi") -> DownloadConfig:
    return DownloadConfig(
        sharepoint_site_url=site_url,
        report_inventory_file_id="rep-id",
        report_inventory_prefix="Report Inventory",
        report_inventory_suffix=".json",
        report_inventory_cache_name="report_inventory.json",
        jira_details_file_id="jira-id",
        jira_details_prefix="Jira Details",
        jira_details_suffix=".xlsx",
        jira_details_cache_name="jira_details.xlsx",
        cache_root=cache_root,
    )


# ---------------------------------------------------------------------------
# Downloads & Cache
# ---------------------------------------------------------------------------


def test_download_url_requires_https_and_encodes_file_id(tmp_path: Path) -> None:
    cfg = _make_download_config(tmp_path)
    url = cfg.build_download_url("id/with spaces&q=1")
    assert url.startswith("https://contoso.sharepoint.com/sites/bi/_layouts/15/download.aspx?UniqueId=")
    assert "id%2Fwith%20spaces%26q%3D1" in url

    bad_cfg = _make_download_config(tmp_path, site_url="http://contoso.sharepoint.com/sites/bi")
    with pytest.raises(DownloadConfigError):
        bad_cfg.build_download_url("abc")


def test_download_service_rejects_non_https_and_cache_traversal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = _make_download_config(tmp_path)
    monkeypatch.setattr(DownloadService, "_get_windows_downloads_dir", staticmethod(lambda: tmp_path / "dl"))
    svc = DownloadService(cfg)

    with pytest.raises(ValueError, match="HTTPS"):
        svc._open_download_in_browser("file:///C:/Windows/calc.exe")

    with pytest.raises(ValueError, match="configured cache directory"):
        svc._resolve_cache_path("../escape.json")

    src = tmp_path / "src.json"
    src.write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="configured cache directory"):
        svc._cache_file(src, "../escape.json")


def test_windows_downloads_dir_falls_back_on_missing_registry_value(monkeypatch: pytest.MonkeyPatch) -> None:
    class _KeyCtx:
        def __enter__(self) -> object:
            return object()

        def __exit__(self, *args: Any) -> Literal[False]:
            return False

    fake_winreg = SimpleNamespace(
        HKEY_CURRENT_USER=object(),
        OpenKey=Mock(return_value=_KeyCtx()),
        QueryValueEx=Mock(side_effect=FileNotFoundError("missing")),
        ExpandEnvironmentStrings=Mock(),
    )
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setitem(sys.modules, "winreg", fake_winreg)

    assert DownloadService._get_windows_downloads_dir() == Path.home() / "Downloads"


def test_cache_paths_reject_traversal(tmp_path: Path) -> None:
    paths = CachePaths(tmp_path)
    with pytest.raises(ValueError):
        paths.get_source_dir("../outside")
    with pytest.raises(ValueError):
        paths.get_curated_path("jira", "../../evil.parquet")


def test_cache_manifest_explicit_kwargs_and_utc_freshness(tmp_path: Path) -> None:
    manifest_path = tmp_path / "manifest.json"
    old_ts = (datetime.now(timezone.utc) - timedelta(days=5)).isoformat()
    manifest_path.write_text(
        json.dumps({"source": "jira", "last_success_at": old_ts, "record_count": 1}),
        encoding="utf-8",
    )
    now_offset = datetime.now(timezone(timedelta(hours=2)))
    fresh = Manifest(
        manifest_path,
        source="jira",
        status=ManifestStatus.SUCCESS,
        last_success_at=now_offset,
        record_count=42,
    )
    assert fresh.record_count == 42
    assert fresh.is_fresh(max_age_hours=1) is True

    # Non-dict manifest on disk must not crash load.
    manifest_path.write_text("[1, 2, 3]", encoding="utf-8")
    loaded = Manifest(manifest_path)
    assert loaded.source is None


def test_refresh_policy_handles_aware_and_naive_utc() -> None:
    policy = RefreshPolicy(max_age_hours=2)
    recent_entry = ManifestEntry(
        key="jira",
        status=ManifestStatus.COMPLETED,
        updated_at=datetime.now(timezone.utc) - timedelta(minutes=30),
    )
    stale_naive_entry = ManifestEntry(
        key="jira",
        status=ManifestStatus.COMPLETED,
        updated_at=(datetime.now(timezone.utc) - timedelta(hours=5)).replace(tzinfo=None),
    )
    assert policy.decide(recent_entry) == RefreshDecision.USE_CACHE
    assert policy.decide(stale_naive_entry) == RefreshDecision.REFRESH


def test_inventory_dependency_profile_includes_pandas_and_pyarrow() -> None:
    names = {dep.import_name for dep in DEPENDENCY_PROFILES["inventory"]}
    assert {"pandas", "pyarrow"} <= names


# ---------------------------------------------------------------------------
# Inventory Config, Jira, Power BI, Matching
# ---------------------------------------------------------------------------


def test_inventory_config_does_not_mutate_os_environ(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("JIRA_PROJECT_KEY", raising=False)
    (tmp_path / ".env").write_text("JIRA_PROJECT_KEY=ENVPROJ\n", encoding="utf-8")
    (tmp_path / "inventory.settings.json").write_text(
        json.dumps(
            {
                "KEY_VAULT_URL": "https://vault.example.com",
                "PBI_TENANT_ID": "t1",
                "PBI_CLIENT_ID": "c1",
                "PBI_SECRET_NAME": "s1",
                "JIRA_BASE_URL": "https://jira.example.com",
                "JIRA_USER": "user@example.com",
                "JIRA_SECRET_NAME": "s2",
            }
        ),
        encoding="utf-8",
    )
    cfg = InventoryConfig.from_env()
    assert cfg.jira_project_key == "ENVPROJ"
    assert "JIRA_PROJECT_KEY" not in os.environ


def test_jira_auth_and_client_security_and_retry() -> None:
    with pytest.raises(ValueError, match="https://"):
        JiraAuth("https://vault.example.com", "secret", "user@example.com", "http://jira.example.com")

    auth = JiraAuth("https://vault.example.com", "secret", "user@example.com", "https://jira.example.com")
    client = JiraClient(auth)

    with pytest.raises(ValueError, match="Invalid Jira issue key"):
        client.get_issue("../admin/config")

    assert _retry_delay("not-a-number", 2.0) == 2.0
    assert _retry_delay("99999", 2.0) == 300.0


def test_jira_normalizer_nulls_dates_and_deep_adf() -> None:
    norm = JiraNormalizer()
    deep_adf: dict[str, Any] = {"type": "text", "text": "leaf"}
    for _ in range(100):
        deep_adf = {"type": "paragraph", "content": [deep_adf]}

    issue = {
        "id": "1001",
        "key": "BI-1",
        "fields": {
            "summary": None,
            "description": deep_adf,
            "issuetype": None,
            "status": None,
            "priority": None,
            "assignee": None,
            "reporter": None,
            "project": None,
            "created": "2024-03-01T10:15:30.1234567-0500",
            "updated": "2024-03-01T12:00:00.000+0200",
            "labels": None,
            "components": None,
        },
    }
    df = norm.normalize_issues([issue])
    assert len(df) == 1
    assert df.iloc[0]["issue_key"] == "BI-1"
    assert isinstance(df.iloc[0]["created_at"], datetime)
    assert isinstance(df.iloc[0]["updated_at"], datetime)


def test_jira_and_powerbi_services_respect_force_false(tmp_path: Path) -> None:
    cache_paths = CachePaths(tmp_path)

    jira_manifest = Manifest(
        cache_paths.get_manifest_path("jira"),
        source="jira",
        status=ManifestStatus.SUCCESS,
        last_success_at=datetime.now(timezone.utc),
        record_count=5,
    )
    jira_manifest.save()

    jira_auth = JiraAuth("https://vault.example.com", "secret", "user@example.com", "https://jira.example.com")
    jira_service = JiraService(jira_auth, cache_paths=cache_paths)
    with patch.object(jira_service.client, "search_issues") as search_mock:
        res = jira_service.refresh(force=False)
        assert res["skipped"] is True
        search_mock.assert_not_called()

    pbi_manifest = Manifest(
        cache_paths.get_manifest_path("powerbi"),
        source="powerbi",
        status=ManifestStatus.SUCCESS,
        last_success_at=datetime.now(timezone.utc),
        record_count=3,
    )
    pbi_manifest.save()

    pbi_auth = PowerBIAuth("https://vault.example.com", "tenant", "client", "secret")
    pbi_service = PowerBIService(pbi_auth, cache_paths=cache_paths)
    with patch.object(pbi_service.client, "get_groups") as groups_mock:
        pbi_res = pbi_service.refresh(force=False)
        assert pbi_res["skipped"] is True
        groups_mock.assert_not_called()


def test_powerbi_auth_and_client_hardening() -> None:
    auth = PowerBIAuth("https://vault.example.com", "tenant", "client", "secret")
    with patch.object(auth, "acquire_token", side_effect=["tok-1", "tok-2"]) as acq:
        assert auth.get_token() == "tok-1"
        assert auth.get_token() == "tok-2"
        assert acq.call_count == 2

    client = PowerBIClient(auth)
    with pytest.raises(ValueError, match="Invalid Power BI group_id"):
        client.get_reports_in_group("../other")

    empty_resp = SimpleNamespace(json=lambda: {})
    with patch.object(client, "_make_request", return_value=empty_resp):
        assert client._paginate("groups") == []

    evil_resp = SimpleNamespace(
        json=lambda: {
            "value": [{"id": "1"}],
            "@odata.nextLink": "https://api.powerbi.com/v1.0/myorg/../../admin/secret",
        }
    )
    with (
        patch.object(client, "_make_request", return_value=evil_resp),
        pytest.raises(ValueError, match="Untrusted Power BI continuation URL"),
    ):
        client._paginate("groups")


def test_powerbi_normalizer_null_fields_and_dotnet_dates() -> None:
    norm = PowerBINormalizer()
    df = norm.normalize_reports(
        reports=[
            {
                "id": "r1",
                "name": None,
                "workspaceId": "ws1",
                "createdDateTime": "2024-06-01T10:20:30.1234567Z",
                "originalReportId": "r0",
            }
        ],
        groups=[{"name": "Missing Id"}, {"id": "ws1", "name": "Finance"}],
        apps=[{"name": "Missing Id"}],
    )
    assert len(df) == 1
    assert df.iloc[0]["workspace_name"] == "Finance"
    assert not df.iloc[0]["is_original_report"]
    assert df.iloc[0]["original_report_id"] == "r0"
    assert isinstance(df.iloc[0]["created_at"], datetime)


def test_matching_nan_and_text_helpers() -> None:
    assert _safe_get({"a": float("nan")}, "a", default=None) is None
    assert calculate_name_similarity("Report", "Dashboard") == 0.0
    assert "box" in _generate_variants("boxes")
    assert sanitize_for_display("abcdef", max_length=2) == "ab"


# ---------------------------------------------------------------------------
# Quality, Prepare, Augmentation, MSIP
# ---------------------------------------------------------------------------


def test_quality_rejects_reserved_run_id_and_bad_timeout_or_pid(tmp_path: Path) -> None:
    res = quality(tmp_path, tmp_path / "priv", run_id="candidates")
    assert res["verdict"] == "blocked"
    assert "invalid run ID" in res["reason"]

    res_dot = quality(tmp_path, tmp_path / "priv", run_id="run1.")
    assert res_dot["verdict"] == "blocked"

    res_timeout = quality(tmp_path, tmp_path / "priv", timeout=0)
    assert res_timeout["verdict"] == "blocked"
    assert "timeout" in res_timeout["reason"]

    res_bool_pid = quality(tmp_path, tmp_path / "priv", scope="desktop", pid=True)
    assert res_bool_pid["verdict"] == "blocked"


def test_prepare_downloads_catches_value_error() -> None:
    with patch("pbip_documenter.prepare.DownloadConfig.from_env", side_effect=ValueError("bad json")):
        assert prepare_downloads() == {}


def test_augmentation_warning_honors_threshold() -> None:
    match = MatchResult(
        report_name="Sales",
        normalized_query="sales",
        score=0.72,
        confidence="medium",
        jira_issue_key="BI-42",
        jira_summary="Sales",
        jira_url=None,
        workspace_name=None,
        workspace_id=None,
        workspace_url=None,
        app_name=None,
        app_id=None,
        app_url=None,
        report_id="r1",
        web_url=None,
        embed_url=None,
        evidence=["name match"],
    )
    assert _build_warning([match], AugmentationSettings(confidence_threshold_warn="medium")) is None
    warn = _build_warning([match], AugmentationSettings(confidence_threshold_warn="high"))
    assert warn is not None
    assert "BI-42" in warn


def test_msip_label_requires_valid_uuids_and_writes_valid_xml(tmp_path: Path) -> None:
    docx_path = tmp_path / "sample.docx"
    ct_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="xml" ContentType="application/xml"/>'
        "</Types>"
    )
    rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rIdCustom" Type="http://example.com/other" Target="other.xml"/>'
        "</Relationships>"
    )
    with zipfile.ZipFile(docx_path, "w") as zf:
        zf.writestr("[Content_Types].xml", ct_xml)
        zf.writestr("_rels/.rels", rels_xml)
        zf.writestr("word/document.xml", "<document/>")

    original_bytes = docx_path.read_bytes()

    # Missing UUIDs must fail cleanly without modifying the DOCX.
    assert inject_msip_label(docx_path) is False
    assert docx_path.read_bytes() == original_bytes

    ok = inject_msip_label(
        docx_path,
        label_guid="11111111-2222-3333-4444-555555555555",
        site_id="aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
        label_name="Internal & Confidential",
        header_text="Org <Restricted>",
    )
    assert ok is True

    with zipfile.ZipFile(docx_path, "r") as zf:
        custom_root = ET.fromstring(zf.read("docProps/custom.xml"))
        assert custom_root.tag.endswith("Properties")
        rels_root = ET.fromstring(zf.read("_rels/.rels"))
        ids = [el.get("Id") for el in rels_root]
        assert len(ids) == len(set(ids))  # no duplicate rIdCustom
        assert "rIdCustom1" in ids
        ct_root = ET.fromstring(zf.read("[Content_Types].xml"))
        assert any(el.get("PartName") == "/docProps/custom.xml" for el in ct_root)
