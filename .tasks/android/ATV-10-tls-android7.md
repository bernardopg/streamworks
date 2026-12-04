---
id: ATV-10
title: "HTTPS do servidor no Android 7.x: raízes Let's Encrypt embarcadas"
status: To Do
assignee: bernardopg
parent: ATV-00
priority: High
milestone: M4
tags: [android, tv, network, tls]
related_tasks: [ATV-07]
last_updated: 2026-12-04
---
## Descrição

O Android 7.0 e o 7.1.0 não têm a ISRG Root X1, e nenhum 7.x tem a ISRG Root
X2. Certificados Let's Encrypt, inclusive os emitidos pelo `tailscale serve`
(cadeia ECDSA até a X2), são recusados pelo OkHttp. Instalar a raiz no
sistema exige root e não serve para outros usuários.

## Passos de implementação

- [ ] `res/raw/isrg_root_x1.pem` e `isrg_root_x2.pem` como `<trust-anchors>` extras no `network_security_config.xml`, mantendo as raízes do sistema.
- [ ] Conferir as fingerprints SHA-256 com as publicadas pela Let's Encrypt e registrar no comentário.
- [ ] Teste com `MockWebServer` e certificado de teste assinado por CA local para provar que anchors extras não substituem as do sistema.
- [ ] Mensagem clara em "Conectar servidor" quando a falha for de certificado.
- [ ] Conferir que o backend aceita TLS 1.2 com ECDHE P-256 (o 7.x não tem TLS 1.3).

## Critérios de aceite

- [ ] Num Android 7.x sem raiz instalada no sistema, conectar a um servidor Let's Encrypt funciona.
- [ ] Servidores com certificado do sistema continuam funcionando no API 37.
