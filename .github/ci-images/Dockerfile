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
# 0.10, e a divergência de versão já reprovou a tag v1.1.15 por um SC2015 que
# passava localmente. A 0.12 (2026-12-09) acrescentou o SC2337.
FROM koalaman/shellcheck-alpine:v0.12.0@sha256:6c27438a73fe4eefccc8ec6043f212f3fa13c29d7588abc24338ecd11c4245dd AS shellcheck

FROM rhysd/actionlint:1.7.12@sha256:b1934ee5f1c509618f2508e6eb47ee0d3520686341fec936f3b79331f9315667 AS actionlint

FROM aquasec/trivy:0.77.0@sha256:6c905f47039ccead7e05e9c452b9a880e02d5a410d7eb6b70fa71fd9f7f54a36 AS trivy

# Toolchain do electron-builder (rpm, pacman/bsdtar, fpm) dos pacotes Linux.
FROM electronuserland/builder:24@sha256:22c93521ff6ea682e7ef153bb4846d90b769aa3b3f3f3be9ec9090aabc3e877c AS electron-builder

# makepkg, namcap e vercmp do pacote AUR.
FROM archlinux:base-devel@sha256:4ae23828f35c51930f5c86bb48832100e371907cd9762bd1a1ff5dcee6dae062 AS archlinux

# Segredos: TruffleHog verifica a credencial no provedor (só achado
# confirmado reprova); Gitleaks cobre por padrão o que não tem verificação.
FROM trufflesecurity/trufflehog:3.100.1@sha256:9c7a8325d43a4af2960d3f21d61a08981d8a1bf0542e007efa2e47097e386452 AS trufflehog

FROM zricethezav/gitleaks:v8.30.1@sha256:c00b6bd0aeb3071cbcb79009cb16a60dd9e0a7c60e2be9ab65d25e6bc8abbb7f AS gitleaks

# Análise de segurança dos próprios workflows (injeção, credencial persistida,
# pins, cooldown do Dependabot).
FROM ghcr.io/zizmorcore/zizmor:1.33.1@sha256:ecd3ffe6158de1322e05a044ed43749bee12b1dccb7e1a7859bc6ac4b2a1c516 AS zizmor

# Vulnerabilidades conhecidas (OSV.dev) em todos os lockfiles do repositório.
FROM ghcr.io/google/osv-scanner:v2.7.1@sha256:a70ffffc2bfd33482953e5d6b64c6fcdb30239717a07b0f0d3ab2859ce3e4cde AS osv-scanner

# Gateway real no E2E de Tizen. Mesma versão do gateway de publicação.
FROM caddy:2.11.9@sha256:ba5419d52b77fc3e52d78418342ed27f009d9d36dbae790d12a5dfbbde1b4ab7 AS caddy
