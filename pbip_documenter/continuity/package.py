"""Self-contained continuity metadata stored as a registered Word custom XML part.

The part holds hashes, identifiers and generation facts only: never business text,
credentials or connection strings.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import uuid
import zipfile
from pathlib import Path
from typing import Any

from lxml import etree

NS = "urn:pbip-documenter:continuity:1"
SCHEMA = 1
_CT_PROPS = "application/vnd.openxmlformats-officedocument.customXmlProperties+xml"
_REL_CUSTOM = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/customXml"
_REL_PROPS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/customXmlProps"
_PKG_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
_CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
_MAX_PART = 2_000_000
_MAX_DOCUMENT = 64 * 1024 * 1024  # an uncompressed word/document.xml larger than this is not a real document
_MAX_TOTAL = 512 * 1024 * 1024
_HEX64 = re.compile(r"[0-9a-f]{64}")


class PackageError(Exception):
    """The Word package cannot be read safely."""


class UnsupportedMetadata(PackageError):
    """Metadata written by a newer, incompatible generator."""


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    return sha256_bytes(text.encode("utf-8"))


def _parser() -> Any:
    return etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, huge_tree=False)


def stamp(path: Path, meta: dict[str, Any]) -> bool:
    """Embed ``meta`` in the saved DOCX. Returns False when the file is not a usable Word package."""
    try:
        with zipfile.ZipFile(path) as package:
            if sum(info.file_size for info in package.infolist()) > _MAX_TOTAL:
                return False  # not a Word document we are willing to unpack in memory
            entries = [(info, package.read(info)) for info in package.infolist()]
    except (zipfile.BadZipFile, OSError):
        return False
    files = {info.filename: data for info, data in entries}
    required = ("word/document.xml", "[Content_Types].xml", "word/_rels/document.xml.rels")
    if any(name not in files for name in required):
        return False
    n = 1
    while any(name in files for name in
              (f"customXml/item{n}.xml", f"customXml/itemProps{n}.xml", f"customXml/_rels/item{n}.xml.rels")):
        n += 1
    payload = dict(meta, document_xml_sha256=sha256_bytes(files["word/document.xml"]))
    root = etree.Element(f"{{{NS}}}pbipd")
    root.text = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    item = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)
    props = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<ds:datastoreItem xmlns:ds="http://schemas.openxmlformats.org/officeDocument/2006/customXml" '
        f'ds:itemID="{{{str(uuid.uuid4()).upper()}}}"><ds:schemaRefs><ds:schemaRef ds:uri="{NS}"/>'
        "</ds:schemaRefs></ds:datastoreItem>"
    ).encode()
    item_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<Relationships xmlns="{_PKG_REL}"><Relationship Id="rId1" Type="{_REL_PROPS}" '
        f'Target="itemProps{n}.xml"/></Relationships>'
    ).encode()

    types = etree.fromstring(files["[Content_Types].xml"], _parser())
    etree.SubElement(types, f"{{{_CT_NS}}}Override", PartName=f"/customXml/itemProps{n}.xml", ContentType=_CT_PROPS)
    if not any(e.get("Extension") == "xml" for e in types.iter(f"{{{_CT_NS}}}Default")):
        types.insert(0, etree.Element(f"{{{_CT_NS}}}Default", Extension="xml", ContentType="application/xml"))
    rels = etree.fromstring(files["word/_rels/document.xml.rels"], _parser())
    etree.SubElement(rels, f"{{{_PKG_REL}}}Relationship", Id=f"rIdPbipd{n}", Type=_REL_CUSTOM,
                     Target=f"../customXml/item{n}.xml")
    replaced = {
        "[Content_Types].xml": etree.tostring(types, xml_declaration=True, encoding="UTF-8", standalone=True),
        "word/_rels/document.xml.rels": etree.tostring(rels, xml_declaration=True, encoding="UTF-8",
                                                       standalone=True),
    }
    handle, raw = tempfile.mkstemp(prefix=".pbipd-stamp-", suffix=".tmp", dir=str(path.parent))
    os.close(handle)
    temporary = Path(raw)
    try:
        with zipfile.ZipFile(temporary, "w", zipfile.ZIP_DEFLATED) as out:
            for info, data in entries:
                if info.filename in replaced:
                    # A rewritten part keeps the name and date only: its old sizes and flags no longer describe it.
                    fresh = zipfile.ZipInfo(info.filename, date_time=info.date_time)
                    fresh.compress_type = zipfile.ZIP_DEFLATED
                    fresh.external_attr = info.external_attr
                    out.writestr(fresh, replaced[info.filename])
                    continue
                out.writestr(info, data)
            out.writestr(f"customXml/item{n}.xml", item)
            out.writestr(f"customXml/itemProps{n}.xml", props)
            out.writestr(f"customXml/_rels/item{n}.xml.rels", item_rels)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
    return True


def _schema_of(meta: Any) -> int | None:
    """The declared schema number; ``True`` is not 1, however willing Python is to treat it as one."""
    if not isinstance(meta, dict):
        return None
    schema = meta.get("schema")
    return schema if type(schema) is int else None


def _valid(meta: Any) -> bool:
    if _schema_of(meta) != SCHEMA:
        return False
    texts = ("identity", "document_version", "lineage_id", "generation_id")
    hashes = ("source_sha256", "config_sha256", "document_xml_sha256")
    return (all(isinstance(meta.get(k), str) for k in texts)
            and all(isinstance(meta.get(k), str) and _HEX64.fullmatch(meta[k]) for k in hashes)
            and isinstance(meta.get("fields", {}), dict) and isinstance(meta.get("groups", {}), dict)
            and isinstance(meta.get("sections", {}), dict))


def read_meta(path: Path) -> tuple[dict[str, Any] | None, str]:
    """Return (validated metadata or None, SHA-256 of the file's current word/document.xml)."""
    try:
        with zipfile.ZipFile(path) as package:
            body = package.getinfo("word/document.xml")
            if body.file_size > _MAX_DOCUMENT:
                raise PackageError(str(path.name))
            document = sha256_bytes(package.read(body))
            for info in package.infolist():
                if not re.fullmatch(r"customXml/item\d+\.xml", info.filename) or info.file_size > _MAX_PART:
                    continue
                try:
                    root = etree.fromstring(package.read(info), _parser())
                except etree.XMLSyntaxError:
                    continue  # somebody else's damaged part, not ours
                if root.tag != f"{{{NS}}}pbipd":
                    continue
                try:
                    meta = json.loads(root.text or "")
                except ValueError:
                    return None, document  # our own part is damaged: continue as for a document without metadata
                if (_schema_of(meta) or 0) > SCHEMA:
                    raise UnsupportedMetadata(str(path.name))
                return (meta if _valid(meta) else None), document
    except (UnsupportedMetadata, PackageError):
        raise
    except (zipfile.BadZipFile, KeyError, OSError, ValueError) as error:
        raise PackageError(str(path.name)) from error
    return None, document


def is_unedited(path: Path) -> bool:
    """True only for a generated document whose body still matches its generation-time hash."""
    try:
        meta, actual = read_meta(path)
    except PackageError:
        return False
    return meta is not None and meta["document_xml_sha256"] == actual
