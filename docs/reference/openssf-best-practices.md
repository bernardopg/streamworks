# OpenSSF Best Practices

Respostas do projeto aos 67 critérios do nível *passing* do
[OpenSSF Best Practices Badge](https://www.bestpractices.dev/), com a evidência
de cada uma. As justificativas estão em inglês porque é o idioma do
formulário.

A fonte é [`.bestpractices.json`](../../.bestpractices.json), na raiz do
repositório: o site lê esse arquivo e propõe as respostas no formulário. Ao
mudar uma prática, atualize o arquivo e a tabela abaixo;
`tests/test_ci_workflows.py` reprova se os dois divergirem.

Projeto no site: [nº 17369](https://www.bestpractices.dev/projects/17369),
cadastrado em 2026-12-01, com o nível *passing* em 100%. O selo está no README:

```markdown
[![OpenSSF Best Practices](https://www.bestpractices.dev/projects/17369/badge)](https://www.bestpractices.dev/projects/17369)
```

## Como atualizar as respostas

1. Altere `.bestpractices.json` e a tabela abaixo no mesmo commit.
2. Entre em <https://www.bestpractices.dev/projects/17369/passing/edit> com a
   conta do GitHub dona do repositório.
3. Clique em **Save (and continue) 🤖**: o site relê o `.bestpractices.json`
   do `main` e destaca as respostas propostas. Confira e salve.

O link de *automation proposals* (`python tools/openssf_answers.py --url`) só
serve para poucas respostas por vez: com as 67 justificativas a URL passa de
14 kB e o site responde 414. No cadastro inicial, o formulário foi preenchido
de uma vez a partir do JSON.

## Respostas

| Critério | Resposta | Justificativa |
| --- | --- | --- |
| `description_good` | Met | The README opens with what the software does: it merges streaming playlists, validates every channel and delivers only the working ones to desktop, web, Android and external players. https://github.com/bernardopg/streamworks#readme |
| `interact` | Met | The README links to releases (obtain), issues and Discussions (feedback and bug reports) and CONTRIBUTING.md (contribute). https://github.com/bernardopg/streamworks#readme |
| `contribution` | Met | CONTRIBUTING.md explains the process: issue first for relevant changes, short branch or fork, pull request, required CI check. https://github.com/bernardopg/streamworks/blob/main/CONTRIBUTING.md |
| `contribution_requirements` | Met | CONTRIBUTING.md states the requirements: Conventional Commits, signed commits on main, local checks (ruff, mypy, pytest with coverage, ESLint, TypeScript, Gradle lint) and tests for new functionality. https://github.com/bernardopg/streamworks/blob/main/CONTRIBUTING.md |
| `floss_license` | Met | MIT license. https://github.com/bernardopg/streamworks/blob/main/LICENSE |
| `floss_license_osi` | Met | MIT is OSI-approved. |
| `license_location` | Met | https://github.com/bernardopg/streamworks/blob/main/LICENSE |
| `documentation_basics` | Met | Installation and usage are documented in the README and under docs/ (platforms, configuration, operations). https://github.com/bernardopg/streamworks/blob/main/docs/README.md |
| `documentation_interface` | Met | The CLI is documented command by command, and the HTTP catalog contract and configuration keys have their own references. https://github.com/bernardopg/streamworks/blob/main/docs/reference/commands.md https://github.com/bernardopg/streamworks/blob/main/docs/reference/catalog-contracts.md https://github.com/bernardopg/streamworks/blob/main/docs/reference/configuration.md |
| `sites_https` | Met | Project site, repository and downloads are all on github.com over HTTPS. |
| `discussion` | Met | GitHub Issues and GitHub Discussions are searchable, addressable by URL and open to anyone. https://github.com/bernardopg/streamworks/discussions |
| `english` | Met | Documentation is written in Brazilian Portuguese, and the maintainer accepts and answers issues, discussions and pull requests in English, as stated in CONTRIBUTING.md. https://github.com/bernardopg/streamworks/blob/main/CONTRIBUTING.md |
| `maintained` | Met | Actively maintained: frequent commits and releases (v1.21.0 on 2026-12-06). https://github.com/bernardopg/streamworks/commits/main |
| `repo_public` | Met | https://github.com/bernardopg/streamworks |
| `repo_track` | Met | Git tracks every change, author and date. |
| `repo_interim` | Met | All work lands on main through pull requests between releases; interim versions are public. |
| `repo_distributed` | Met | Git, a distributed version control system. |
| `version_unique` | Met | Each release has a unique vX.Y.Z tag; tools/check_release_metadata.py keeps eight manifests on the same version. https://github.com/bernardopg/streamworks/releases |
| `version_semver` | Met | Semantic Versioning, stated in the changelog. https://github.com/bernardopg/streamworks/blob/main/CHANGELOG.md |
| `version_tags` | Met | Releases are git tags (v1.21.0), protected by a ruleset against deletion and rewriting. https://github.com/bernardopg/streamworks/tags |
| `release_notes` | Met | CHANGELOG.md follows Keep a Changelog, with human-readable entries per release; GitHub Releases reproduce them. https://github.com/bernardopg/streamworks/blob/main/CHANGELOG.md |
| `release_notes_vulns` | Met | The changelog has a 'Segurança' section per release that names the advisory fixed (for example GHSA-25mm-r35j-6hgm in tar and GHSA-ghv9-86vm in cross-spawn). https://github.com/bernardopg/streamworks/blob/main/CHANGELOG.md |
| `report_process` | Met | Bug reports go to GitHub Issues with a template; described in CONTRIBUTING.md. https://github.com/bernardopg/streamworks/issues/new/choose |
| `report_tracker` | Met | https://github.com/bernardopg/streamworks/issues |
| `report_responses` | Met | Single-maintainer project; reports received so far were acknowledged. No bug report from the last 12 months is left without a response. |
| `enhancement_responses` | Met | Enhancement requests are answered in the issue tracker; there is a feature template. |
| `report_archive` | Met | https://github.com/bernardopg/streamworks/issues?q=is%3Aissue |
| `vulnerability_report_process` | Met | https://github.com/bernardopg/streamworks/blob/main/SECURITY.md |
| `vulnerability_report_private` | Met | GitHub private vulnerability reporting is enabled and SECURITY.md points to it, with an e-mail fallback. https://github.com/bernardopg/streamworks/security/advisories/new |
| `vulnerability_report_response` | Met | SECURITY.md commits to acknowledging within five business days. No vulnerability report was received in the last 6 months. |
| `build` | Met | Python package via pyproject.toml (pip install -e .), Hub via npm/Bun scripts (npm run build) and Android via the Gradle wrapper (./gradlew assembleDebug). |
| `build_common_tools` | Met | setuptools/pip, npm scripts with Vite and electron-builder, and Gradle. |
| `build_floss_tools` | Met | Python, Node.js, Bun, Vite, Electron, electron-builder, Gradle and the Kotlin compiler are all FLOSS. |
| `test` | Met | pytest (2,400+ tests), Vitest and Playwright for the Hub, JUnit and instrumented tests for Android. How to run them is in CONTRIBUTING.md. https://github.com/bernardopg/streamworks/blob/main/CONTRIBUTING.md |
| `test_invocation` | Met | Standard commands: pytest, npm run test:coverage, npm run test:e2e and ./gradlew testDebugUnitTest. |
| `test_most` | Met | The gate enforces at least 93% combined statement and branch coverage on the Python code (currently about 96.6%); the Hub reports coverage with Vitest. https://github.com/bernardopg/streamworks/blob/main/docs/ci-cd-release.md |
| `test_continuous_integration` | Met | GitHub Actions runs the whole suite on every pull request and push to main; the aggregate 'CI ok' check is required. https://github.com/bernardopg/streamworks/actions/workflows/ci.yml |
| `test_policy` | Met | CONTRIBUTING.md and AGENTS.md require tests in the same change for new functionality, enforced by the coverage gate. https://github.com/bernardopg/streamworks/blob/main/CONTRIBUTING.md |
| `tests_are_added` | Met | Recent feature pull requests add tests alongside the code, for example #20 and #21. https://github.com/bernardopg/streamworks/pull/21 |
| `tests_documented_added` | Met | The pull request template and CONTRIBUTING.md ask how the change was tested. https://github.com/bernardopg/streamworks/blob/main/.github/pull_request_template.md |
| `warnings` | Met | ruff (lint and format), mypy, ESLint, the TypeScript compiler in strict mode, Android Lint, ShellCheck, actionlint and yamllint. |
| `warnings_fixed` | Met | Every one of those tools is a required CI job, and pytest runs with -W error, so a warning fails the build. |
| `warnings_strict` | Met | pytest -W error turns Python warnings into failures; TypeScript runs in strict mode; mypy covers all of src/. |
| `know_secure_design` | Met | The maintainer applies least privilege, input validation at trust boundaries and secure defaults; the threat model for the catalog API is documented. https://github.com/bernardopg/streamworks/blob/main/docs/catalog-auth-v2.md |
| `know_common_errors` | Met | The code handles the common classes explicitly: SSRF guards on the logo and HLS proxies (allow-list plus private-network check), CRLF injection filtering in playback headers, path traversal checks on static files, and constant-time token comparison. https://github.com/bernardopg/streamworks/blob/main/SECURITY.md |
| `crypto_published` | Met | Only publicly reviewed algorithms through standard libraries: TLS from the Python standard library and OkHttp, SHA-256, and Android Keystore-backed AES-GCM (androidx.security). |
| `crypto_call` | Met | No cryptography is re-implemented; the project calls the Python standard library (ssl, hashlib, secrets, hmac) and platform libraries. |
| `crypto_floss` | Met | All cryptographic functionality comes from FLOSS: OpenSSL through CPython, and AndroidX. |
| `crypto_keylength` | Met | Tokens are generated with secrets.token_urlsafe(32) (256 bits); TLS parameters are the defaults of current OpenSSL; release signing uses a modern OpenPGP key. |
| `crypto_working` | Met | No broken algorithms (MD4, MD5, single DES, RC4) are used for security purposes. |
| `crypto_weaknesses` | Met | SHA-256 is used for integrity and identifiers; SHA-1 and CBC-mode SSH are not used by the project. |
| `crypto_pfs` | Met | Network traffic is TLS 1.2+/1.3 negotiated by OpenSSL and OkHttp defaults, which prefer forward-secret key exchange. |
| `crypto_password_storage` | N/A | The software does not store passwords for authenticating external users. Device tokens are random secrets stored only as SHA-256 hashes. |
| `crypto_random` | Met | Secrets are generated with Python's secrets module (CSPRNG). |
| `delivery_mitm` | Met | Releases are downloaded from GitHub over HTTPS, with a GPG-signed SHA256SUMS file, signed APKs and SLSA build provenance attestations. |
| `delivery_unsigned` | Met | Checksums are published in SHA256SUMS together with a detached GPG signature; nothing is retrieved over plain HTTP. |
| `vulnerabilities_fixed_60_days` | Met | No publicly known unpatched vulnerability of medium or higher severity. Dependabot alerts are at zero; pip-audit, bun audit, OSV-Scanner and Trivy gate every pull request. https://github.com/bernardopg/streamworks/security |
| `vulnerabilities_critical_fixed` | Met | Critical dependency advisories are fixed as soon as they are reported (the last ones were closed on the day they appeared, 2026-12-01). |
| `no_leaked_credentials` | Met | Secret scanning with push protection is enabled, and TruffleHog plus Gitleaks run on every pull request. Runtime credentials live outside the repository. |
| `static_analysis` | Met | CodeQL (security-extended) for Python, JavaScript/TypeScript, Java/Kotlin and Actions, plus ruff, mypy, ESLint, Android Lint, zizmor and ShellCheck. https://github.com/bernardopg/streamworks/actions/workflows/codeql.yml |
| `static_analysis_common_vulnerabilities` | Met | CodeQL with the security-extended query suite looks for common vulnerability classes. |
| `static_analysis_fixed` | Met | The main branch ruleset blocks merging on high or critical CodeQL alerts; there are no open CodeQL alerts. |
| `static_analysis_often` | Met | Static analysis runs on every pull request, every push to main and weekly. |
| `dynamic_analysis` | Met | Atheris (libFuzzer) fuzzes the parsers that read third-party text on pull requests and weekly; Playwright and Android emulator tests exercise the running applications. https://github.com/bernardopg/streamworks/blob/main/.github/workflows/fuzz.yml |
| `dynamic_analysis_unsafe` | N/A | The project is written in memory-safe languages (Python, TypeScript and Kotlin). |
| `dynamic_analysis_enable_assertions` | Met | The fuzzing harness checks invariants with assertions, and the test suite runs with assertions enabled and -W error. |
| `dynamic_analysis_fixed` | Met | No medium or higher severity issue found by dynamic analysis is open. |
