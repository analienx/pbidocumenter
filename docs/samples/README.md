# Downloadable, source-verified Contoso Word examples

[← Real output gallery](../EXAMPLES.md) · [← Product overview](../../README.md)

These are **actual PBIP Documenter outputs**, permanently included in this repository. **The relationship and PBIR wireframe diagrams are native editable Word shapes and connectors, not embedded picture files.** Contoso writes its rows in the queries themselves, so its documents say that there is no lineage to draw; a project with data sources gets lineage figures too. The input is the fictional [Contoso Retail PBIP project](../../examples/contoso-retail/), not a customer report.

| File | Why download it | Size |
| :-- | :-- | --: |
| [**Contoso-Retail-full.docx**](Contoso-Retail-full.docx) | Full editable Word technical specification | 126 KB |
| [**Contoso-Retail-concise.docx**](Contoso-Retail-concise.docx) | Shorter editable Word design specification | 110 KB |
| [**Contoso-Retail-full.pdf**](Contoso-Retail-full.pdf) | Browse the complete full output in GitHub without Word | 879 KB |

The files come from the same successful [GitHub-hosted generation and rendering run](https://github.com/analienx/pbidocumenter/actions/runs/51977551714) as the [screenshots](../EXAMPLES.md). Source commit: [`58450bf`](https://github.com/analienx/pbidocumenter/commit/58450bf6f87f2405c5dae27fe17effb4e93bc21d).

## Integrity checks

| File | SHA-256 |
| :-- | :-- |
| `Contoso-Retail-full.docx` | `b52b3aa983836849da7cb0c7d768e2260f4efdd471ec3c19c32f9fca01250e92` |
| `Contoso-Retail-concise.docx` | `ce3b03c20d67c5fea2619da4d808909b53659cafc199e47a8c766a83c172b28c` |
| `Contoso-Retail-full.pdf` | `36dc7738c052945d9ddaa1893f6bc5c232e9de66ed0cbcda485689d6d9916d06` |

CI checks that all committed files match the hashes in [the evidence manifest](../images/showcase-provenance.json), including the original render PDF. They must be updated together when the generator changes.

**Important:** The documents are samples, not reusable specifications for unrelated projects. Owner details and operational requirements need confirmation. LibreOffice PDF rendering does not guarantee exactly identical Microsoft Word pagination.

If the GitHub Actions artifacts have expired, these files remain available here.
