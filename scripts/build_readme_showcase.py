"""Regenerate public, provenance-hashed screenshots from real CI document renders.

Run with Pillow and PyMuPDF installed, after downloading the corresponding
GitHub Actions DOCX-render-acceptance artifact. Never synthesize report data.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
from pathlib import Path

import pymupdf
from build_readme_hero import DETAILS
from build_readme_hero import create as build_hero
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
EXPECTED = {
    "tables_verified": 13,
    "measures_verified": 55,
    "relationships_verified": 19,
    "pages_verified": 5,
    "visuals_verified": 54,
}
PAGES = {  # the first page after the contents list that shows this text
    "contents.jpg": "Table of Contents",
    "semantic-model.jpg": "3.1.1 Table inventory",
    "model-lineage.jpg": "Which table filters which",
    "hierarchies.jpg": "Hierarchies, from the first level to the last",
    "power-query.jpg": "Full M / Power Query code",
    "dax-measures.jpg": "Full DAX code",
    "report-wireframe.jpg": "Executive overview page layout",
    "technical-observations.jpg": "3.6 Technical observations",
}


def find_page(pdf: Path, text: str) -> int:
    with pymupdf.open(pdf) as document:
        for number, page in enumerate(document, 1):
            if text in " ".join(page.get_text().split()) and (number > 1 or text == "Table of Contents"):
                return number
    raise AssertionError(f"No page shows {text!r}")


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def render_pdf_page(pdf: Path, page: int) -> Image.Image:
    with pymupdf.open(pdf) as document:
        pixmap = document[page - 1].get_pixmap(matrix=pymupdf.Matrix(2.15, 2.15), alpha=False)
        return Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--evidence-dir", type=Path, required=True)
    parser.add_argument("--run-id", default="51983958482")
    parser.add_argument("--source-commit", default="71558a475c751483607c955bc23e43cbf9cd3e4b")
    parser.add_argument("--out-dir", type=Path, default=ROOT / "docs/images")
    args = parser.parse_args()
    evidence = args.evidence_dir.resolve()
    out = args.out_dir.resolve()
    images = out / "showcase"
    images.mkdir(parents=True, exist_ok=True)

    report = json.loads((evidence / "word-render-acceptance.json").read_text(encoding="utf-8"))
    assert report["source_project"] == "examples/contoso-retail"
    for mode in ("full", "default"):
        inventory = report["documents"][mode]["inventory"]
        for key, value in EXPECTED.items():
            assert inventory[key] == value, f"{mode}: {key} changed; do not reuse historical screenshots"
        assert report["documents"][mode]["render"]["outside_page_blocks"] == 0

    tree = subprocess.check_output(
        ["git", "-C", str(ROOT), "rev-parse", "HEAD:examples/contoso-retail"],
        text=True,
    ).strip()
    provenance = {
        "fixture": "examples/contoso-retail",
        "fixture_git_tree": tree,
        "github_workflow_run": args.run_id,
        "source_commit": args.source_commit,
        "render_engine": "LibreOffice PDF from installed-wheel DOCX CI",
        "screenshot_truth": "Full pages: unmodified PDF renders; detail crops: original rendered page pixels; hero: decorative layout composed from real Word excerpts, not a Power BI Desktop screenshot.",
        "inventory": EXPECTED,
        "pdf_sha256": {},
        "images": {},
        "samples": {},
    }
    for mode in ("default", "full"):
        pdf = evidence / f"contoso-{mode}.pdf"
        provenance["pdf_sha256"][pdf.name] = digest(pdf)

    mode, found = "full", {}
    for name, text in PAGES.items():
        path = images / name
        page = found[name] = find_page(evidence / f"contoso-{mode}.pdf", text)
        render_pdf_page(evidence / f"contoso-{mode}.pdf", page).save(
            path, "JPEG", quality=84, subsampling=0, optimize=True, progressive=True
        )
        provenance["images"][f"showcase/{name}"] = {
            "generated_document": f"contoso-{mode}.docx",
            "render_pdf": f"contoso-{mode}.pdf",
            "pdf_page_1based": page,
            "sha256": digest(path),
        }

    created = build_hero(out)
    for relative, path in created.items():
        crop = DETAILS.get(path.name)
        sources = [crop[0]] if crop else ["model-lineage.jpg", "report-wireframe.jpg"]
        provenance["images"][relative] = {
            "note": (
                "Authentic source-page crop"
                if crop else
                "Decorative layout composed from real generated Word-page crops"
            ),
            "source_pdf_pages_1based": [found[name] for name in sources],
            "sha256": digest(path),
        }

    sample_files = {
        "Contoso-Retail-full.docx": ("full", "docx"),
        "Contoso-Retail-concise.docx": ("default", "docx"),
        "Contoso-Retail-full.pdf": ("full", "pdf"),
    }
    for name, (mode, kind) in sample_files.items():
        sample = ROOT / "docs/samples" / name
        assert sample.is_file(), f"Missing verified, committed sample: {sample}"
        if kind == "pdf":
            assert digest(sample) == provenance["pdf_sha256"][f"contoso-{mode}.pdf"]
        provenance["samples"][f"docs/samples/{name}"] = {
            "mode": mode,
            "format": kind,
            "sha256": digest(sample),
            "byte_size": sample.stat().st_size,
        }

    (out / "showcase-provenance.json").write_text(
        json.dumps(provenance, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(f"Generated {len(PAGES)} full document pages, {len(DETAILS)} cropped excerpts, hero and social preview")
    print("Verified 3 real example documents and Git fixture", tree[:12])


if __name__ == "__main__":
    main()
