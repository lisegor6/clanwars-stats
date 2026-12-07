# Dependency vulnerability audit

Audit date: 2026-10-01 (release20260930-r2). `scripts/verify.sh` runs separate runtime/dev lock scans and an installed-environment scan (including pip). The executed results are recorded in RELEASE_NOTES.md; they do not constitute an OS-image CVE scanner.

The production and test dependency sets are generated as hash-locked files (`requirements.lock`, `requirements-dev.lock`). The Python and PostgreSQL base images are pinned by digest. Build tooling is pinned separately in `build-tools.lock`.

Initial `pip-audit --local` found vulnerabilities only in the `pip 25.0.1` bundled with the pinned Python base image. No application dependency was reported. The image build now upgrades pip to `26.2.1` using an exact version and SHA-256 before installing either lockfile. The final audit must report `No known vulnerabilities found`; if a future scan differs, do not suppress it—refresh the lock deliberately and record the finding/fix here.

The package installer is build tooling and is not called by the bot at runtime, but it remains part of the image filesystem, so the finding was remediated rather than waived.
