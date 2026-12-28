# CLI reference

[← Product](../README.md) · [AI-agent workflow](AGENT_WORKFLOW.md) · [Actual Word output](EXAMPLES.md)

**One executable, one extraction engine, native editable Word diagrams.** The CLI makes it straightforward to inspect a Power BI project, detect source problems, generate its specification, and hand the result to an AI agent or CI pipeline.

## Get started

Install the latest release:

    pipx install pbip-documenter

`pipx` is not present on a stock Windows install: `python -m pip install --user pipx`, then `python -m pipx ensurepath`, then reopen the terminal. A plain `pip install pbip-documenter` works as well, and the release page carries a standalone Windows zip that needs no Python.

The four commands (`generate` is shown as a preview, then for real):

    pbip-documenter inspect "./MyReport" --details --json
    pbip-documenter validate "./MyReport" --strict --json
    pbip-documenter generate "./MyReport" --mode full --output "./output/MyReport.docx" --strict --dry-run --json
    pbip-documenter generate "./MyReport" --mode full --output "./output/MyReport.docx" --strict --manifest --no-overwrite --json
    pbip-documenter doctor --json

**Existing scripts still work:** the historical direct command, for example `pbip-documenter ./MyReport --mode full -o document.docx`, remains supported.

## Commands and capabilities

| Command | Purpose | Main options |
| :--- | :--- | :--- |
| **generate** | Preflight PBIP/PBIR/TMDL and produce editable Word specifications using the established renderer | --mode default/full, --output, --output-dir, --dry-run, --manifest, --no-overwrite, --template, --logo, --strict, --json, --previous, --fresh, --force, --document-version |
| **validate** | Diagnose recognizable malformed source files, including invalid PBIR pages/visuals and basic TMDL structural errors | --strict, --json |
| **inspect** | Return counts of tables, measures, relationships, roles, report pages and visuals | --details, --strict, --json |
| **doctor** | Check local runtime dependencies and optional template | --template, --json |

### Where the projects live

Pass one project folder, or a folder that holds project folders. With no path at all, the command uses the `Reports` folder in the working directory (for the Windows executable, else the one beside it), or the folder named in the `PBIP_REPORTS` environment variable:

    Reports/
      Contoso Retail/                      one project
        Contoso Retail.pbip
        Contoso Retail.Report/
        Contoso Retail.SemanticModel/
      Sales EMEA/                          another project
    Exported Documents/                    created for you, one folder per project

A folder counts as **one project** when it carries its own `.pbip` file, or when it is itself a `.Report` folder (a report exported without its `.pbip` wrapper). Anything else is treated as a container: the folders inside it are searched, up to three levels deep, so `Reports/2026/Sales EMEA/Sales EMEA.pbip` is found. Projects at different levels are all found, a project folder is not searched further, and folders that are not projects are reported as skipped (`FOLDER_SKIPPED`, info) rather than silently ignored. A folder whose name starts with a dot is not searched. Two projects with the same folder name would share an output folder, so the run is refused with `DUPLICATE_OUTPUT` and both paths.

A loose `.Report` folder sitting beside your projects does not turn the whole folder into one project; it is documented as a project in its own right. That is also how a **Fabric Git folder** works, where `X.Report` lies beside `X.SemanticModel` with no `.pbip`: every report is documented together with the model its `definition.pbir` references, if that model is in the same folder. A reference that cannot be followed is reported, and a `.SemanticModel` folder that no report uses is listed as skipped. When one `.pbip` folder holds several reports, the one the `.pbip` names is documented and the others are named in a note.

When an explicit single output filename is supplied, exactly one project must be selected. Without an explicit output, documents go under the working directory's **Exported Documents / ProjectName** tree.

Generation is read-only to PBIP source files, rejects nonexistent explicit templates and logos, and publishes finished DOCX files atomically. A regeneration writes the next document version beside the previous one (see [Living documentation](#living-documentation-version-continuity)); an edited or non-generated output file is never replaced. Saved diagrams are native Word DrawingML objects, not flattened screenshots.

## Preview, generate, verify

**1. Preview before writing.** The `--dry-run` option performs source validation and predicts output paths without creating directories or files:

    pbip-documenter generate "./MyReport" --mode full --strict --dry-run --output "./docs/spec.docx" --json

Inspect `planned_outputs`, `projects[].diagnostics` and `source_sha256`. A successful preview is not a guarantee that later Word generation will succeed.

**2. Generate with guardrails.** Write a complete editable DOCX with an opt-in handoff manifest:

    pbip-documenter generate "./MyReport" --mode full --strict --manifest --no-overwrite --output "./docs/spec.docx" --json

`--no-overwrite` refuses existing files, including the sidecar when requested. The DOCX and manifest use atomic no-clobber publication on supported local filesystems. A concurrent writer cannot silently replace their destination.

**3. Verify provenance.** The CLI returns `artifacts` with each document's SHA-256, source revision SHA-256, size, generator version, parser limitations and UTC generation time. With `--manifest`, it also writes `spec.manifest.json` alongside `spec.docx`. The manifest excludes raw DAX, connection strings and document contents.

**4. Process a portfolio.** For a parent directory of PBIP projects, use `--output-dir`:

    pbip-documenter generate "./Portfolio" --strict --mode full --output-dir "./Generated" --dry-run --json
    pbip-documenter generate "./Portfolio" --strict --mode full --output-dir "./Generated" --manifest --no-overwrite --json

Each project gets its own directory, document and optional manifest. Any source-validation error prevents all generation from starting. Later runtime failure can leave preceding successful documents: they are listed in `outputs` and `artifacts` even when `exit_code` is not 0, so inspect those before retrying. The historical command (and the double-clicked executable) instead carries on past a project that cannot be documented, names it at the end and exits with the code of the first failure.

Explicit templates must be valid Word DOCX archives; unsupported logo file extensions and invalid output extensions are rejected early. The historical command remains compatible.

### Release check in real Word

CI cannot prove how Word itself treats a saved document, so continuity has an opt-in check that drives a real Word: `python scripts/word_release_check/check.py` (Windows, Word and PowerShell 7; it prints `SKIPPED` and exits 0 elsewhere). It fills every owner area in Word in several ways, regenerates across versions, retypes headings and labels, deletes review lines and compares what arrives, then reports `ALL PASS` or the failed checks (exit 1). Word runs as its own process on temporary copies; a Word you already have open is never touched. Run it before a release that changes continuity or the document layout.

### Terminal output

Without `--json`, results are laid out for people: a badge per project (`NEW`, `UPDATED v1.0 -> v1.1`, `UP TO DATE`), the saved path, what was carried forward, an aligned list of areas to review with the reason for each, one `Next` instruction and a footer with counts and elapsed time. The same layout is printed everywhere; only the styling adapts to the stream:

- **Colour** only on an interactive terminal. `NO_COLOR=1` turns it off; `FORCE_COLOR=1` turns it on for standard output even when piped (`NO_COLOR` wins if both are set). Unless forced, a pipe or file never contains escape codes.
- **Symbols** (`√ × → ·` and the block-letter banner) only where the console encoding can show them; a code page such as cp437 or cp1252 gets ASCII (`+ x -> |`). A character the stream cannot encode is replaced, never raised.
- **Width**: review reasons wrap to the terminal on a console and are never wrapped when piped, so logs stay greppable.

Scripts and agents should use `--json`, which is unchanged and has no styling.

### Word template and logo

The built-in Word template ships inside the package, so a `pip` or `pipx` install produces the same document as the executable: page header, logo cell and revision boxes included. To use your own, pass `--template my.docx`, or save it as `Design Specification Template.docx` in the working folder or its `Templates` folder. Order: `--template`, then the working folder, then `Templates`, then the built-in one. A missing or unreadable template stops the run with `TEMPLATE_NOT_FOUND` or `TEMPLATE_INVALID` before anything is written.

The page header's logo cell shows a small placeholder logo of MyCorp, an invented company, until you supply yours; every run that writes such a document says so (`placeholder_logo` in the JSON result). To use your own, either pass `--logo company.png` or save the file as `logo.png` (also `.jpg`, `.jpeg`, `.gif`, `.bmp`, `.tif`, `.tiff`, in any capitalisation) in the working folder or its `Templates` folder; it is then used on every run without an option. Order: `--logo`, then `logo.*` in the working folder, then in `Templates`. Export a PNG with a transparent or white background, at least 600 px wide; it is scaled to fit about 1.85 x 0.48 in, keeping its proportions. SVG is not supported. A corrupt or unsupported file stops the run with `LOGO_INVALID` before anything is written. A template that already has its own logo (no "ORG logo" placeholder) is left as it is unless a logo is supplied. Changing the logo counts as a changed setting, so the next run writes a new version.

## Stable machine-readable output

With --json, each command prints **exactly one JSON object** on stdout. No banner, progress output or human prose contaminates the machine result. Every result has:

| Field | Meaning |
| :--- | :--- |
| schema_version | Versioned contract, initially **1.0** |
| command | generate, validate, inspect or doctor |
| status | ok or error |
| exit_code | Numeric process result |
| projects | Per-project validation, diagnostics, parser mode and safe inventory when requested |
| outputs | Generated DOCX paths for successful generation |
| diagnostics | Command-level errors with stable codes, severities and remediation hints |
| planned_outputs | Predicted Word paths for generate, including dry-run |
| artifacts | Source and DOCX hash evidence for each successfully generated file |
| placeholder_logo | true when the documents written show the invented MyCorp logo because none was supplied |

Example inventory from the public fictional Contoso fixture (the digest is a placeholder):

    {
      "schema_version": "1.0",
      "command": "inspect",
      "status": "ok",
      "exit_code": 0,
      "projects": [{
        "project": "contoso-retail",
        "valid": true,
        "strict": false,
        "parser": {"mode": "python_fallback", "confidence": "high", "full_tmdl_grammar_verified": false},
        "inventory": {"tables": 13, "measures": 55, "relationships": 19, "roles": 1, "report_pages": 5, "report_visuals": 54, "completeness": "11/12"},
        "source_sha256": "<source-fingerprint>"
      }],
      "outputs": [],
      "diagnostics": []
    }

The optional --details includes table and page names, but never exports raw DAX expressions, source connection strings or credential secrets. [Formal JSON Schema](../schemas/cli-result-v1.schema.json). Diagnostic messages use stable codes (for example **TMDL_TABLE_UNPARSED**) and severity (**error**, **warning**, **info**).

## Exit codes

| Code | Meaning |
| ---: | :--- |
| 0 | Success; source passed the requested validation |
| 2 | Invalid source path or CLI configuration, including missing template/logo or multiple projects with one output |
| 3 | Structural source validation failed; strict mode also blocks parser warnings |
| 4 | Doctor found a required dependency or template unavailable |
| 5 | Unexpected processing/output-verification failure |

**Strict is not a Microsoft TMDL compiler.** The Python reader follows Microsoft's published grammar and is compared with Microsoft's own library on public projects, but it does not check whether Power BI would accept the model. Items of a type it does not know are reported as a warning with their type and number, so strict mode stops on them; without `--strict` the document is written and lists them under Technical observations. Agents should not infer business requirements or tenant-level access from PBIP metadata.

## Recommended workflow

1. Run validate with --strict --json and review diagnostics.
2. Run inspect with --json and record the source fingerprint and inventory.
3. Run generate with --strict --json for the same project.
4. Verify the returned DOCX opens, contains Word native diagrams, and preserves expected source inventories.
5. Hand off the exact file, provenance and any outstanding confirmation items to the owner.

The [GitHub CI](../.github/workflows/ci.yml) verifies installed-package CLI commands on Linux and Windows. Existing acceptance also tests DOCX shape/connector integrity and actual PDF rendering. These tests validate the fictional public Contoso example, not arbitrary private projects.

**Distribution:** releases are published on GitHub after CI has passed for the tagged commit. The same package files are then uploaded to [PyPI](https://pypi.org/project/pbip-documenter/), unchanged.

## Living documentation: version continuity

Run the same `generate` command for every release. Fill in the owner fields in Word and save normally; the next run finds the previous document, writes the next version and carries your content forward. Nothing else is required: no export, tags, add-in or metadata file.

    pbip-documenter generate "./Sales" --mode full --output-dir "./Docs"      # Sales_..._full_v1.0.docx
    (complete the owner fields in Word, save)
    pbip-documenter generate "./Sales" --mode full --output-dir "./Docs"      # ..._v1.1.docx, content carried forward

**What is carried.** Owner-maintained fields: document/business/technical owner, classification, CMDB ID, purpose, users, business scope, out of scope, assumptions, workspace, deployment path, refresh schedule/owner/gateway, access notes, references, support contacts and queue, organisation-specific support scenarios and maintenance activities. Text, lists, tables, hyperlinks and images are copied. Technical sections are always regenerated from the PBIP. Release-specific fields (related change, testing evidence, release notes) start empty each version. Revision history is appended, never rewritten, and a regeneration never marks a document as approved.

**What is flagged.** If something an owner field depends on changed (pages, tables, data sources, connectivity or RLS roles), the carried content gets a red `[REVIEW: ...]` line. It stays in every later version until the owner deletes it in Word. Content that cannot be copied safely (embedded objects, charts) becomes a `[NOT CARRIED]` notice, and edits made inside generated technical sections are reported but not copied: the previous document is never modified, so it remains the recovery copy.

**Finding the previous document.** Only the output folder (or the folder of `--output`) is searched, ignoring Word lock files; when the project's folder there holds no document of the report, one other project's folder beside it may: see *Renamed project folders* below. A document matches by embedded report logical ID (project name when none exists), so renaming files or folders is safe. The highest version wins and identical copies collapse. When a concise and a full document share the latest version, the run continues the one matching the mode it is writing, taken from the document's embedded data or, for documents written before continuity existed, from the generated file name. Only genuinely indistinguishable copies stop the run with `PREDECESSOR_AMBIGUOUS`, which lists them: choose one with `--previous`, or start a new lineage with `--fresh`. Documents made before this feature, or whose embedded data was stripped, are read by their headings and labels; anything not provably untouched is carried with a review line.

**Renamed project folders.** A document in another folder of the same output folder is continued when it belongs to the same report identifier and report name, exactly one such folder exists, and that folder is not another project of the run. The new version is written to the folder of the new name, and the run says which folder it continued from (`PREDECESSOR_MOVED`). Reports without an identifier are matched by project name only, so for those pass `--previous` once.

**After upgrading PBIP Documenter.** When a release changes what documents look like, the next plain run writes a new version for unchanged projects too (`LAYOUT_REFRESHED`), carries the owner's text as always and asks for no reviews. The revision history says that only the layout changed. If the older document cannot be continued yet (it is open in Word, has tracked changes, or is an edited file at the `--output` path), it stays as it is, the run still succeeds and `LAYOUT_NOT_REFRESHED` names the reason.

**More about what is carried.**

- *Owner-added sections.* A heading with content that the owner adds directly after an owner area, or at the end of the document, is carried to the same place and counted in `owner_sections_carried`. Text typed inside generated technical sections is not carried; it is counted in `unrecognised_sections`.
- *Lists.* Bullets keep their nesting level; each carried numbered list restarts at 1.
- *Two places, one field.* Business owner exists in the document control table and in section 4.1. If both were edited and differ, the one edited most recently is kept and the other is shown in the document in a `[REVIEW: ...]` line (never in the JSON result). Once the owner makes both agree the flag goes away.
- *Renamed headings and labels.* Each owner area carries a hidden bookmark, so retyping or renumbering a heading or label does not lose content. An area whose label was reworded in a document written before bookmarks existed is listed in `not_located_fields`, never guessed.
- *IDs.* Document control shows `Report ID` (the report's stable identifier, always regenerated) and `Document ID` (an owner field, carried). The page header repeats `Document ID`, `CMDB ID` and `Revision`.

**What the `continuity` array of a `generate` result holds** (counts, field keys and generated headings only, never owner text): `status` (`initial`, `continue`, `current`), `output_version`, `previous_version`, `previous_document`, `legacy_import`, `contributions` (`carried`, `needs_review`, `reset`, `not_carried`, `not_located`), `review_items` (`field`, `label`, `reason`), `edited_generated_sections` and `edited_section_names`, `not_located_fields`, `unrecognised_sections`, `owner_sections_carried`.

**Diagnostics specific to continuity.**

| Code | Severity / exit | Meaning and action |
| :--- | :--- | :--- |
| `SOURCE_UNCHANGED` | info | Nothing changed since the previous version; nothing is written. |
| `LAYOUT_REFRESHED` | info | The source is unchanged, but an older release wrote the document; a new version has the current layout. |
| `LAYOUT_NOT_REFRESHED` | info | As above, but the document could not be continued yet; the message says why. |
| `PREDECESSOR_MOVED` | info | The document was found under the project folder's earlier name. For a copied project, use `--fresh`. |
| `OUTPUT_EDITED` | error, 2 | The target file is edited or not generated by this tool and is never replaced. Choose another `--output`. |
| `OUTPUT_LOCKED` | error, 2 | The target cannot be written, usually because it is open in Word. Close it or choose another `--output`. |
| `PREDECESSOR_OPEN` | warning | The previous document is open in Word; edits not yet saved are not carried. Save, then rerun. |
| `PREDECESSOR_CHANGED` | error, 3 | The previous document was saved during generation. Close Word and retry. |
| `PREDECESSOR_AMBIGUOUS`, `PREDECESSOR_TRACKED_CHANGES`, `PREDECESSOR_UNREADABLE` | error, 2 | See the hint in the result; pass `--previous` or `--fresh`, accept tracked changes, or re-save in Word. |
| `GENERATION_FAILED`, `STAMP_FAILED` | error, 5 | This project's document could not be built, or its continuity data could not be embedded. Nothing was published for it and the previous document is untouched. |
| `UNEXPECTED_ERROR` | error, 5 | An unforeseen failure, reported with its type and a short message instead of a traceback. |

| Option | Behaviour |
| :--- | :--- |
| `--previous PATH` | Continue from this document (it must belong to the same report) |
| `--fresh` | Ignore any previous document and start at 1.0 (not together with `--previous`) |
| `--force` | Write the next version even when nothing changed. Never needed after an upgrade |
| `--document-version V` | Use an explicit `major.minor` version greater than the previous one |

When source, generation settings (mode, template, logo) and layout are unchanged, nothing is written and the result carries the info diagnostic `SOURCE_UNCHANGED`. The JSON result gains a `continuity` array (one object per project): status `initial`, `continue` or `current`, versions, counts of carried, review and not-carried contributions, and `review_items` as field keys with reasons. It never contains the business text. `--dry-run` produces the same plan without writing. In a portfolio, every project is planned before any is generated, so one ambiguous project stops the whole batch.

**Overwrite protection.** Default file names include the version and are never replaced. An existing output is only replaced if it is an unedited generated document (its body still matches the hash embedded at generation). Edited documents, and files not generated by this version, are refused with `OUTPUT_EDITED`; a Save in Word counts as an edit.

Diagnostics: `PREDECESSOR_AMBIGUOUS`, `PREDECESSOR_IDENTITY_MISMATCH`, `PREDECESSOR_METADATA_UNSUPPORTED`, `PREDECESSOR_UNREADABLE`, `PREDECESSOR_CHANGED` (the previous file was saved during generation), `PREDECESSOR_TRACKED_CHANGES` (accept or reject tracked changes first), `VERSION_INVALID`, `VERSION_NOT_INCREASING`, `VERSION_REQUIRED`, `OUTPUT_EDITED`, `SOURCE_UNCHANGED`, `LAYOUT_REFRESHED`, `LAYOUT_NOT_REFRESHED`, `PREDECESSOR_MOVED`.

**Known limits.** Edits to native diagrams and to generated tables are reported, not merged. A heading the owner renamed inside generated technical content cannot be told from one they added, so a section typed there is reported in `unrecognised_sections` instead of being moved. Unsaved edits in an open Word window cannot be seen; close Word first.
