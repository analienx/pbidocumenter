# Downloadable, source-verified Contoso Word examples

[← Real output gallery](../EXAMPLES.md) · [← Product overview](../../README.md)

These are **actual PBIP Documenter outputs**, permanently included in this repository. **The relationship and PBIR wireframe diagrams are native editable Word shapes and connectors, not embedded picture files.** Contoso writes its rows in the queries themselves, so its documents say that there is no lineage to draw; a project with data sources gets lineage figures too. The input is the fictional [Contoso Retail PBIP project](../../examples/contoso-retail/), not a customer report.

| File | Why download it | Size |
| :-- | :-- | --: |
| [**Contoso-Retail-full.docx**](Contoso-Retail-full.docx) | Full editable Word technical specification | 120 KB |
| [**Contoso-Retail-concise.docx**](Contoso-Retail-concise.docx) | Shorter editable Word design specification | 109 KB |
| [**Contoso-Retail-full.pdf**](Contoso-Retail-full.pdf) | Browse the complete full output in GitHub without Word | 856 KB |

The files come from the same successful [GitHub-hosted generation and rendering run](https://github.com/analienx/pbidocumenter/actions/runs/51326383932) as the [screenshots](../EXAMPLES.md). Source commit: [`c9eab76`](https://github.com/analienx/pbidocumenter/commit/c9eab76fa27d7fbe879494881b3e655dc6e49f74).

## Integrity checks

| File | SHA-256 |
| :-- | :-- |
| `Contoso-Retail-full.docx` | `7a982b7a050a52c237b454fe4541f73a0e32a407c7fce0debbd3a6b848944626` |
| `Contoso-Retail-concise.docx` | `1d85971465aa1bbd9bb010716051f1413213217ec90a5ba8bc12cc843a9e6446` |
| `Contoso-Retail-full.pdf` | `ed2f12964df6ebf6a8ce07bef14efe6b4cbcd55888a45fcaed227ef1e2b5a1ec` |

CI checks that all committed files match the hashes in [the evidence manifest](../images/showcase-provenance.json), including the original render PDF. They must be updated together when the generator changes.

**Important:** The documents are samples, not reusable specifications for unrelated projects. Owner details and operational requirements need confirmation. LibreOffice PDF rendering does not guarantee exactly identical Microsoft Word pagination.

If the GitHub Actions artifacts have expired, these files remain available here.
