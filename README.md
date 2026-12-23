<p align="center">
  <img src="docs/images/hero-product.png" alt="PBIP Documenter — semantic-model relationships and report-page wireframes taken from real generated Word documents" width="100%">
</p>

<h1 align="center">PBIP Documenter</h1>

<p align="center"><strong>Generate complete Power BI specifications with editable native Word diagrams — not flattened pictures.</strong></p>

<p align="center">
  An open-source <strong>Power BI documentation generator</strong> for <strong>PBIP, PBIR and TMDL</strong> projects: the semantic model, DAX measures, Power Query lineage and report visuals become an editable <strong>Microsoft Word</strong> design specification, run from the command line or by an <strong>AI coding agent</strong>.
</p>
<p align="center">
  <a href="https://github.com/analienx/pbidocumenter/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/analienx/pbidocumenter/actions/workflows/ci.yml/badge.svg"></a>
  <a href="LICENSE"><img alt="Apache-2.0 license" src="https://img.shields.io/badge/license-Apache--2.0-304C70"></a>
</p>
<p align="center">
  <a href="https://analienx.github.io/pbidocumenter/">Website</a> &nbsp;·&nbsp;
  <a href="#try-it-in-two-commands">Get started</a> &nbsp;·&nbsp;
  <a href="#explore-an-actual-generated-document">Explore real output</a> &nbsp;·&nbsp;
  <a href="docs/AGENT_WORKFLOW.md">Use with an AI agent</a> &nbsp;·&nbsp;
  <a href="docs/ARCHITECTURE.md">Architecture</a>
</p>

<p align="center">
  <a href="https://github.com/analienx/pbidocumenter/releases/latest"><strong>Latest release: 6.2.0</strong></a> ·
  6.x brings living documentation that carries what you wrote yourself across regenerations,
  your own header logo and Word template, a whole folder of projects in one command,
  redrawn model and lineage diagrams, and redesigned terminal output ·
  <a href="CHANGELOG.md">full changelog</a>
</p>

---

## Reverse-engineer Power BI into editable technical documentation

Point PBIP Documenter at a local **PBIP / PBIR / TMDL project**. It reads the semantic model and report structure, then builds a Word specification with **diagrams generated from your actual source**. No Power BI Desktop or tenant connection is required for core generation.

### Seven defining capabilities

| Capability | What you get |
| :-- | :-- |
| **Native editable Word diagrams** | **DrawingML shapes, connectors and text**, not flattened PNGs: model relationships, source lineage and report-page wireframes. |
| **Data lineage and model architecture** | Source → staging queries → loaded tables → report usage, plus relationships, columns, roles and partitions. |
| **DAX and Power Query documentation** | Measure inventories, DAX expressions, M transformations, hierarchies and calculation groups where present; expanded source code in full mode. |
| **Report reverse-engineering** | PBIR-derived page wireframes, visual types/positions, field bindings, filters, bookmarks and navigation actions. |
| **Technical quality insights** | Categorized technical observations, warnings and review opportunities for maintenance and handover. |
| **Living documentation** | Regenerate after every model or report change: owner-maintained fields (owners, purpose, scope, refresh, support) are carried into the new version, a changed source is flagged with a `[REVIEW: ...]` line, and the previous document is never modified. |
| **Agent-ready Word handover** | Concise/full DOCX with native headings, tables, linked contents and clearly labeled owner-confirmation fields; source-read-only CLI. |

**Dynamic means generated from the PBIP source at runtime.** In the resulting Word document, diagrams are editable native shapes and connectors, not screenshot images. Each document is a snapshot of the source as it was, **not a live-synced connection** to Power BI; when the model or report changes you run the command again, and the next version carries your own content forward. [How DrawingML works](docs/ARCHITECTURE.md#native-word-diagrams--not-static-images).

Relationship figures scale with the model: an overview matrix, then one figure per filtered table. CI renders them for four invented models of 6 to 160 tables and for Contoso.

## Document confidently: preview, generate, verify

PBIP Documenter combines a **premium agent-ready CLI** with editable, source-derived Microsoft Word diagrams. The CLI validates input, previews destinations, supports safe batch output and returns auditable SHA-256 provenance.

    # Understand the source
    pbip-documenter inspect "./MyReport" --details --json

    # Plan Word generation without writing files
    pbip-documenter generate "./MyReport" --strict --mode full --dry-run -o specification.docx --json

    # Generate with atomic no-clobber and an audit-ready manifest
    pbip-documenter generate "./MyReport" --strict --mode full --manifest --no-overwrite -o specification.docx --json

For multiple reports, choose `--output-dir ./Generated` to create separate folders and Word files. An agent receives **versioned JSON** with clear diagnostics, remediation hints, source revision hashes, output hashes and paths. The original CLI remains compatible.

**No hidden magic:** the default parser is a lightweight Python TMDL parser, not full Microsoft TMDL grammar certification. The resulting diagrams are native editable Word shapes and connectors, not screenshots.

[CLI reference](docs/CLI.md) · [JSON contract](schemas/cli-result-v1.schema.json) · [AI-agent runbook](docs/AGENT_WORKFLOW.md)

## Explore an actual generated document

Open the complete example before installing anything. All three files were generated from the **fictional Contoso Retail PBIP project** and checked in so the proof doesn't expire with a CI artifact.

| Preview | Download the editable file |
| :-- | :-- |
| **[View the full 24-page specification (PDF)](docs/samples/Contoso-Retail-full.pdf)** | **[Full technical specification (.docx)](docs/samples/Contoso-Retail-full.docx)** |
| [Browse all seven full-page screenshots](docs/EXAMPLES.md) | [Concise 15-page specification (.docx)](docs/samples/Contoso-Retail-concise.docx) |

| **Semantic-model relationships** | **Report-page layout and bindings** |
| :--: | :--: |
| [![Cropped detail from generated Word model-relationship page](docs/images/showcase/detail-lineage.jpg)](docs/images/showcase/model-lineage.jpg) | [![Cropped detail from generated Word report-page wireframe](docs/images/showcase/detail-wireframe.jpg)](docs/images/showcase/report-wireframe.jpg) |
| *Native Word shapes and relationship connectors* | *Native Word shapes and PBIR-derived layout* |

**These images are only GitHub previews.** The [actual DOCX](docs/samples/Contoso-Retail-full.docx) has native Word DrawingML diagrams. Its generated Contoso example contains **9 grouped diagrams, 109 native shape elements, 19 connector endpoint pairs and no diagram stored as a picture** (the one image in the file is the header logo). On every change, CI checks that the installed package still draws native shapes with connected endpoints and embeds no images.

<sub>Source-based acceptance for this example: **12 tables · 55 measures · 19 relationships · 5 pages · 54 visuals**. Crops above come directly from the original generated document pages. [Source and screenshot evidence](docs/EXAMPLES.md#verified-against-the-original-pbip) · [File checksums](docs/samples/README.md).</sub>

## Try it in two commands

```bash
pipx install "git+https://github.com/analienx/pbidocumenter.git@main"
pbip-documenter "/path/to/YourProject" --mode full --output design-specification.docx
```

No `pipx` on Windows? `python -m pip install --user pipx` then `python -m pipx ensurepath`, and reopen the terminal. Plain `pip install "git+https://github.com/analienx/pbidocumenter.git@main"` works too.

That's it: open the editable `design-specification.docx` in Word. Prefer a shorter document? Omit `--mode full`. Prefer multiple projects? Omit `--output`; each valid project gets its own Word file under `Exported Documents/` in your working directory.

**Where do the project files go?** Either point the command straight at one project folder (the one holding `<Name>.pbip`), or keep several of them inside a `Reports` folder and run the command with no path at all:

```text
Reports/                      <- the default location, beside where you run the command
  Contoso Retail/             <- one project
    Contoso Retail.pbip
    Contoso Retail.Report/
    Contoso Retail.SemanticModel/
  Sales EMEA/                 <- another project
Exported Documents/           <- created for you; one folder of Word files per project
```

A folder is treated as **one project** when it holds its own `.pbip` (or is itself a `.Report`); otherwise the folders inside it are searched, up to three levels deep, and every project found is documented. Folders that are not projects are listed as skipped, and a folder whose name starts with a dot is not searched. A **Fabric Git folder** (`X.Report` beside `X.SemanticModel`, no `.pbip`) works too: each report is documented together with the model it references.

**Next release?** Run the same command again. Owner-maintained Word content (owners, purpose, scope, refresh schedule, support details) is carried into the next document version, technical sections are regenerated from the PBIP, and anything that may need the owner's attention is marked with a `[REVIEW: ...]` line. The previous document is never modified, and an edited document is never overwritten. See [Living documentation](docs/CLI.md#living-documentation-version-continuity).

**No Python on the machine?** Download [`pbip-documenter-6.2.0-windows.zip`](https://github.com/analienx/pbidocumenter/releases/latest) from the latest release (a zip, because browsers and mail gateways block a bare `.exe`). Right-click the zip, Properties, tick **Unblock**, extract it, put your PBIP project folder into `Reports` and double-click `pbip_documenter.exe`. The build is not code-signed, so Windows will say the publisher is unknown.

**Your own branding?** Save a `logo.png` in your working folder (or pass `--logo mark.png`) and it goes into the page header of every page; `--template` takes your own Word template. Without either, documents use the built-in template with the logo of NewCo, an invented company, as a placeholder.

**Trying the sample?** Clone this repository and substitute `examples/contoso-retail` for the project path. The sample PBIP is in the Git checkout, **not installed by pipx**. [Full CLI reference](docs/CLI.md).

> **Distribution:** install from GitHub as shown above, or take the built wheel, source archive and Windows zip from the [latest release](https://github.com/analienx/pbidocumenter/releases/latest). **This project is not published on PyPI**, so a package installed under that name is not this project. Every release artifact is listed with its SHA-256 on the release page. The [permanent samples](docs/samples/README.md) were generated from a specifically recorded commit, and output may evolve on `main`.

**Source facts, not invented requirements:** ownership, scope, classification, refresh SLAs and tenant-level access are marked for confirmation whenever the PBIP files cannot establish them.

## Built for developers and AI agents

**Made for agentic development.** Any AI coding agent with approved terminal access can run the same CLI, inspect the resulting DOCX, compare its inventories to the source and hand it to a human reviewer: the JSON result is versioned and schema-checked, the source is only ever read, and nothing needs an agent-specific account or service connection. Give it a prompt like this:

```text
Generate a full PBIP Documenter specification for this project.
Keep the source read-only. Verify the DOCX output and source inventories.
Flag assumptions and missing owner details; do not invent requirements.
Return the exact document path and any limitations.
```

[Copy the complete agent workflow](docs/AGENT_WORKFLOW.md) · [See the simple architecture](docs/ARCHITECTURE.md)

## How it works

```mermaid
flowchart LR
    A["PBIP / PBIR / TMDL"] --> B["Source extraction"]
    B --> C["Model and report inventory"]
    C --> D["Native DrawingML diagrams<br/>and Word renderer"]
    D --> E["Editable DOCX<br/>model / lineage / wireframes"]
```

Core generation is **local and read-only**. GitHub CI separately exercises the **installed wheel**, compares source inventories and renders documents to PDF for page-level evidence. The PDF renderer is LibreOffice, so it does **not** certify exact Microsoft Word pagination. [Architecture, trust boundaries and acceptance](docs/ARCHITECTURE.md).

## Frequently asked questions

**How do I document a Power BI report in Word?** Save the report as a PBIP project, then run `pbip-documenter "<project folder>" --mode full`. You get a Word design specification with the semantic model, relationships, DAX measures, Power Query lineage and page-by-page report wireframes, all as editable Word objects you can rework before handover.

**Can it document a `.pbix` file?** Not directly: it reads the open PBIP / PBIR / TMDL format, not the packed binary. In Power BI Desktop use *File → Save as → Power BI project (`.pbip`)* to produce a project folder, then point the tool at that folder; older Desktop versions need that save option switched on in preview features first.

**Does it need Power BI Desktop, a Fabric capacity or a tenant connection?** No. Core generation reads the local files only, with no sign-in. The optional [inventory enrichment](docs/INVENTORY.md) can add Power BI Service and Jira context if you want it.

**Can an AI agent generate and verify the documentation?** Yes, the CLI is designed for it. It returns versioned JSON with diagnostics, source hashes and output hashes, so an agent can plan, generate and then verify the document against the source. See the [AI-agent runbook](docs/AGENT_WORKFLOW.md).

**What is VQS, and do I need it?** [Visual Quality System](https://github.com/analienx/visual-quality-system) is a separate public project that checks and repairs **Power BI report visuals and layout quality**. PBIP Documenter documents a report; VQS improves it. Neither requires the other — [how to combine them](docs/VQS_OPTIONAL.md).

**What happens to the text I wrote in last month's document?** It is carried into the next version. Owners, purpose, scope, refresh schedule and support details move across, a changed source adds a `[REVIEW: ...]` line beside the field, and your previous file is never touched. See [Living documentation](docs/CLI.md#living-documentation-version-continuity).

### Go further

| Using the tool | Understanding or contributing |
| :-- | :-- |
| [Real Word output gallery](docs/EXAMPLES.md) | [Architecture and components](docs/ARCHITECTURE.md) |
| [AI-agent runbook](docs/AGENT_WORKFLOW.md) | [Contributing](CONTRIBUTING.md) |
| [CLI reference](docs/CLI.md) | [Changelog](CHANGELOG.md) |
| [Optional inventory enrichment](docs/INVENTORY.md) | [Security](SECURITY.md) and [support](SUPPORT.md) |

**Privacy first:** don't commit customer PBIP projects, credentials, caches or generated client documents. Use the fictional public sample for demonstrations. [Visual Quality System (VQS)](docs/VQS_OPTIONAL.md), which checks and repairs Power BI report visuals, is an optional companion workflow — not a prerequisite, and not a gate on Word output.

<sub>Apache-2.0 · [License](LICENSE) · [Issues](https://github.com/analienx/pbidocumenter/issues) · [Pull requests](https://github.com/analienx/pbidocumenter/pulls)</sub>
