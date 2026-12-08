"""MSIP (Microsoft Information Protection) label injection."""

from __future__ import annotations

import contextlib
import logging
import os
import tempfile
import typing
import uuid
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from xml.sax.saxutils import escape

logger = logging.getLogger(__name__)

# Standard Microsoft Office FMTID_UserDefinedProperties GUID.
OFFICE_CUSTOM_PROPS_FMTID = "{D5CDD505-2E9C-101B-9397-08002B2CF9AE}"

MSIP_CUSTOM_XML = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/custom-properties"
  xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes">
  <property fmtid="{fmtid}" pid="2" name="MSIP_Label_{label_guid}_Enabled"><vt:lpwstr>true</vt:lpwstr></property>
  <property fmtid="{fmtid}" pid="3" name="MSIP_Label_{label_guid}_SetDate"><vt:lpwstr>{timestamp}</vt:lpwstr></property>
  <property fmtid="{fmtid}" pid="4" name="MSIP_Label_{label_guid}_Method"><vt:lpwstr>Privileged</vt:lpwstr></property>
  <property fmtid="{fmtid}" pid="5" name="MSIP_Label_{label_guid}_Name"><vt:lpwstr>{label_name}</vt:lpwstr></property>
  <property fmtid="{fmtid}" pid="6" name="MSIP_Label_{label_guid}_SiteId"><vt:lpwstr>{site_id}</vt:lpwstr></property>
  <property fmtid="{fmtid}" pid="7" name="MSIP_Label_{label_guid}_ContentBits"><vt:lpwstr>1</vt:lpwstr></property>
  <property fmtid="{fmtid}" pid="8" name="ClassificationContentMarkingHeaderText"><vt:lpwstr>{header_text}</vt:lpwstr></property>
  <property fmtid="{fmtid}" pid="9" name="ClassificationContentMarkingHeaderFontProps"><vt:lpwstr>{header_font_props}</vt:lpwstr></property>
</Properties>"""

_CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
_RELS_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
_CUSTOM_PROPS_CT = "application/vnd.openxmlformats-officedocument.custom-properties+xml"
_CUSTOM_PROPS_REL_TYPE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/custom-properties"


def _validate_uuid(value: str, field_name: str) -> str:
    cleaned = (value or "").strip().strip("{}")
    if not cleaned:
        raise ValueError(f"MSIP {field_name} is required (pass explicitly or set environment variable)")
    try:
        return str(uuid.UUID(cleaned))
    except ValueError as exc:
        raise ValueError(f"Invalid MSIP {field_name} UUID: {value!r}") from exc


def _xml_text(value: str) -> str:
    return escape(value, {'"': "&quot;", "'": "&apos;"})


def _ensure_content_type(raw_xml: bytes) -> bytes:
    ET.register_namespace("", _CT_NS)
    root = ET.fromstring(raw_xml)
    for elem in root.findall(f"{{{_CT_NS}}}Override"):
        if elem.get("PartName") == "/docProps/custom.xml":
            return raw_xml
    ET.SubElement(
        root,
        f"{{{_CT_NS}}}Override",
        {"PartName": "/docProps/custom.xml", "ContentType": _CUSTOM_PROPS_CT},
    )
    return bytes(ET.tostring(root, encoding="utf-8", xml_declaration=True))


def _ensure_relationship(raw_xml: bytes) -> bytes:
    ET.register_namespace("", _RELS_NS)
    root = ET.fromstring(raw_xml)
    existing_ids: set[str] = set()
    for elem in root.findall(f"{{{_RELS_NS}}}Relationship"):
        rid = elem.get("Id")
        if rid:
            existing_ids.add(rid)
        if elem.get("Target") == "docProps/custom.xml" or elem.get("Type") == _CUSTOM_PROPS_REL_TYPE:
            return raw_xml
    candidate = "rIdCustom"
    suffix = 1
    while candidate in existing_ids:
        candidate = f"rIdCustom{suffix}"
        suffix += 1
    ET.SubElement(
        root,
        f"{{{_RELS_NS}}}Relationship",
        {"Id": candidate, "Type": _CUSTOM_PROPS_REL_TYPE, "Target": "docProps/custom.xml"},
    )
    return bytes(ET.tostring(root, encoding="utf-8", xml_declaration=True))


def inject_msip_label(
    docx_path: typing.Any,
    *,
    label_guid: str | None = None,
    site_id: str | None = None,
    label_name: str = "Proprietary",
    header_text: str = "Proprietary",
    header_font_props: str = "#00b294,12,Calibri",
) -> bool:
    """Safely inject valid MSIP custom properties into a DOCX package.

    Requires valid UUIDs for both ``label_guid`` and ``site_id`` (either passed
    explicitly or supplied via ``PBIP_MSIP_LABEL_GUID`` and ``PBIP_MSIP_SITE_ID``).
    Never mutates ``docx_path`` in place until the new archive is completely written.
    """
    target_path = Path(docx_path)
    tmp_path: Path | None = None
    try:
        resolved_label_guid = _validate_uuid(
            label_guid if label_guid is not None else os.environ.get("PBIP_MSIP_LABEL_GUID", ""),
            "label_guid",
        )
        resolved_site_id = _validate_uuid(
            site_id if site_id is not None else os.environ.get("PBIP_MSIP_SITE_ID", ""),
            "site_id",
        )
        ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        custom_xml = MSIP_CUSTOM_XML.format(
            fmtid=_xml_text(OFFICE_CUSTOM_PROPS_FMTID),
            label_guid=_xml_text(resolved_label_guid),
            timestamp=_xml_text(ts),
            label_name=_xml_text(label_name),
            site_id=_xml_text(resolved_site_id),
            header_text=_xml_text(header_text),
            header_font_props=_xml_text(header_font_props),
        ).encode("utf-8")
        # Confirm generated XML is strictly well-formed before touching the archive.
        ET.fromstring(custom_xml)

        fd, tmp_name = tempfile.mkstemp(
            dir=str(target_path.parent),
            prefix=f".{target_path.name}.",
            suffix=".tmp",
        )
        os.close(fd)
        tmp_path = Path(tmp_name)

        with zipfile.ZipFile(target_path, "r") as zin, zipfile.ZipFile(
            tmp_path, "w", compression=zipfile.ZIP_DEFLATED
        ) as zout:
            for item in zin.infolist():
                if item.filename == "docProps/custom.xml":
                    continue
                data = zin.read(item.filename)
                if item.filename == "[Content_Types].xml":
                    data = _ensure_content_type(data)
                elif item.filename == "_rels/.rels":
                    data = _ensure_relationship(data)
                zout.writestr(item, data)
            zout.writestr("docProps/custom.xml", custom_xml)

        os.replace(tmp_path, target_path)
        tmp_path = None
        return True
    except Exception as exc:
        logger.warning("MSIP injection skipped/failed for %s: %s", target_path, exc)
        return False
    finally:
        if tmp_path is not None:
            with contextlib.suppress(OSError):
                tmp_path.unlink(missing_ok=True)
