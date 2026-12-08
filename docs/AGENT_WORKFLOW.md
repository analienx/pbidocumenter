# Run PBIP Documenter with an AI agent

[← Repository overview](../README.md) · [CLI options](CLI.md) · [Real screenshots](EXAMPLES.md)

PBIP Documenter works well with agents because its core task has a **deterministic file input and output**. The agent does not need to navigate Power BI Desktop, impersonate a user or infer undocumented business requirements. Give it a PBIP project path, an output DOCX path and an explicit verification checklist.

## Copyable agent instruction

```text
You are documenting the Power BI project at:
  <ABSOLUTE_PATH_TO_PBIP_PROJECT>

1. Confirm this path contains a valid PBIP project. Do not edit any
   PBIP, PBIR, TMDL, source report or dataset files.
2. Validate and inspect first:
   pbip-documenter validate "<ABSOLUTE_PATH_TO_PBIP_PROJECT>" --strict --json
   pbip-documenter inspect "<ABSOLUTE_PATH_TO_PBIP_PROJECT>" --json
   Stop if validation fails; retain the source_sha256.
   Preview the document path without writing any files:
   pbip-documenter generate "<ABSOLUTE_PATH_TO_PBIP_PROJECT>"
     --mode full --strict --dry-run --json --output "<OUTPUT_DIRECTORY>/design-specification.docx"
3. Generate through the same existing Word engine:
   pbip-documenter generate "<ABSOLUTE_PATH_TO_PBIP_PROJECT>"
     --mode full --strict --manifest --no-overwrite --json --output "<OUTPUT_DIRECTORY>/design-specification.docx"
   Treat a nonzero exit code or missing output as failure.
4. Verify the DOCX opens, contains substantive headings and source
   inventories, and includes native Word DrawingML shapes/connectors
   for model relationships, lineage and PBIR page wireframes. Don't
   mistake README preview JPGs for embedded diagram images.
5. Report extracted facts separately from generated recommendations
   and human-confirmation fields. Never invent scope, owners, RLS,
   classification, business impact or refresh SLAs.
6. Verify the returned DOCX SHA-256, source SHA-256 and optional manifest.
   Return the exact file path and a concise completeness summary.
   Do not publish source project or generated documents externally.
```

Run the command on **one project at a time** when passing `--output`. The CLI refuses an explicit single DOCX filename if it discovers multiple valid projects; without `--output`, each project gets a separate path beneath `Exported Documents/` in the working directory.

## Minimal terminal workflow

```bash
# Optional installation (normal project dependencies are installed explicitly)
pipx install "git+https://github.com/analienx/pbidocumenter.git@main"

# Generate the full design specification
pbip-documenter generate "path/to/YourProject" --mode full --strict --manifest --no-overwrite --json \
  --output "output/YourProject-design-specification.docx"
```

For a later release, run the same command with a new output path or `--output-dir`: owner-authored Word content is carried forward and `continuity.review_items` in the JSON lists what the owner should re-check. `SOURCE_UNCHANGED` means nothing needed regenerating; `PREDECESSOR_AMBIGUOUS` needs a human or agent to choose with `--previous`. Never overwrite a document that was edited in Word: the CLI refuses with `OUTPUT_EDITED`. See [Living documentation](CLI.md#living-documentation-version-continuity).

This installs from the current GitHub source. The sample screenshots and [permanent downloadable documents](samples/README.md) are pinned to an earlier, recorded source commit; use that commit when exact output reproducibility matters.

## Recommended agent acceptance

| Gate | Expected behavior |
| :--- | :--- |
| **Source integrity** | Input PBIP/PBIR/TMDL files are not modified |
| **Command** | Installed `pbip-documenter` exits successfully |
| **DOCX** | Valid ZIP/OOXML, nonempty heading structure and substantive technical tables |
| **Editable diagrams** | Native OOXML DrawingML groups, shapes and connectors, not flattened report screenshots; regenerate by rerunning the CLI after PBIP changes |
| **Completeness** | Table, measure, relationship, page and visual counts are consistent with source |
| **Business certainty** | Suggested requirements and unverified metadata are explicitly flagged |
| **Privacy** | Source projects, DOCX files and logs remain in approved local/private locations |
| **Handoff** | Exact output path, mode, input revision and any warnings are provided |

The repository's own [CI](../.github/workflows/ci.yml) proves this for the fictional public Contoso fixture using installed-wheel generation, structured comparisons and rendered-page evidence. It cannot certify your customer's domain requirements or pixel-perfect Microsoft Word pagination.

## What the components do

```text
PBIP project directory
    |
    |--- report definition (PBIR: pages, visuals, bindings)
    |--- semantic model (TMDL: tables, measures, relationships)
    |
    v
copiloter.py                 Extract normalized source facts
    |
    v
pbip_documenter/cli.py      Select project, mode and output
    |
    v
services/document_service.py  Assemble Word specification
    |
    v
docx_render/                Apply headings, tables, diagrams, navigation
    |
    v
editable .docx              Agent checks and hands off to owner
```

See [architecture](ARCHITECTURE.md) for the code boundaries. For optional Power BI report-quality review, [VQS integration](VQS_OPTIONAL.md) is separate; it is **not** part of the document generator's success criteria.
