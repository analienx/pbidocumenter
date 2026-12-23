# Changelog

## 6.1.2 — 2026-12-23

- **Running without a path works for `pip` and `pipx` installs.** The command looked for `Reports` beside its own files, in `site-packages`, instead of in the working folder as documented. The working folder now comes first; the folder beside the executable is still used when the working folder has none.
- **The double-clicked Windows build keeps its window open.** The window closed the moment the run ended, taking the result, and any error, with it. It now waits for a key (at most five minutes, so an unattended run still ends). A run from a terminal, a script or the full-mode helper is unchanged, and the helper works when started from another folder.
- **Fabric Git folders are documented with their models.** Where `X.Report` lies beside `X.SemanticModel` without a `.pbip`, the report was documented without its tables, measures and relationships, and nothing said so. The report's own reference is now followed, only within the same folder; a reference that cannot be followed is reported; and a change in the model counts as a source change. When one `.pbip` folder holds several reports, the one the `.pbip` names is documented, not the first found, and the others are named.
- **The lineage diagram shows only links that exist.** A staging query was joined by an arrow to whichever table stood beside it, and the arrowheads pointed upstream. Links are now read from the Power Query code, through helper functions as well, and point from source to table. A query nothing uses has no arrow, and links that do not fit between neighbouring columns are listed below the figure. **Regenerate documents whose lineage figure anyone relies on, with `--force` when the source has not changed.**
- **Tables keep their column widths outside Word.** LibreOffice, Google Docs and previewers gave every column the same width, so the numbers beside technical observations filled half the page. Those numbers are also readable on yellow now.
- **Projects at different depths are all found.** A project directly in the folder used to hide the ones inside a grouping folder beside it.
- **One bad project no longer stops the rest** in the historical command and the executable: the others are documented, the failed ones are named at the end, and the exit code is that of the first failure. In `generate --json`, a batch that fails midway now lists the documents it had already written, as the reference always promised.
- **Clearer refusals.** The historical command prints the same `Next:` advice as the agent CLI and warns when the previous document is open in Word. Two projects with one name are refused with both paths, `--previous` together with `--fresh` is refused instead of ignoring one of them, `-o` must end in `.docx` in both commands, and an output folder that cannot be written says so. Skipped folders are listed by the agent CLI as well (`FOLDER_SKIPPED`, info).
- **`--no-overwrite` works on drives without hard links** (exFAT sticks, some network shares), where the finished document was discarded with an unexplained error. On Linux and macOS, documents and manifests get normal file permissions instead of being readable by their owner only.
- Copies named `... - Copy (2)` are recognised as the concise or full document they are.
- **CI builds the Windows zip and runs it** on every change, both by the executable and by the full-mode helper; before, only `--version` was tried, at release time. A release also requires its own changelog section.

## 6.1.1 — 2026-12-08

- **Documents written before continuity existed are told apart by their names.** 6.1.0 continued the document matching the mode being generated, but it read the mode from the embedded continuity data, which is exactly what an older document does not have. A first upgrade run therefore still stopped every project with `PREDECESSOR_AMBIGUOUS` when a concise and a full document shared a version. The generated file name is now read when the metadata cannot say (`..._full_v1.2`, `..._default`, and the `(2)` and `- Copy` names Windows and OneDrive leave behind), so a batch upgrades in one command and keeps what the owner wrote. Genuinely indistinguishable documents are still refused, and `--previous` and `--fresh` still override.

## 6.1.0 — 2026-12-08

- **Every project in the folder is documented.** A folder was treated as a single project as soon as it held any PBIP marker, so a loose `.Report` folder sitting beside ten project folders made the whole folder look like one project: one document was written for the container and the ten projects inside it were never seen. A folder is now one project only when it carries its own `.pbip` or is itself a `.Report`; otherwise the folders inside it are searched up to three levels deep, so `Reports/2026/Sales EMEA/Sales EMEA.pbip` is found. Both commands share one rule, folders that are not projects are reported as skipped, and the help text and documentation describe the expected layout.
- **A concise and a full document of the same version no longer stop the run.** `PREDECESSOR_AMBIGUOUS` was raised whenever both had been edited, which blocked every project in a batch and forced a per-project `--previous`. The run already knows its mode, so it continues the document of that mode; an edited copy still wins when the mode cannot tell two candidates apart, and genuinely divergent copies are still refused.
- **The historical command lists what needs review.** It printed `2 to review` and left the owner to find the two; it now prints the same numbered list of area and reason as the agent CLI, followed by what to do with the `[REVIEW: ...]` lines.
- **Windows download as a zip.** Releases carry `pbip-documenter-<version>-windows.zip` (executable, full-mode helper, a `Reports` folder and a README with the Unblock step), because browsers and mail gateways block a bare `.exe`. The raw executable is still attached.
- **Instructions.** The README and CLI reference show where project files go, how a folder is recognised as a project or as a folder of projects, and how to install `pipx` on Windows (`python -m pip install --user pipx`, then `python -m pipx ensurepath`).
- **Release gating.** A `v*` tag now publishes only when the tagged commit has a green CI run and the tag matches the package version; the release body carries the artifacts' SHA-256, and PyPI upload stays off behind the `PUBLISH_PYPI` repository variable.
- **The dormant AI path is gone.** Augmentation advertised a provider, endpoint, model, API key and prompt templates while its generation function always returned `None`. Generation was always the deterministic one; what remains is the confidence threshold that decides whether a Jira match is reported with a warning, read from `AUGMENTATION_SETTINGS.json`.

## 6.0.0 — 2026-12-08

- **Living documentation.** Regenerating a specification now carries the owner's Word content forward. Document owner, business owner, classification, CMDB ID, purpose, users, business scope, out of scope, assumptions, workspace, deployment path, refresh schedule/owner/gateway, access notes, references, support contacts, organisation-specific support scenarios and maintenance activities are inherited, including multi-paragraph text, lists, tables, hyperlinks and images. Release-specific fields (related change, testing evidence and release notes) are reset. Revision history is append-only, and an inherited field whose underlying source changed (pages, tables, data sources, connectivity, RLS roles) carries a visible `[REVIEW: ...]` line that stays until the owner deletes it. Continuity data is stored as a registered custom XML part inside the DOCX (hashes and identifiers only; no business text), so renamed or moved documents continue to work. The previous document is never modified. New options: `--previous`, `--fresh`, `--force`, `--document-version`; new `continuity` object in the JSON result and a stable set of `PREDECESSOR_*`, `VERSION_*`, `OUTPUT_EDITED` and `SOURCE_UNCHANGED` diagnostics.
- **Behavioural changes (breaking for scripts).** Default output names now include the document version (`<Project>_DesignSpecification_<mode>_v1.0.docx`) and a new version is written beside the previous one instead of replacing it. An unchanged source and settings report `SOURCE_UNCHANGED` and write nothing (use `--force`). An existing output that was edited in Word, or that was not generated by this version, is no longer silently replaced (`OUTPUT_EDITED`, exit 2): delete it, choose another `--output`, or continue from it with `--previous`. The document control table gained a `CMDB ID` row and section 1.3 split into generated coverage plus an owner-maintained `Business scope`.
- **Page header IDs.** The repeated page header now fills `Document ID` (the owner's document ID from the document control table, carried forward; the report's own identifier is shown separately as `Report ID`), `CMDB ID` (the owner's CMDB ID from the document control table, so it follows the carried-forward value) and `Revision` (the document version) instead of leaving the boxes empty and printing a fixed `Revision: 1.0`.
- **Real-Word release check.** `scripts/word_release_check/check.py` is the check used to verify continuity against Microsoft Word (every owner area filled several ways, version chains, renamed headings and labels, numbered-list restart, review-line deletion, byte-identical reruns). Opt-in and Windows only; not part of CI.
- **Renamed headings and labels.** Each owner area now carries a hidden bookmark after its heading or row label, which survived every retype tried in Word, so renaming or renumbering a heading or label no longer strands the owner's content. Lookup is anchor, then exact text, then text without numbering, case and trailing colon; never fuzzy, and anything not found is reported.
- **Terminal output.** The text output (without `--json`) is redesigned: a status badge per project (NEW, UPDATED v1.0 -> v1.1, UP TO DATE), the saved path, an aligned review list (area and reason, wrapped to the window), one "Next" instruction, and a footer with project counts, items to review and elapsed time. The double-click and `.bat` run shows a settings block (template, logo, mode, folder) and per-project progress. Colour appears only on an interactive terminal (`NO_COLOR` turns it off, `FORCE_COLOR=1` forces it on standard output); a pipe or file gets the same layout as plain text with no escape codes. A console whose code page cannot show the symbols gets ASCII. This also fixes a crash: the old block-letter banner raised `UnicodeEncodeError` on a cp1252 or cp437 stream, and any project name such a stream could not encode did the same; unencodable characters are now replaced. **Scripts that read the text output should switch to `--json`**, whose content is unchanged.
- **Header logo.** The default header now carries a neutral built-in mark instead of the "ORG logo" placeholder text, and `--logo` finally works: it was validated and fingerprinted but never placed in the document. The picture is scaled to fit the template's logo cell (about 1.85 x 0.48 in) without growing the header, on every page. A `logo.png` (or .jpg, .jpeg, .gif, .bmp, .tif, .tiff) saved in the working folder or its `Templates` folder is picked up automatically, so nothing has to be passed each time. Unusable logos (corrupt file, SVG, unsupported type) are refused before anything is written, with the file name in the message. A template that already carries its own logo is left alone unless a logo is supplied. Changing the logo writes a new version. `scripts/make_default_logo.py` regenerates the built-in mark.
- **Built-in Word template ships inside the package.** A `pip` or `pipx` install previously built documents from scratch, with no page header and therefore no logo or revision boxes, because the template lived only in the repository. It now ships as package data (`pbip_documenter/assets/`), and CI fails if an installed wheel loses it. Order is unchanged: `--template`, then the working folder or its `Templates` folder, then the built-in one. Tests are no longer shipped inside the wheel.
- **Continuity correctness (found in review).** A picture, table or link pasted beside an untouched suggestion is carried instead of dropped as if the area were still generated text. A source change is always reported, even while an earlier `[REVIEW: ...]` line is still open. An explicit `--output` naming a new file is honoured when the folder already holds an up-to-date document (it previously exited 0 having written nothing). Data-source fingerprints cover shared Power Query queries and the server or endpoint a connector points at, so moving between warehouses prompts a review; fingerprints record their own rule version, so upgrading does not flag every field at once. A renumbered `5. Revision history` keeps its earlier rows, a section added under a renamed heading is carried, and an initial document generated at an explicit version writes that version in its history. Nested numbered lists restart at every level, a Word comment marker no longer takes the owner's words with it, an SVG copy stored beside a picture no longer drops the paragraph, and script URLs are refused. Document discovery prefers the newest documents in a crowded folder, resolves two untouched copies of one version by the mode being generated, and sees a seven-character file open in Word. `source_sha256` now covers legacy `report.json`, `.bim` models and theme JSON, so the first run after upgrading writes one new version.
- **CLI and output fixes (found in review).** Options are checked before continuity planning, so an unusable `--logo` or `--template` is reported in its own terms; `--previous` is refused for a batch of projects; the historical command refuses the same templates and logos as the planner and gives every refusal a diagnostic code instead of a bare message. The review list stays inside a narrow window, a `logo.png` is found whatever its capitalisation and the output says where it came from, a section the owner added that repeats a contents heading no longer stops generation, a paragraph holding both text and a page break is no longer deleted with the layout, and plain (unstyled) headings keep their section numbers.
- **Continuity verified against real Word.** Documents opened and saved in Word no longer report false "edited" technical sections (Word's duplicate `mc:Fallback` text-box copies and re-flowed whitespace are ignored), and owner lists keep their bullets and nesting when carried forward (previously a list crashed generation).

- Premium agent CLI improvements: preview-only dry runs, deterministic multi-project --output-dir, atomic --no-overwrite publishing, opt-in SHA-256 DOCX/source manifests, source-change detection and actionable repair hints.
- Hardened validation of user-provided Word templates, logos and destination paths; added a formal JSON Schema and stronger Windows/Linux installed-wheel acceptance.
- Reworked the README and agent workflow around preview, generate and verify rather than feature lists alone.

- Introduced the agent-first CLI with `generate`, `validate`, `inspect` and `doctor`, versioned JSON results, stable exit codes, conservative source validation and fingerprinted inventories while retaining the historical command.
- Added an installed-wheel CLI acceptance matrix on GitHub-hosted Windows and Linux, plus updated CLI and AI-agent documentation.


- Product-wide hardening from the [2026-10-30 independent code review](docs/FULL_PRODUCT_CODE_REVIEW_2026-10-30.md): fail-closed malformed PBIR handling, output/template collision protection, atomic DOCX saves and omission of raw live connection strings from exportable summaries.
- Hardened optional Power BI/Jira pagination and bearer-token continuation trust, restricted SharePoint cache destinations and bounded browser-download stabilization by its configured deadline.
- Removed cross-document Word header/footer reference state, with focused security, privacy, malformed-source and failure-injection regressions.


- Hardened Word semantic-model diagrams: stable priority/cutoff ordering for relationships, stable equal-scored components and safe two-line truncation of unbroken table names.
- Removed module-level rendering monkeypatch from the before/after comparison tool; added an optional per-call layout builder.
- Added adversarial regression coverage (long/Unicode identifiers, relationship permutations, role extremes, duplicate edges, safe slots and renderer isolation). See [review findings](docs/SCHEMA_HARDENING_REVIEW.md).


- Refreshed the public Contoso Word/PDF downloads and every gallery screenshot from the new layout engine in successful main CI run 41021358575; updated authenticity hashes, generator provenance and README hero to match actual native Word output.


- Added deterministic graph-aware relationship positioning for native Word schema diagrams; reduced connector crossings and eliminated baseline node collisions in large simulated models while retaining a scored legacy fallback.
- Added 6-, 14-, 48- and 160-table simulation fixtures plus actual Contoso, geometry-quality tests, reproducible before/after DOCX and PDF/JPEG visual review artifacts for GitHub Actions.


- Made dynamically generated **native editable Word diagrams** (schema relationships, source lineage and PBIR-derived wireframes) a prominent product feature, distinct from screenshot previews.
- Documented the actual DrawingML shapes/connectors architecture and the saved-document snapshot boundary; strengthened installed-wheel CI to prevent regressions to static embedded diagram images.


- Refined GitHub landing experience: clearer value proposition, streamlined install flow, readable source-derived image excerpts, consistent editorial hierarchy and direct permanent example downloads.
- Added full/concise authentic Contoso Word files and a browsable PDF with file hashes, linked to the exact installed-wheel CI run.
- Expanded reproducible imagery and CI provenance guards to include hero art, cropped evidence, Word/PDF samples and the source PBIP tree.
- Reorganized the gallery around engineering questions and updated visual-evidence documentation.
- Removed an unverified PyPI installation path and broken version badge; documented supported GitHub-source installation instead.


- Rebuilt the public repository landing page around real, source-verified Contoso Word output rather than illustrative documentation mockups.
- Added a reproducible, provenance-hashed seven-image DOCX/PDF screenshot gallery, optimized social banner, agent-first runbook and architecture guide.
- Added hosted CI checks for gallery asset integrity, local Markdown image links and Contoso fixture freshness.
- Corrected stale public support links and default-branch guidance.

- Added optional agent-first `pbip-quality`: delegates Power BI quality and allowlisted candidate repairs to VQS, independently checks its sealed run status, and does not overwrite source PBIPs or change Word generation.
- Added negative evidence tests (invalid identity, missing engine, mismatched exit status, tampered chain, escaped candidate), preserving `blocked` as not verified.

- VQS-verified Contoso Retail project: layout fixes, light/dark theme
  switch, cross-page slicer consistency, Deep-dive insights page,
  example-manifest regression test.
- `scripts/ci_local.py`: local replica of the CI gates (pytest, ruff,
  mypy) for use when hosted CI is unavailable.
- GitHub Actions on current majors (checkout/setup-python/gh-release).
- Repository is public; hosted CI runs free.

## 5.13.0

- Public-release baseline: packaging, CI, sample PBIP, and contributor guides.
- Explicit dependency installation and CLI version reporting.
