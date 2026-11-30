# Pins das imagens de ferramenta usadas pelo GitHub Actions.
#
# Este arquivo nunca é construído. Ele existe porque o Dependabot não atualiza
# imagens referenciadas em `docker run` nem em `container:` dos workflows, mas
# atualiza tag e digest de cada `FROM` de um Dockerfile. Os workflows leem a
# imagem pelo nome do estágio com `tools/ci/ci_image.sh <nome>`.
#
# Imagem base trocada é toolchain trocada: revise o PR do Dependabot como
# mudança de CI, nunca por auto-merge.

# C8: shellcheck da imagem oficial pinada, nunca do apt. O Debian 13 entrega
# 0.10, o ambiente local usa 0.11, e a divergência já reprovou a tag v1.1.15
# por um SC2015 que passava localmente.
FROM koalaman/shellcheck-alpine:v0.11.0@sha256:9955be09ea7f0dbf7ae942ac1f2094355bb30d96fffba0ec09f5432207544002 AS shellcheck

FROM rhysd/actionlint:1.7.12@sha256:b1934ee5f1c509618f2508e6eb47ee0d3520686341fec936f3b79331f9315667 AS actionlint

FROM aquasec/trivy:0.76.2@sha256:8f6bb947dbc528902e11f2f5be52f7b519f6a39d5d148f41166f2040499768fb AS trivy

# Toolchain do electron-builder (rpm, pacman/bsdtar, fpm) dos pacotes Linux.
FROM electronuserland/builder:24@sha256:22c93521ff6ea682e7ef153bb4846d90b769aa3b3f3f3be9ec9090aabc3e877c AS electron-builder

# makepkg, namcap e vercmp do pacote AUR.
FROM archlinux:base-devel@sha256:fa2d4ce3310ddd90a4208e5168be8ad367da5129af1245f38fd2d803bcbe3239 AS archlinux

# Segredos: TruffleHog verifica a credencial no provedor (só achado
# confirmado reprova); Gitleaks cobre por padrão o que não tem verificação.
FROM trufflesecurity/trufflehog:3.100.1@sha256:9c7a8325d43a4af2960d3f21d61a08981d8a1bf0542e007efa2e47097e386452 AS trufflehog

FROM zricethezav/gitleaks:v8.30.1@sha256:c00b6bd0aeb3071cbcb79009cb16a60dd9e0a7c60e2be9ab65d25e6bc8abbb7f AS gitleaks

# Análise de segurança dos próprios workflows (injeção, credencial persistida,
# pins, cooldown do Dependabot).
FROM ghcr.io/zizmorcore/zizmor:1.33.1@sha256:ecd3ffe6158de1322e05a044ed43749bee12b1dccb7e1a7859bc6ac4b2a1c516 AS zizmor

# Vulnerabilidades conhecidas (OSV.dev) em todos os lockfiles do repositório.
FROM ghcr.io/google/osv-scanner:v2.7.1@sha256:a70ffffc2bfd33482953e5d6b64c6fcdb30239717a07b0f0d3ab2859ce3e4cde AS osv-scanner
