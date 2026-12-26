# Architecture & trust boundaries

[← Repository overview](../README.md) · [Use with an AI agent](AGENT_WORKFLOW.md) · [Source-verified output](EXAMPLES.md)

**Design intent:** convert local Power BI project metadata into an editable, source-grounded Word specification. Documentation is the product. Report repair, agent orchestration and tenant inventory are optional surrounding workflows, not dependencies of DOCX generation.

## Core path — small by design

```mermaid
flowchart TB
    subgraph Source["Input — read only"]
        A["Power BI Project (PBIP)"]
        B["Report definition<br/>(PBIR or report.json)"]
        C["Semantic model<br/>(TMDL or model.bim)"]
        A --- B
        A --- C
    end
    subgraph Engine["PBIP Documenter — local Python"]
        D["Extract + normalize<br/>copiloter.py"]
        E["CLI orchestration<br/>pbip_documenter/cli.py"]
        F["Specification assembly<br/>services/document_service.py"]
        G["Editable DrawingML diagrams<br/>and native Word components"]
        E --> D
        D --> F
        F --> G
    end
    B --> D
    C --> D
    G --> H["Editable .docx"]
    H -. "CI-only verification" .-> I["Rendered PDF + page images<br/>source-fidelity assertions"]
```

The diagram reflects concrete code paths in the current repository; it does not imply a cloud service, database or persistent agent platform.

## Component map

| Layer | Location | Why it exists |
| :--- | :--- | :--- |
| Entrypoint | [`bootstrap.py`](../pbip_documenter/bootstrap.py) | Keeps installed console startup thin |
| CLI / output selection | [`cli.py`](../pbip_documenter/cli.py) | Selects projects, default/full mode, template and destination |
| Source extraction | [`copiloter.py`](../copiloter.py) | Builds a normalized PBIP report/semantic-model summary |
| Model reader | [`tmdl.py`](../pbip_documenter/analysis/tmdl.py) | Reads TMDL by its published grammar into the shape of `model.bim`, so both formats take the same way from there |
| Report reader | [`pbir.py`](../pbip_documenter/analysis/pbir.py) | Brings the older `report.json` into the PBIR shape; finds field references anywhere and puts filters into words |
| Analysis | [`analysis/`](../pbip_documenter/analysis/) | Sources, DAX patterns, observations, diagrams and lineage helpers |
| Document assembly | [`document_service.py`](../pbip_documenter/services/document_service.py) | Coordinates narrative structure and source-derived sections |
| Word presentation | [`docx_render/`](../pbip_documenter/docx_render/) | Native Word styles, tables, navigation, pagination hints and wireframes |
| Acceptance | [`ci.yml`](../.github/workflows/ci.yml) | Validates installed CLI, generation and source-to-DOCX consistency |

## Native Word diagrams — not static images

**A core differentiator:** the diagrams are **constructed programmatically from actual PBIP metadata** and written as **grouped Word DrawingML objects**. [`diagrams.py`](../pbip_documenter/docx_render/diagrams.py) builds `wpg:wgp` groups containing `wps:wsp` shapes, text boxes and connector definitions. This differs fundamentally from generating a screenshot/PNG and inserting it into a Word page.

| Diagram | Source and dynamic generation | Word representation |
| :-- | :-- | :-- |
| **Semantic-model relationships** | [`schema.py`](../pbip_documenter/analysis/schema.py) selects connected tables and relationships, places each filtered table's star, then creates actual boxes and attached connectors | Native grouped DrawingML shapes and relationship lines |
| **End-to-end data lineage** | [`lineage.py`](../pbip_documenter/analysis/lineage.py) reads the Power Query code for which source or query feeds which staging query and table, and draws only those links; what would take more than three figures becomes a compact table | Native Word shapes, labels and connectors; a Word table for very large models |
| **Report-page wireframes** | [`wireframe.py`](../pbip_documenter/docx_render/wireframe.py) derives visual zones, types and proportional layouts from PBIR geometry | Native Word shapes and text, not a pasted page capture |

**Relationship figures:** [`analysis/schema.py`](../pbip_documenter/analysis/schema.py) draws an overview matrix and one star per filtered table. Each relationship is drawn once, in the star of its "from" table, with the filtering tables in a column on either side; lines of one side share a trunk, so they cannot cross or run through a box. Tables without a telling name get their kind from their side of the relationships. A figure holds 20 tables and a document 12 figures; anything beyond is counted below them and is always in the Relationships table. CI renders four invented models of 6 to 160 tables and Contoso with [`ci_relationship_figures.py`](../scripts/ci_relationship_figures.py).

**Editable means the diagram consists of Word drawing objects.** Users can modify their shapes/text/position in a compatible Word editor (some edits may require selecting or ungrouping objects). **Dynamic means regenerated when the generator is run again.** It does *not* mean live data interaction, automatic syncing from the PBIP after document creation, or a live Power BI dashboard.

The public [full Contoso DOCX](samples/Contoso-Retail-full.docx) currently contains **10 grouped diagrams, 117 native Word shape elements and 23 connector endpoint pairs**; its only embedded picture is the header logo. [Installed-wheel generation CI](../scripts/ci_docx_generation_smoke.py) checks diagram structures so this feature cannot quietly regress to flattened images.

The README's JPG/PNG illustrations are *previews made by PDF-rendering the Word document*. The **DOCX itself retains native shapes**. The wireframe conveys visual types and bindings, not live dataset values or pixel-identical report renders.

## Acceptance flow

```mermaid
flowchart LR
    A["GitHub CI source checkout"] --> B["Build and install wheel"]
    B --> C["Generate concise + full DOCX"]
    C --> D["Verify OOXML, headings,<br/>tables and links"]
    C --> E["Compare 13 tables / 55 measures /<br/>19 relationships / 5 pages / 54 visuals"]
    C --> F["Render via LibreOffice"]
    F --> G["Inspect page bounds + blank pages"]
    G --> H["PDF, JPG pages and JSON evidence"]
```

For the public fictional Contoso project, the [source-fidelity script](../scripts/ci_docx_render_acceptance.py) compares **exact inventory members** (not only counts) for tables, measures and relationships, plus report pages and visual totals. It also checks basic PDF rendering geometry. The [generation script](../scripts/ci_docx_generation_smoke.py) runs the **installed wheel**, not just a source-tree import.

### Checked on public projects

[`ci_public_projects.py`](../scripts/ci_public_projects.py) runs when the readers change. It reads the 86 openly licensed repositories in [`public_projects.txt`](../scripts/public_projects.txt), each at a fixed commit: 223 reports and 226 models.

- **Models** are also read by [Microsoft's own library](https://www.nuget.org/packages/Microsoft.AnalysisServices), and every table, column, measure, formula, relationship, role, partition and description must be the same. Microsoft's library rejects 6 of the 226 models; those must not stop the run.
- **Reports** have no such library. Their pages, visuals, positions, titles, filters and field references are compared with the raw files.
- **Documents** are generated in both modes for every project, and searched for the names, descriptions, filters and formulas that were read. The date tables that Power BI makes by itself ("Auto date/time") are only counted in the documents, so their columns and formulas are not searched for. One public report has lost a page file: there, the tool has to refuse.
- **Rare features**, such as KPIs or hidden columns, occur in very few public projects. An [invented project](../pbip_documenter/tests/data/everything/) has one of each, and must itself pass Microsoft's library and Microsoft's report schemas. So must the Contoso sample.

The files of these projects are only read during the check. Logs hold repository names, counts and types of difference, none of the content.

### What CI does not establish

- A successful DOCX render is **not** a Microsoft Word layout certification. Word pagination can differ from LibreOffice.
- Source parsing does not establish **business purpose, excluded capabilities, owner identity, tenant-level permissions or SLA** unless explicit trusted information is supplied.
- Layout wireframes are **not screenshots of Power BI Desktop**.
- These projects passing does not prove that every PBIP/PBIR version or custom visual is supported. What is not known is listed in the document by its type.

This keeps documentation claims proportionate to available evidence.

## Privacy and safe execution

- The primary path operates against **local PBIP files**; it does not rewrite the source. The default output goes under the user's working directory.
- User-supplied templates and logos are explicit options. Optional Power BI/Jira inventory data requires separately configured dependencies and credentials; see [inventory](INVENTORY.md).
- Public test data must be synthetic. Never upload customer PBIP sources, credentials, downloaded caches or generated client DOCX artifacts into the repository.
- [VQS](VQS_OPTIONAL.md) may inspect/repair reports when separately requested. Neither VQS nor Power BI Desktop is required for the Word generator.

## Generated-output documentation

The [gallery](EXAMPLES.md) is sourced from actual DOCX PDF rendering in [a CI run](https://github.com/analienx/pbidocumenter/actions/runs/51981642231). Each screenshot is mapped to its source Word file and original PDF page in [the provenance manifest](images/showcase-provenance.json). This prevents attractive but disconnected mock screenshots from becoming misleading documentation.

**Full product code review:** [2026-10-30 independent review and release-readiness gaps](FULL_PRODUCT_CODE_REVIEW_2026-10-30.md).
