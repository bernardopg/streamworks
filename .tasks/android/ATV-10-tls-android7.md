---
id: ATV-10
title: "HTTPS do servidor no Android 7.x: raízes Let's Encrypt embarcadas"
status: In Progress
assignee: bernardopg
parent: ATV-00
priority: High
milestone: M4
tags: [android, tv, network, tls]
related_tasks: [ATV-07]
last_updated: 2026-12-05
---
## Descrição

O Android 7.0 e o 7.1.0 não têm a ISRG Root X1, e nenhum 7.x tem a ISRG Root
X2. Certificados Let's Encrypt, inclusive os emitidos pelo `tailscale serve`
(cadeia ECDSA até a X2), são recusados pelo OkHttp. Instalar a raiz no
sistema exige root e não serve para outros usuários.

## Passos de implementação

- [x] `res/raw/isrg_root_x1.pem` e `isrg_root_x2.pem` como `<trust-anchors>` extras no `network_security_config.xml`, mantendo as raízes do sistema.
- [x] Fingerprints SHA-256 conferidas com letsencrypt.org e com o repositório de CAs do sistema (DER idêntico). Estão registradas no XML e presas pelo `NetworkSecurityConfigTest`.
- [x] Teste instrumentado `TrustAnchorsTest`, verde no emulador API 24 (Android 7.0) e no API 37 em 2026-12-05:
  - toda raiz de sistema do `AndroidCAStore` continua aceita, e as ISRG X1 e X2 entram na lista;
  - um `MockWebServer` com certificado de uma CA local continua recusado pelo cliente padrão;
  - no 7.0, o sistema não tem X1 nem X2;
  - opcional: um servidor Let's Encrypt real, passado no argumento `tlsProbeUrl`, completa o handshake.

  Contraprova: sem as duas linhas `@raw/isrg_root_*`, o handshake falha no API 24 com `Trust anchor for certification path not found.`
- [x] Mensagem clara quando a falha for de certificado, em "Conectar servidor" (`serverFailureLabel`) e no aviso da sincronização (`serverFailureMessage`).
- [x] O backend aceita TLS 1.2 com ECDHE P-256 (o 7.x não tem TLS 1.3). Conferido em 2026-12-05 com `openssl s_client -tls1_2 -groups P-256` contra o `tailscale serve` do homelab e o desta máquina: ECDHE-ECDSA com AES-GCM ou ChaCha20 e assinatura `ecdsa_secp256r1_sha256`.

  A cadeia enviada é a nova da Let's Encrypt: folha → YE2 → Root YE (assinada pela X2) → X2 (assinada pela X1). Se a Let's Encrypt parar de enviar a assinatura cruzada da Root YE, será preciso embarcar também a Root YE.

## Critérios de aceite

- [x] Num Android 7.x sem raiz instalada no sistema, conectar a um servidor Let's Encrypt funciona. Provado no emulador API 24 pelo `TrustAnchorsTest`. Na caixa MXQ (7.1.2), o app completa o HTTPS até o servidor configurado; o que falha ali é o conteúdo, uma página HTML em vez da API.
- [x] Servidores com certificado do sistema continuam funcionando no API 37: todas as raízes do sistema seguem aceitas (`TrustAnchorsTest`, emulador API 37). A AVD de 2 GB matava o processo de teste por falta de memória; a execução usou `-memory 4096`.
