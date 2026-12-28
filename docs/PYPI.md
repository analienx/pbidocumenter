# PBIP Documenter

**Point it at a Power BI project. Get a complete Word specification with diagrams you can edit.**

![Model relationships and a report page from a generated Word document](https://raw.githubusercontent.com/analienx/pbidocumenter/main/docs/images/hero-product.png)

```bash
pipx install pbip-documenter
pbip-documenter "/path/to/YourProject" --mode full
```

The Word file appears under `Exported Documents/`. Everything runs on your computer: your project is only read, nothing is uploaded, and neither Power BI Desktop nor a sign-in is needed.

[**See a full document (PDF)**](https://github.com/analienx/pbidocumenter/blob/main/docs/samples/Contoso-Retail-full.pdf) · [Open it in Word (.docx)](https://github.com/analienx/pbidocumenter/raw/main/docs/samples/Contoso-Retail-full.docx) · [Website](https://analienx.github.io/pbidocumenter/) · [Source code](https://github.com/analienx/pbidocumenter)

## What you get

- **The model:** tables and columns with their descriptions, and relationships and hierarchies drawn as native Word shapes.
- **The logic:** every measure with its description and DAX code, calculated columns, calculation groups and Power Query.
- **The report:** a wireframe of each page, with the fields, filters and sorting behind every visual.
- **Security:** which rows each role sees, and what is hidden from it.
- **Living documentation:** run it again after a change, and what you wrote in Word is carried into the next version.

![Measures in a generated Word document, each with its description above the DAX formula](https://raw.githubusercontent.com/analienx/pbidocumenter/main/docs/images/showcase/detail-measures.jpg)

It reads Power BI projects in the current format (PBIR and TMDL) and the older one (`report.json` and `model.bim`). A `.pbix` file has to be saved as a Power BI project first.

## Tested on real projects

Changes to the readers are checked on 223 reports and 226 models from 86 public repositories. What is read from the models is compared with Microsoft's own model reader, and the documents are searched for it. [How the check works](https://github.com/analienx/pbidocumenter/blob/main/docs/ARCHITECTURE.md#checked-on-public-projects)

## For scripts and AI agents

```bash
pbip-documenter generate "./MyReport" --mode full --strict --json
```

Results are versioned JSON with stable exit codes and SHA-256 hashes. [Agent workflow](https://github.com/analienx/pbidocumenter/blob/main/docs/AGENT_WORKFLOW.md) · [CLI reference](https://github.com/analienx/pbidocumenter/blob/main/docs/CLI.md)

**No Python?** There is a [Windows zip](https://github.com/analienx/pbidocumenter/releases/latest) that runs with a double-click.

Free and open source under Apache 2.0. Not a Microsoft product.
