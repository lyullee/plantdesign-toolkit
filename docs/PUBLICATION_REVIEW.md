# Public-source and copyright-boundary review

## Release boundary

The source repository is staged by `tools/prepare_public_release.py` from an explicit file/directory allowlist. The private workspace root is never recursively uploaded. Allowed content consists of project Python/SQL/JSON, original documentation, fabricated examples, tests, model source and required notices, reviewable release workflows, and only the three bibliographic scope files under analysis/.

Excluded content: original PDFs; private extracted review text; textbook scans/figures/tables; the installed external DWSIM distribution; session/user DBs; raw output reports with local paths; old private UI history; virtual environments; credentials and token files. `.gitignore` and `MANIFEST.in` reinforce these exclusions but do not replace the staging allowlist and actual artifact inspection.

## Language and attribution

Explanatory code comments/docs are independently written descriptions of the implemented equations, numerical algorithms, parameters and operating limits. Bibliography titles, established model names, equations and required open-source licenses are retained to identify the work and meet attribution obligations. The public distribution is GPL-3.0-only, including DWSIM-derived model source with explicit changes/provenance. The external engine is installed separately.

It is not appropriate to delete mandatory GPL/third-party notice sentences to satisfy a literal "remove duplicates" request. Original-source prose, figures and tables are excluded; license notices are deliberately preserved. No statement in this review guarantees legal clearance or experimental originality.

## Reproducible audits

`python tools/audit_public_release.py --source PUBLIC_TREE` rejects files outside the allowlist, private user paths, obvious credential patterns and missing core public documentation. This is a targeted source-boundary audit, not an exhaustive secret detector.

For locally held references, optional `tools/audit_reference_text.py` screens normalized English 12-word windows against the reviewed public text. It excludes mandatory license text, GPL model data and reference-title windows. Its result contains only source hashes, page/file identifiers and match counts, never original extracted text. Local PDF reading needs `pypdf`; the original PDFs and extracted text must not be uploaded with the report. A match requires review, not automatic deletion of mathematical terminology or attribution. A zero-match result is a bounded lexical check, not legal advice, a full sentence/translation/plagiarism analysis or a visual figure/table comparison.

Before tagging, inspect the staged Git file list, built wheel, source archive and the Zenodo upload ZIP. Keep checksum manifests. Confirm package metadata, license files, README model contracts, DOI/publication state and verification evidence. Publish a specific reviewed version; keep any later corrective publication as a new traceable version rather than replacing historical results.

## Observed release-candidate results

The reviewed candidate passed the public-source boundary audit after clearing two nonphysical XML FilePath fields and correcting a scanner self-match. The 12-word local PDF overlap screen reported zero nonbibliographic matches across 2442 source pages. Sanitized evidence is in docs/verification/reference_overlap.json and source_boundary_candidate.json. Current model files were separately re-solved in the native acceptance. The lexical result applies to the recorded candidate and its stated exclusions; subsequent changes are also reviewed by file-level release manifests and CI.
