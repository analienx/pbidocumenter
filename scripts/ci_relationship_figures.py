"""Render the relationship figures of four invented model sizes and of Contoso to page images (GitHub runner only).

LibreOffice is a repeatable renderer, not proof of how Microsoft Word paginates.
"""

from __future__ import annotations

import argparse
import subprocess
from pathlib import Path

import pymupdf

from copiloter import PbipProject, build_project_summary
from pbip_documenter.services.document_service import build_doc
from pbip_documenter.tests.helpers import SIZES, model_of_size

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out-dir", type=Path, required=True)
    out = parser.parse_args().out_dir.resolve()
    out.mkdir(parents=True, exist_ok=True)
    cases = {name: model_of_size(count) for name, count in SIZES.items()}
    cases["contoso"] = build_project_summary(PbipProject(ROOT / "examples" / "contoso-retail"))
    template = next((ROOT / "pbip_documenter" / "assets").glob("*.docx"))
    for name, summary in cases.items():
        build_doc(summary, template_path=str(template)).save(str(out / f"{name}.docx"))
    subprocess.run(["libreoffice", "--headless", "--convert-to", "pdf", "--outdir", str(out),
                    *(str(out / f"{name}.docx") for name in cases)], check=True, timeout=240)
    for name in cases:
        with pymupdf.open(out / f"{name}.pdf") as pdf:
            shown = 0
            for number, page in enumerate(pdf, 1):
                text = page.get_text()
                for x0, y0, x1, y1, *_ in page.get_text("blocks"):
                    assert x0 > -3 and y0 > -3 and x1 < page.rect.width + 3 and y1 < page.rect.height + 3, (name, number)
                if "Which table filters which" in text or "that filter it" in text or "Data lineage:" in text:
                    page.get_pixmap(dpi=100).save(out / f"{name}-{number:02}.png")
                    shown += 1
            assert shown, f"No relationship figure was rendered for {name}"
            print(name, len(pdf), "pages,", shown, "with figures", flush=True)


if __name__ == "__main__":
    main()
