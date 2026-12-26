# Downloadable, source-verified Contoso Word examples

[← Real output gallery](../EXAMPLES.md) · [← Product overview](../../README.md)

These are **actual PBIP Documenter outputs**, permanently included in this repository. **The relationship and PBIR wireframe diagrams are native editable Word shapes and connectors, not embedded picture files.** Contoso writes its rows in the queries themselves, so its documents say that there is no lineage to draw; a project with data sources gets lineage figures too. The input is the fictional [Contoso Retail PBIP project](../../examples/contoso-retail/), not a customer report.

| File | Why download it | Size |
| :-- | :-- | --: |
| [**Contoso-Retail-full.docx**](Contoso-Retail-full.docx) | Full editable Word technical specification | 126 KB |
| [**Contoso-Retail-concise.docx**](Contoso-Retail-concise.docx) | Shorter editable Word design specification | 110 KB |
| [**Contoso-Retail-full.pdf**](Contoso-Retail-full.pdf) | Browse the complete full output in GitHub without Word | 879 KB |

The files come from the same successful [GitHub-hosted generation and rendering run](https://github.com/analienx/pbidocumenter/actions/runs/51977914462) as the [screenshots](../EXAMPLES.md). Source commit: [`e880ae2`](https://github.com/analienx/pbidocumenter/commit/e880ae2b05f5877153d5fccb1f45ec5fb88b548a).

## Integrity checks

| File | SHA-256 |
| :-- | :-- |
| `Contoso-Retail-full.docx` | `1257caf1f3e7e2c4e375887303dcd5f7620fec3eb65bc178934e2bbc4470f229` |
| `Contoso-Retail-concise.docx` | `5359c7889d80abd250d79479f51b936e8e276f6fa47dceeabb572c959acd017c` |
| `Contoso-Retail-full.pdf` | `0896f16d30101513a08c205ac01d900c972c3b32354dba29970aa8d8ad09356c` |

CI checks that all committed files match the hashes in [the evidence manifest](../images/showcase-provenance.json), including the original render PDF. They must be updated together when the generator changes.

**Important:** The documents are samples, not reusable specifications for unrelated projects. Owner details and operational requirements need confirmation. LibreOffice PDF rendering does not guarantee exactly identical Microsoft Word pagination.

If the GitHub Actions artifacts have expired, these files remain available here.
