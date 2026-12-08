"""Configuration for inventory refresh operations."""

import json
import os
import typing
from dataclasses import dataclass
from pathlib import Path


def _load_dotenv(dotenv_path: Path = Path(".env")) -> dict[str, str]:
    """Read simple KEY=VALUE pairs from a local .env file without mutating os.environ."""
    values: dict[str, str] = {}
    if not dotenv_path.exists():
        return values

    for line in dotenv_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue

        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")

        if key:
            values[key] = value
    return values


def _load_settings_json(settings_path: Path = Path("inventory.settings.json")) -> dict[str, str]:
    """Read JSON settings without mutating os.environ."""
    if not settings_path.exists():
        return {}

    raw = json.loads(settings_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        return {}
    return {str(key): str(value) for key, value in raw.items() if value is not None}


@dataclass
class InventoryConfig:
    """Configuration for Power BI and Jira inventory refresh."""

    key_vault_url: str
    pbi_tenant_id: str
    pbi_client_id: str
    pbi_secret_name: str
    jira_base_url: str
    jira_user: str
    jira_secret_name: str
    jira_project_key: str = ""
    jira_page_size: int = 100
    jira_fields: str = "summary,status,created,updated,assignee,reporter,labels,components,issuetype"
    jira_expand: str = "renderedFields"
    freshness_threshold_hours: int = 24
    cache_root: Path = Path("cache")
    log_level: str = "INFO"

    @classmethod
    def from_env(cls: typing.Any) -> typing.Any:
        """Create config from settings file, .env, and environment variables (env wins)."""
        merged: dict[str, str] = {}
        merged.update(_load_dotenv())
        merged.update(_load_settings_json())
        merged.update(os.environ)
        return cls(
            key_vault_url=merged["KEY_VAULT_URL"],
            pbi_tenant_id=merged["PBI_TENANT_ID"],
            pbi_client_id=merged["PBI_CLIENT_ID"],
            pbi_secret_name=merged["PBI_SECRET_NAME"],
            jira_base_url=merged["JIRA_BASE_URL"],
            jira_user=merged["JIRA_USER"],
            jira_secret_name=merged["JIRA_SECRET_NAME"],
            jira_project_key=merged.get("JIRA_PROJECT_KEY", ""),
            jira_page_size=int(merged.get("JIRA_PAGE_SIZE", "100")),
            jira_fields=merged.get(
                "JIRA_FIELDS", "summary,status,created,updated,assignee,reporter,labels,components,issuetype"
            ),
            jira_expand=merged.get("JIRA_EXPAND", "renderedFields"),
            freshness_threshold_hours=int(merged.get("FRESHNESS_THRESHOLD_HOURS", "24")),
            cache_root=Path(merged.get("CACHE_ROOT", "cache")),
            log_level=merged.get("LOG_LEVEL", "INFO"),
        )
