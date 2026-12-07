"""Opt-in release check: owner content survives regeneration, driven through a real Microsoft Word.

Windows only, needs Word and PowerShell 7 (pwsh). Not part of CI (hosted runners have no Word); run it before a
release that touches continuity or the document layout:  python scripts/word_release_check/check.py

It fills every owner area in Word in several ways (plain, over the suggestion, two paragraphs, bullets, numbered
list, link, mixed formatting, table), regenerates across versions, retypes headings and labels, and compares what
arrives. Word runs as its OWN process on temporary copies; a Word you already have open is never touched, and the
helper scripts abort if they cannot get a separate process. Exit code 0 means every check passed.
"""
import json
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SCR = Path(__file__).resolve().parent  # the PowerShell helpers live beside this file
W = Path(tempfile.mkdtemp(prefix="pbip-word-check-"))
sys.path.insert(0, str(REPO))
from docx import Document  # noqa: E402
from docx.oxml.ns import qn  # noqa: E402

from pbip_documenter.continuity.fields import FIELDS, content_text, locate, regions, section_hashes  # noqa: E402

DOC, S41, S21, S22 = "Document control", "4.1 Support contacts", "2.1 Delivered artifacts", "2.2 Connectivity and refresh"
ROW = {  # key -> (scope, label, variant)
    "doc.owner": (DOC, "Document Owner", "plain"),
    "business_owner": (DOC, "Business Owner", "link"),
    "doc.classification": (DOC, "Classification / GxP", "keepfmt"),
    "doc.id": (DOC, "Document ID", "plain"),
    "doc.cmdb_id": (DOC, "CMDB ID", "plain"),
    "doc.release": (DOC, "Related Change / Release", "plain"),
    "ops.workspace": (S21, "Workspace(s)", "twopara"),
    "ops.deployment": (S21, "Deployment path", "bullets"),
    "ops.refresh": (S22, "Refresh schedule", "mixed"),
    "ops.refresh_owner": (S22, "Refresh owner / monitor", "link"),
    "ops.gateway": (S22, "Gateway / special connectivity", "numbered"),
    "support.technical_owner": (S41, "Technical Owner", "bullets"),
    "support.queue": (S41, "Support Queue", "plain"),
}
BLOCK = {
    "purpose": ("1.1 Purpose", "twopara"),
    "users": ("1.2 Users and usage", "bullets"),
    "scope": ("Business scope", "link"),
    "out_of_scope": ("1.4 Out of scope", "table"),
    "assumptions": ("1.5 Assumptions, dependencies and limitations", "mixed"),
    "access": ("2.3 Access and security summary", "numbered"),
    "references": ("2.4 References", "twopara"),
    "support.custom": ("Organisation-specific support scenarios", "plain"),
    "maintenance": ("4.3 Manual maintenance activities", "keepfmt"),
    "evidence": ("4.4 Related evidence and documents", "plain"),
}
RESET = {"doc.release", "evidence"}
FAILS: list[str] = []


def check(ok: bool, message: str) -> None:
    print(("  PASS " if ok else "  FAIL ") + message)
    if not ok:
        FAILS.append(message)


def gen(src: Path, out: Path, *extra: str) -> dict:
    cmd = [sys.executable, "-m", "pbip_documenter", "generate", str(src), "--mode", "full",
           "--output-dir", str(out), "--json", *extra]
    done = subprocess.run(cmd, cwd=REPO, capture_output=True, text=True, encoding="utf-8")
    try:
        return json.loads(done.stdout)
    except json.JSONDecodeError as error:
        raise SystemExit(f"generate failed ({done.returncode}):\n{done.stdout[-800:]}\n{done.stderr[-800:]}") from error


def signature(doc: Document, key: str, place_index: int = 0) -> dict:
    field = next(f for f in FIELDS if f.key == key)
    place = [p for p in field.places if not p.legacy][place_index]
    target = locate(regions(doc), place)
    assert target is not None, f"{key}: place not found"
    items = list(target.items)
    paragraphs = [p for i in items for p in (i.iter(qn("w:p")))]
    real = [p for p in paragraphs if not "".join(t.text or "" for t in p.iter(qn("w:t"))).lstrip().startswith("[REVIEW:")]
    rels = doc.part.rels
    styles = {st.style_id: st.name or "" for st in doc.styles}
    links = sorted(
        rels[h.get(qn("r:id"))].target_ref for p in real for h in p.iter(qn("w:hyperlink")) if h.get(qn("r:id"))
    )

    def count(tag: str, attr_ok=lambda e: True) -> int:
        return sum(1 for p in real for e in p.iter(qn(tag)) if attr_ok(e))

    return {
        "text": content_text(items),
        "links": links,
        "bold": count("w:b", lambda e: e.get(qn("w:val")) not in ("0", "false")) > 0,
        "italic": count("w:i", lambda e: e.get(qn("w:val")) not in ("0", "false")) > 0,
        "color": count("w:color", lambda e: e.get(qn("w:val")) not in ("auto", "000000", None)) > 0,
        "bullets": sum(1 for p in real if p.find(qn("w:pPr") + "/" + qn("w:numPr")) is not None
                       or styles.get(_style_id(p), "")
                       .startswith(("List Bullet", "List Number"))),
        "tables": sum(1 for i in items for _ in i.iter(qn("w:tbl"))) + sum(1 for i in items if i.tag == qn("w:tbl")),
    }


def _style_id(p):
    node = p.find(qn("w:pPr") + "/" + qn("w:pStyle"))
    return node.get(qn("w:val")) if node is not None else ""


def only_report(result: dict) -> dict:
    (item,) = result["continuity"]
    return item


def places_of(key: str) -> int:
    return len([p for p in next(f for f in FIELDS if f.key == key).places if not p.legacy])


def main() -> None:
    shutil.rmtree(W, ignore_errors=True)
    src = W / "src" / "Contoso"
    shutil.copytree(REPO / "examples" / "contoso-retail", src)
    v10_dir = W / "v10"
    gen(src, v10_dir)
    generated = next((v10_dir / "Contoso").glob("*_v1.0.docx"))

    spec = [{"key": k, "kind": "row", "scope": s, "label": lbl, "variant": v} for k, (s, lbl, v) in ROW.items()]
    spec += [{"key": k, "kind": "block", "scope": s, "label": "", "variant": v} for k, (s, v) in BLOCK.items()]
    spec_path = W / "spec.json"
    spec_path.write_text(json.dumps(spec), encoding="utf-8")
    edited_dir = W / "edited" / "Contoso"
    edited_dir.mkdir(parents=True)
    edited = edited_dir / generated.name
    done = subprocess.run(["pwsh", "-NoProfile", "-File", str(SCR / "wordfill.ps1"), "-In", str(generated),
                           "-Out", str(edited), "-Spec", str(spec_path)], capture_output=True, text=True)
    print(done.stdout.strip(), done.stderr.strip()[:600])
    if not edited.exists():
        raise SystemExit("Word fill failed")

    print("\n== 1. what Word saved (before)")
    before_doc = Document(str(edited))
    before = {f.key: signature(before_doc, f.key) for f in FIELDS}
    for key in [*ROW, *BLOCK]:
        check(f"OWNER[{key}]" in before[key]["text"], f"filled in Word: {key} ({(ROW.get(key) or BLOCK.get(key))[-1]})")

    # source change -> v1.1 ; run twice from identical copies to prove determinism
    table_dir = src / "Contoso Retail.SemanticModel" / "definition" / "tables"
    new_table = (table_dir / "Dim Promotion.tmdl").read_text(encoding="utf-8").replace("Dim Promotion", "Dim Campaign")
    (table_dir / "Dim Campaign.tmdl").write_text(new_table, encoding="utf-8")
    run_a, run_b = W / "run_a", W / "run_b"
    for d in (run_a, run_b):
        shutil.copytree(W / "edited", d)
    ra = gen(src, run_a)
    rb = gen(src, run_b)
    v11_a = next((run_a / "Contoso").glob("*_v1.1.docx"))
    v11_b = next((run_b / "Contoso").glob("*_v1.1.docx"))

    print("\n== 2. v1.0 (Word-filled) -> v1.1, source gained a table")
    c = ra["continuity"][0]
    print("   ", c["contributions"], "edited_generated_sections:", c["edited_generated_sections"])
    carried_expected = len(ROW) + len(BLOCK) - len(RESET)
    check(c["contributions"]["carried"] == carried_expected,
          f"all {carried_expected} owner areas moved (carried={c['contributions']['carried']})")
    check(c["contributions"]["not_carried"] == 0 and c["contributions"]["not_located"] == 0, "nothing lost or unlocated")
    check(c["edited_generated_sections"] == 0, "no false 'edited technical section' reports")
    flagged = sorted(item["field"] for item in c["review_items"])
    print("    review flags:", flagged)
    dependent = {f.key for f in FIELDS if f.groups}
    check(set(flagged) <= dependent and {"scope", "out_of_scope"} <= set(flagged),
          "flags only on fields that depend on a changed source group (scope and out of scope included)")

    doc11 = Document(str(v11_a))
    for key in [*ROW, *BLOCK]:
        for idx in range(places_of(key)):
            sig = signature(doc11, key, idx)
            if key in RESET:
                check("OWNER[" not in sig["text"], f"reset on purpose, not carried: {key}")
                continue
            want = before[key] if idx == 0 else None
            if idx == 0:
                diffs = [k for k in want if want[k] != sig[k]]
                check(not diffs, f"{key}: identical content and structure after move" + (f" DIFF {diffs}: {want} -> {sig}" if diffs else ""))
            else:
                check(sig["text"] == before[key]["text"], f"{key}: also filled in its second place")

    print("\n== 3. regenerated sections equal a fresh build; header IDs")
    gen(src, W / "fresh", "--fresh")
    fresh_doc = Document(str(next((W / "fresh" / "Contoso").glob("*.docx"))))
    fh, nh = section_hashes(regions(fresh_doc)), section_hashes(regions(doc11))
    diff = [k for k in fh if k in nh and fh[k] != nh[k]]
    check(not diff and set(fh) == set(nh), f"all {len(fh)} generated sections identical to a fresh build" + (f" DIFF {diff[:4]}" if diff else ""))
    hdr = [[c.text for c in r.cells] for r in doc11.sections[0].header.tables[0].rows]
    flat = " | ".join(" / ".join(dict.fromkeys(r)) for r in hdr)
    print("    header:", flat.replace("\n", " ")[:260])
    check("OWNER[doc.cmdb_id]" in flat, "page header CMDB ID shows the owner's value")
    check("OWNER[doc.id]" in flat, "page header Document ID shows the owner's value")
    check("Revision: 1.1" in flat, "page header revision is 1.1")

    print("\n== 4. deterministic: identical inputs, two runs")
    za, zb = zipfile.ZipFile(v11_a), zipfile.ZipFile(v11_b)
    names = sorted(set(za.namelist()) | set(zb.namelist()))
    differing = [n for n in names if (n not in za.namelist() or n not in zb.namelist() or za.read(n) != zb.read(n))
                 and not n.startswith("customXml/item")]
    check(not differing, f"every package part byte-identical outside the metadata id ({differing[:5]})")
    from pbip_documenter.continuity import package
    ma, _ = package.read_meta(v11_a)
    mb, _ = package.read_meta(v11_b)
    for m in (ma, mb):
        m.pop("generation_id"), m.pop("generated_at_utc")  # per-run by design
    check(ma == mb, "continuity metadata identical apart from the per-run id and timestamp")
    def scrub(report):  # the two runs live in different folders
        return json.dumps({k: v for k, v in report.items() if k != "previous_document"}, sort_keys=True)
    check(scrub(ra["continuity"][0]) == scrub(rb["continuity"][0]), "JSON continuity report identical")

    print("\n== 5. v1.1 -> v1.2 (forced, nothing changed): idempotent chain, review lines persist")
    r2 = gen(src, run_a, "--force")
    c2 = r2["continuity"][0]
    print("   ", c2["contributions"], "edited:", c2["edited_generated_sections"])
    doc12 = Document(str(next((run_a / "Contoso").glob("*_v1.2.docx"))))
    for key in [*ROW, *BLOCK]:
        if key in RESET:
            continue
        sig = signature(doc12, key)
        diffs = [k for k in before[key] if before[key][k] != sig[k]]
        check(not diffs, f"{key}: unchanged after second move" + (f" DIFF {diffs}" if diffs else ""))
    check(sorted(i["field"] for i in c2["review_items"]) == flagged,
          "the same review flags are still open (not duplicated, not dropped)")
    def marker_count(d):
        n = sum(1 for p in d.paragraphs if p.text.startswith("[REVIEW:"))
        return n + sum(1 for t in d.tables for r in t.rows for cell in dict.fromkeys(r.cells) for p in cell.paragraphs
                       if p.text.startswith("[REVIEW:"))
    check(marker_count(doc12) == len(flagged), f"exactly {len(flagged)} review lines in the document ({marker_count(doc12)})")

    print("\n== 6. the owner deletes the review lines in Word -> they are gone next release")
    shutil.copy(next((run_a / "Contoso").glob("*_v1.2.docx")), W / "v12_for_delete.docx")
    done = subprocess.run(["pwsh", "-NoProfile", "-File", str(SCR / "wordtool.ps1"), "-Action", "delete_review",
                           "-In", str(W / "v12_for_delete.docx"), "-Out", str(W / "v12_deleted.docx")],
                          capture_output=True, text=True)
    print("   ", done.stdout.strip())
    del_dir = W / "deleted" / "Contoso"
    del_dir.mkdir(parents=True)
    shutil.copy(W / "v12_deleted.docx", del_dir / "Contoso_DesignSpecification_full_v1.2.docx")
    r3 = gen(src, W / "deleted", "--force")
    c3 = r3["continuity"][0]
    print("   ", c3["contributions"], c3["review_items"])
    check(c3["review_items"] == [], "no review items after the owner deleted the lines")
    check(c3["contributions"]["carried"] == carried_expected, f"all {carried_expected} areas still carried")

    print("\n== 7. headings and labels retyped in Word (whole text, whole cell, renumbered): content still moves")
    from pbip_documenter.continuity import fields as fields_module
    check(len(regions(doc11).anchors) == len(fields_module._ANCHORS),
          f"hidden anchors survived Word's save: {len(regions(doc11).anchors)} of {len(fields_module._ANCHORS)}")
    ren_dir = W / "renamed" / "Contoso"
    ren_dir.mkdir(parents=True)
    renamed = ren_dir / edited.name
    done = subprocess.run(["pwsh", "-NoProfile", "-File", str(SCR / "wordrename.ps1"), "-In", str(edited),
                           "-Out", str(renamed)], capture_output=True, text=True)
    print("   ", done.stdout.strip(), done.stderr.strip()[:300])
    r7 = gen(src, W / "renamed", "--force")
    c7 = only_report(r7)
    print("   ", c7["contributions"], "sections carried:", c7["owner_sections_carried"],
          "unrecognised:", c7["unrecognised_sections"], c7["not_located_fields"])
    check(c7["contributions"]["carried"] == carried_expected and c7["contributions"]["not_located"] == 0,
          "every area found despite the renames")
    check(c7["owner_sections_carried"] == 0 and c7["unrecognised_sections"] == 0,
          "renamed headings not mistaken for new owner sections (no duplicates)")
    doc7 = Document(str(next((W / "renamed" / "Contoso").glob("*_v1.1.docx"))))
    for key in [*ROW, *BLOCK]:
        if key in RESET:
            continue
        sig = signature(doc7, key)
        diffs = [k for k in before[key] if before[key][k] != sig[k]]
        check(not diffs, f"{key}: identical after renamed heading/label" + (f" DIFF {diffs}" if diffs else ""))

    print("\n== 8. numbered lists restart at 1 in every area (read back from Word's own numbering)")
    done = subprocess.run(["pwsh", "-NoProfile", "-File", str(SCR / "wordlists.ps1"), "-In", str(v11_b)],
                          capture_output=True, text=True)
    marks = [line.split("|")[1] for line in done.stdout.splitlines() if line.startswith("LIST|")]
    print("    list numbers in v1.1:", marks)
    check(marks == ["1.", "2.", "3."] * 2, "two numbered lists, each 1. 2. 3.")

    print("\nRESULT:", "ALL PASS" if not FAILS else f"{len(FAILS)} FAILED")
    for f in FAILS:
        print("  -", f[:300])
    if FAILS:
        print(f"Files kept for inspection: {W}")
    else:
        shutil.rmtree(W, ignore_errors=True)


def word_available() -> bool:
    """Word is registered as a COM server; asking the registry does not start it."""
    if sys.platform != "win32" or shutil.which("pwsh") is None:
        return False
    probe = subprocess.run(
        ["pwsh", "-NoProfile", "-Command", r"Test-Path 'Registry::HKEY_CLASSES_ROOT\Word.Application'"],
        capture_output=True, text=True,
    )
    return probe.stdout.strip() == "True"


if __name__ == "__main__":
    if not word_available():
        print("SKIPPED: needs Windows, PowerShell 7 (pwsh) and Microsoft Word.")
        sys.exit(0)
    main()
    sys.exit(1 if FAILS else 0)
