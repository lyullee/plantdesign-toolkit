# Public release record and next-release procedure

## Confirmed 0.11.0 publication

- Source: https://github.com/lyullee/plantdesign-toolkit
- Reviewed release/tag: https://github.com/lyullee/plantdesign-toolkit/releases/tag/v0.11.0
- Release code commit: `02fefb436923172464cdbff608259b84549e8753`
- PyPI: https://pypi.org/project/plantdesign-toolkit/0.11.0/
- Zenodo version DOI: https://doi.org/10.5281/zenodo.23954849
- Zenodo record: https://zenodo.org/records/23954849
- Four-environment verified CI: https://github.com/lyullee/plantdesign-toolkit/actions/runs/41858239178
- Successful restricted publishing workflow: https://github.com/lyullee/plantdesign-toolkit/actions/runs/41858771300

Published on 2026-11-05 in Asia/Seoul. GitHub marks this research-alpha release as a prerelease; the package version is 0.11.0. The release source ZIP and SOURCE_SHA256SUMS were uploaded to both GitHub and Zenodo. The public Zenodo file MD5 was checked against the exact local source archive. PyPI's published wheel and source archive were downloaded, their SHA-256 values verified against PyPI metadata, and those same files were attached to the GitHub release with DISTRIBUTION_SHA256SUMS. Local preview-build hashes can differ from CI-built artifact hashes; use the published checksums for a downloaded release.

A fresh venv installed `plantdesign-toolkit==0.11.0` from the actual public PyPI index with no runtime dependencies. Source-path-isolated execution verified all 67 methods, input/output discovery and the explicit JSON depth guard. Software acceptance passed 364 tests on each of Windows/Python 3.11, Windows/Python 3.12, Ubuntu/Python 3.11 and Ubuntu/Python 3.12. Native/physical evidence is separately identified in VERIFICATION.md.

After publication, citation/backlink metadata and the source-staging helper can advance on `main` without changing the archived release. Compare the tag/commit when reproducing an artifact. The staging helper excludes its generated manifest from its own hash map, avoiding a self-referential checksum when staging from a public clone. No engineering equation was changed by this documentation/build-tool follow-up.

## Publishing configuration

PyPI uses a scoped OIDC trusted publisher: GitHub owner `lyullee`, repository `plantdesign-toolkit`, workflow `.github/workflows/release.yml`, environment `pypi`. No long-lived PyPI API token is stored in the repository. The build job runs acceptance, the public source audit, wheel/sdist build and strict metadata checks before the publish job receives its short-lived identity token. Action implementations are pinned by commit.

Zenodo 0.11.0 was a manual, reviewed software-record upload of the release source ZIP and checksum, not a connected GitHub-account integration. Future GitHub releases therefore do not automatically create a new Zenodo version. This distinction is important for a future maintainer.

## Next release

1. Work from a clean public clone. Keep original references, customer data and engine installs outside the tracked tree. Use a separate writable DB and preserve existing records.
2. Change the package/version deliberately, update registered models/contracts/examples as needed, regenerate README and scope documentation, and document assumptions/remaining scope. Never replace an already published PyPI artifact under the same version.
3. Run the six-phase acceptance, relevant independent physics/native checks and clean installed-package verification. Record a fresh label and exact commit. Preserve a failed acceptance when fixing a defect.
4. Stage source with the allowlist into a new directory, run its audit, inspect Git files plus wheel/sdist/source ZIP, and preserve byte-exact model hashes. Original books/extracts, DBs and external engines remain excluded. Optional original-reference overlap screening is local only.
5. Push and require the full CI matrix to pass. Create a new tag/release only from the reviewed commit. `release.yml` performs the PyPI publication; inspect its actual conclusion and public package metadata, then install the public package in an isolated environment.
6. In Zenodo, use **New version** on the existing record rather than creating unrelated copies or replacing published files. Upload the new source archive/checksum, update version/model/verification metadata, review license, publish and confirm the new DOI and file hash.
7. Add confirmed version DOI/backlinks to citation and release documentation. Download the actual published distributions and verify metadata hashes before attaching them elsewhere. Keep source-archive checksums distinct from wheel/sdist checksums.
