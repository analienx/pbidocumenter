# Downloadable, source-verified Contoso Word examples

[← Real output gallery](../EXAMPLES.md) · [← Product overview](../../README.md)

These are **actual PBIP Documenter outputs**, permanently included in this repository. **The relationship and PBIR wireframe diagrams are native editable Word shapes and connectors, not embedded picture files.** Contoso writes its rows in the queries themselves, so its documents say that there is no lineage to draw; a project with data sources gets lineage figures too. The input is the fictional [Contoso Retail PBIP project](../../examples/contoso-retail/), not a customer report.

| File | Why download it | Size |
| :-- | :-- | --: |
| [**Contoso-Retail-full.docx**](Contoso-Retail-full.docx) | Full editable Word technical specification | 117 KB |
| [**Contoso-Retail-concise.docx**](Contoso-Retail-concise.docx) | Shorter editable Word design specification | 107 KB |
| [**Contoso-Retail-full.pdf**](Contoso-Retail-full.pdf) | Browse the complete full output in GitHub without Word | 866 KB |

The files come from the same successful [GitHub-hosted generation and rendering run](https://github.com/analienx/pbidocumenter/actions/runs/51309558425) as the [screenshots](../EXAMPLES.md). Source commit: [`d065ea7`](https://github.com/analienx/pbidocumenter/commit/d065ea75737ff61ab327a6843c25cb5ebc1102cb).

## Integrity checks

| File | SHA-256 |
| :-- | :-- |
| `Contoso-Retail-full.docx` | `7fc84be6eee98404396971f5068734762d4bc88829adcb4a4eb34ec5e16dc06b` |
| `Contoso-Retail-concise.docx` | `5bede17d7154a4e9ba05ce59312c3dc4badecdf006aeaf799868dc069cb944be` |
| `Contoso-Retail-full.pdf` | `f6448da9265d93b27b6a58c4112e5fb5c773b3bf601ae950766bee738e2a6e64` |

CI checks that all committed files match the hashes in [the evidence manifest](../images/showcase-provenance.json), including the original render PDF. They must be updated together when the generator changes.

**Important:** The documents are samples, not reusable specifications for unrelated projects. Owner details and operational requirements need confirmation. LibreOffice PDF rendering does not guarantee exactly identical Microsoft Word pagination.

If the GitHub Actions artifacts have expired, these files remain available here.
