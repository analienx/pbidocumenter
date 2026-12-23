# Downloadable, source-verified Contoso Word examples

[← Real output gallery](../EXAMPLES.md) · [← Product overview](../../README.md)

These are **actual PBIP Documenter outputs**, permanently included in this repository. **The relationship and PBIR wireframe diagrams are native editable Word shapes and connectors, not embedded picture files.** Contoso writes its rows in the queries themselves, so its documents say that there is no lineage to draw; a project with data sources gets lineage figures too. The input is the fictional [Contoso Retail PBIP project](../../examples/contoso-retail/), not a customer report.

| File | Why download it | Size |
| :-- | :-- | --: |
| [**Contoso-Retail-full.docx**](Contoso-Retail-full.docx) | Full editable Word technical specification | 117 KB |
| [**Contoso-Retail-concise.docx**](Contoso-Retail-concise.docx) | Shorter editable Word design specification | 107 KB |
| [**Contoso-Retail-full.pdf**](Contoso-Retail-full.pdf) | Browse the complete full output in GitHub without Word | 866 KB |

The files come from the same successful [GitHub-hosted generation and rendering run](https://github.com/analienx/pbidocumenter/actions/runs/51312886884) as the [screenshots](../EXAMPLES.md). Source commit: [`e603ec5`](https://github.com/analienx/pbidocumenter/commit/e603ec5349cb2629b5067cc90e77a4dd80bbf2a1).

## Integrity checks

| File | SHA-256 |
| :-- | :-- |
| `Contoso-Retail-full.docx` | `ccd48591d13564fdd1bbad920708aed94dd19556a3145ee9954352250d37b419` |
| `Contoso-Retail-concise.docx` | `22775bf07474939e70e9c6f8675ff0b70a99fd176c2008dc955a0536465da908` |
| `Contoso-Retail-full.pdf` | `3febb538b6c67e2994da1a25208fa1893bf51976c76a7f1770dfd0808b27c501` |

CI checks that all committed files match the hashes in [the evidence manifest](../images/showcase-provenance.json), including the original render PDF. They must be updated together when the generator changes.

**Important:** The documents are samples, not reusable specifications for unrelated projects. Owner details and operational requirements need confirmation. LibreOffice PDF rendering does not guarantee exactly identical Microsoft Word pagination.

If the GitHub Actions artifacts have expired, these files remain available here.
