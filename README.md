<p align="center">
  <img src="docs/images/hero-product.png" alt="PBIP Documenter — semantic-model relationships and report-page wireframes taken from real generated Word documents" width="100%">
</p>

<h1 align="center">PBIP Documenter</h1>

<p align="center"><strong>Point it at a Power BI project. Get a complete Word specification with diagrams you can edit.</strong></p>

<p align="center">
  An open-source <strong>Power BI documentation generator</strong> for <strong>PBIP, PBIR and TMDL</strong> projects: the semantic model, DAX measures, Power Query lineage and report visuals become an editable <strong>Microsoft Word</strong> design specification, run from the command line or by an <strong>AI coding agent</strong>.
</p>
<p align="center">
  <a href="https://github.com/analienx/pbidocumenter/releases/latest"><img alt="Latest release" src="https://img.shields.io/github/v/release/analienx/pbidocumenter?label=release&color=1F4099"></a>
  <a href="https://pypi.org/project/pbip-documenter/"><img alt="PyPI" src="https://img.shields.io/pypi/v/pbip-documenter?label=pypi&color=1F4099"></a>
  <a href="https://github.com/analienx/pbidocumenter/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/analienx/pbidocumenter/actions/workflows/ci.yml/badge.svg"></a>
  <img alt="Python 3.10 or newer" src="https://img.shields.io/badge/python-3.10%2B-304C70">
  <a href="LICENSE"><img alt="Apache-2.0 license" src="https://img.shields.io/badge/license-Apache--2.0-304C70"></a>
</p>
<p align="center">
  <a href="#try-it-in-two-commands">Get started</a> &nbsp;·&nbsp;
  <a href="docs/samples/Contoso-Retail-full.pdf">See a full document</a> &nbsp;·&nbsp;
  <a href="docs/AGENT_WORKFLOW.md">Use with an AI agent</a> &nbsp;·&nbsp;
  <a href="docs/CLI.md">CLI reference</a> &nbsp;·&nbsp;
  <a href="https://analienx.github.io/pbidocumenter/">Website</a>
</p>

---

## Try it in two commands

```bash
pipx install pbip-documenter
pbip-documenter "/path/to/YourProject" --mode full
```

The Word file appears under `Exported Documents/` in your working folder. Leave out `--mode full` for a shorter document. Nothing is uploaded, your project is only read, and Power BI Desktop is not needed.

**No Python on the machine?** Download the Windows zip from the [latest release](https://github.com/analienx/pbidocumenter/releases/latest), right-click it, choose Properties, tick **Unblock**, and extract it. Put your PBIP project folder into `Reports` and double-click `pbip_documenter.exe`. The build is not code-signed, so Windows will say the publisher is unknown.

<details>
<summary><strong>No <code>pipx</code>, several projects, or a Fabric Git folder?</strong></summary>

<br>

**Without `pipx`:** `python -m pip install --user pipx`, then `python -m pipx ensurepath`, and reopen the terminal. Plain `pip install pbip-documenter` works too.

**The newest code before its release:** `pipx install "git+https://github.com/analienx/pbidocumenter.git@main"`. To update later: `pipx upgrade pbip-documenter`.

**Several projects:** keep them in a `Reports` folder and run the command with no path at all.

```text
Reports/                      <- the default location, beside where you run the command
  Contoso Retail/             <- one project
    Contoso Retail.pbip
    Contoso Retail.Report/
    Contoso Retail.SemanticModel/
  Sales EMEA/                 <- another project
Exported Documents/           <- created for you; one folder of Word files per project
```

A folder is treated as **one project** when it holds its own `.pbip` (or is itself a `.Report`). Otherwise the folders inside it are searched, up to three levels deep, and every project found is documented. Folders that are not projects are listed as skipped, and a folder whose name starts with a dot is not searched.

**Fabric Git folder:** `X.Report` beside `X.SemanticModel` without a `.pbip` works too. Each report is documented together with the model it references.

**The sample:** clone this repository and use `examples/contoso-retail` as the project path. It is in the Git checkout, not installed by `pipx`.

</details>

> The [package on PyPI](https://pypi.org/project/pbip-documenter/) is the same file as in the GitHub release, where every file is listed with its SHA-256.

## Explore an actual generated document

Look before you install. These files were generated from the fictional **Contoso Retail** project in this repository.

| Read it here | Open it in Word |
| :-- | :-- |
| **[Full 26-page specification (PDF)](docs/samples/Contoso-Retail-full.pdf)** | **[Full specification (.docx)](docs/samples/Contoso-Retail-full.docx)** |
| [Gallery of full-page screenshots](docs/EXAMPLES.md) | [Concise 16-page specification (.docx)](docs/samples/Contoso-Retail-concise.docx) |

### Every relationship, drawn once

[![Two relationship figures from the generated Word document: each fact table in the middle, the tables that filter it on either side, with the joined columns](docs/images/showcase/detail-lineage.jpg)](docs/images/showcase/model-lineage.jpg)

### Every report page, with the fields behind each visual

[![Report-page wireframe from the generated Word document: slicer, cards and charts, each with the field or measure it shows](docs/images/showcase/detail-wireframe.jpg)](docs/images/showcase/report-wireframe.jpg)

### Every measure, with its description above the formula

[![Measures from the generated Word document, each with its table, name, format, description and DAX formula](docs/images/showcase/detail-measures.jpg)](docs/images/showcase/dax-measures.jpg)

The description comes from your Power BI model. Measures without one are listed, so you can see what is missing. The short document shows the descriptions in its measure list.

### Hierarchies, calculated columns and calculation groups

[![Hierarchy drawn level by level in the generated Word document, followed by a calculated column and a calculation group with their descriptions and DAX](docs/images/showcase/detail-hierarchy.jpg)](docs/images/showcase/hierarchies.jpg)

### What each security role sees, and what is hidden from it

[![Data security in the generated Word document: a role, the rows it is limited to, the column hidden from it, and the filter formula](docs/images/showcase/detail-security.jpg)](docs/images/showcase/technical-observations.jpg)

The images above are previews. In the Word file the diagrams are **native shapes and connectors, not pictures**: you can move a box, change its text or restyle it. The Contoso document holds 10 grouped diagrams, 117 native shape elements, 23 connector endpoint pairs and no diagram stored as a picture. [How the diagrams are built](docs/ARCHITECTURE.md#native-word-diagrams--not-static-images).

<sub>CI compares this document with its source: 13 tables · 55 measures · 19 relationships · 5 pages · 54 visuals. [Evidence](docs/EXAMPLES.md#verified-against-the-original-pbip) · [Checksums](docs/samples/README.md)</sub>

## What you get

| In the document | What it covers |
| :-- | :-- |
| **Model relationships** | An overview of which table filters which, then a figure per filtered table with the joined columns. |
| **Data lineage** | Which source and staging query feeds each table, read from the Power Query code, and how many report pages use the table. |
| **Model details** | Tables and columns with their descriptions and settings, and hierarchies drawn level by level. |
| **DAX and Power Query** | Every measure with its description, and every query, calculated column, calculation group and DAX function, with the full code in full mode. |
| **Security** | Which rows each role sees, and which tables and columns are hidden from it. |
| **Report pages** | A wireframe of each page, with visuals and their fields, filters in plain words, hidden items, report measures, bookmarks and navigation. |
| **Technical observations** | Warnings and review opportunities, grouped for maintenance and handover. |
| **Living documentation** | Your own text is carried into the next version. |
| **Your branding** | Your logo in the page header, and your own Word template if you have one. |

What the project files cannot tell, such as owners, scope, classification and refresh agreements, is **marked for you to confirm, never invented**.

## Run it again after every change

Run the same command when the model or report changes. The technical sections are rebuilt, and **what you wrote in Word comes along**: owners, purpose, scope, refresh schedule and support details. Where the source behind your text has changed, a `[REVIEW: ...]` line tells you to check it.

The previous document is never modified, and a document you edited is never overwritten. [How living documentation works](docs/CLI.md#living-documentation-version-continuity).

**Your own logo:** save a `logo.png` in the folder you run from, or pass `--logo mark.png`. Until then, documents show a small placeholder logo of MyCorp, an invented company. `--template` takes your own Word template.

## Built for developers and AI agents

Preview, generate and verify from a script, a pipeline or an AI coding agent with terminal access:

```bash
# What is in this project?
pbip-documenter inspect "./MyReport" --details --json

# What would be written, and where?
pbip-documenter generate "./MyReport" --mode full --strict --dry-run --json

# Write it, with a manifest of source and output hashes
pbip-documenter generate "./MyReport" --mode full --strict --manifest --json
```

Results are versioned JSON with diagnostics, hints, paths and SHA-256 hashes, and the exit codes are stable. No agent-specific account or service connection is needed. Give your agent a prompt like this:

```text
Generate a full PBIP Documenter specification for this project.
Keep the source read-only. Verify the DOCX output and source inventories.
Flag assumptions and missing owner details; do not invent requirements.
Return the exact document path and any limitations.
```

[Complete agent workflow](docs/AGENT_WORKFLOW.md) · [CLI reference](docs/CLI.md) · [JSON contract](schemas/cli-result-v1.schema.json)

## How it works

```mermaid
flowchart LR
    A["PBIP / PBIR / TMDL"] --> B["Source extraction"]
    B --> C["Model and report inventory"]
    C --> D["Native DrawingML diagrams<br/>and Word renderer"]
    D --> E["Editable DOCX<br/>model / lineage / wireframes"]
```

Generation is **local and read-only**. Each document is a snapshot of the source, not a live connection to Power BI.

**Checked on real projects:** each change of the readers is tested on 223 reports and 226 models from 86 public repositories. What is read from the models is compared with [Microsoft's own model reader](https://learn.microsoft.com/analysis-services/tom/introduction-to-the-tabular-object-model-tom-in-analysis-services-amo), and the documents are searched for it. [How the check works](docs/ARCHITECTURE.md#checked-on-public-projects).

**Known limits:** a feature this version does not know is listed by its type under Technical observations, not described. CI checks page layout with LibreOffice, so page breaks in Microsoft Word can differ. [Architecture, trust boundaries and acceptance](docs/ARCHITECTURE.md).

## Frequently asked questions

**How do I document a Power BI report in Word?** Save the report as a PBIP project, then run `pbip-documenter "<project folder>" --mode full`. You get a Word design specification with the semantic model, relationships, DAX measures, Power Query lineage and page-by-page report wireframes.

**Which project formats does it read?** Power BI projects in the current format (PBIR and TMDL) and in the older one (`report.json` and `model.bim`).

**Can it document a `.pbix` file?** Not directly: it reads project folders, not the packed binary. In Power BI Desktop use *File → Save as → Power BI project (`.pbip`)* to produce a project folder, then point the tool at that folder. Older Desktop versions need that save option switched on in preview features first.

**Does it need Power BI Desktop, a Fabric capacity or a tenant connection?** No. It reads the local files only, with no sign-in. The optional [inventory enrichment](docs/INVENTORY.md) can add Power BI Service and Jira context if you want it.

**Can an AI agent generate and verify the documentation?** Yes. The JSON result has diagnostics, source hashes and output hashes, so an agent can plan, generate and then verify the document against the source. See the [AI-agent runbook](docs/AGENT_WORKFLOW.md).

**What happens to the text I wrote in last month's document?** It is carried into the next version, and your previous file is never touched. See [Living documentation](docs/CLI.md#living-documentation-version-continuity).

**What is VQS, and do I need it?** [Visual Quality System](https://github.com/analienx/visual-quality-system) is a separate public project that checks and repairs **Power BI report visuals and layout quality**. PBIP Documenter documents a report; VQS improves it. Neither requires the other: [how to combine them](docs/VQS_OPTIONAL.md).

## Go further

| Using the tool | Understanding or contributing |
| :-- | :-- |
| [Real Word output gallery](docs/EXAMPLES.md) | [Architecture and components](docs/ARCHITECTURE.md) |
| [AI-agent runbook](docs/AGENT_WORKFLOW.md) | [Contributing](CONTRIBUTING.md) |
| [CLI reference](docs/CLI.md) | [Changelog](CHANGELOG.md) |
| [Optional inventory enrichment](docs/INVENTORY.md) | [Security](SECURITY.md) and [support](SUPPORT.md) |

**Contributing?** Never commit customer projects, credentials, caches or generated client documents. Use the fictional sample for demonstrations.

<sub>[Apache-2.0](LICENSE) · [Issues](https://github.com/analienx/pbidocumenter/issues) · [Pull requests](https://github.com/analienx/pbidocumenter/pulls)</sub>
