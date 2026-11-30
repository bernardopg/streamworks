# IzzyOnDroid — pedido de inclusão (RFP)

> **Estado em 2026-11-30:** o repositório principal é público no GitHub
> (`github.com/bernardopg/streamworks`), então o requisito de fonte público
> está atendido sem repositório separado. O RFP continua **não aberto** por
> decisão do mantenedor; só abra com nova decisão explícita. As seções abaixo
> registram a análise original, feita quando o fonte era privado no GitLab.

Tudo do nosso lado está pronto para o IzzyOnDroid. O IzzyOnDroid só aceita
apps de **código aberto com o fonte público**; quando esta análise foi feita, o
repositório principal era privado e o espelho público (`streamworks-releases`)
só tinha binários de release.

## O que já está pronto

- Licença MIT (aceita pelo IzzyOnDroid).
- APK assinado publicado em cada tag na GitHub Release, com `SHA256SUMS`
  assinado por GPG (`BAA02ADB…52D9`).
- Metadados fastlane em `apps/android/fastlane/metadata/android/` (pt-BR +
  en-US): título, descrições, ícone 512×512, 3 screenshots e changelog por
  `versionCode` publicado.
- F-Droid no seu aparelho já está com o repositório IzzyOnDroid adicionado e
  sincronizado — assim que o app for aceito lá, ele aparece para instalar/atualizar.

## O bloqueio: fonte precisa ser público

Duas saídas (decisão sua — expor código é irreversível):

1. **Publicar só o cliente Android** como repositório público separado. O app
   Android é standalone (não depende do backend), então dá para espelhar apenas
   `apps/android/` + `LICENSE` num repo público novo, mantendo o resto privado.
   É a opção recomendada: expõe o mínimo.
2. **Tornar o repositório principal público.** Expõe pipeline, backend e tudo.

Sem uma dessas, o IzzyOnDroid não lista. Me diga qual, e eu preparo o repositório
público (sincronização inicial + workflow de espelhamento por tag) e abro o RFP.

## Texto do RFP (pronto para enviar)

Abrir uma issue em `https://gitlab.com/IzzyOnDroid/repo/-/issues` com:

```
Title: [RFP] StreamWorks — local-first M3U/IPTV player

App name: StreamWorks
Package ID: com.streamworks.android
Source code: <URL do repo público do cliente Android>
License: MIT
Binaries (signed APK): https://github.com/bernardopg/streamworks/releases
Fastlane metadata: <repo público>/apps/android/fastlane/metadata/android
Signing: APKs are GPG-signed (key BAA02ADB0110F341143B612200142FAC7F3B52D9,
  StreamWorks-release-key.asc attached to every release); SHA256SUMS.asc provided.
AntiFeatures: NonFreeNet (uses user-provided IPTV sources);
  the app is a player/aggregator and hosts no streams.
Description: native, local-first M3U/IPTV player; builds its catalog on-device,
  no account, no trackers, no ads. Uses Google Cast (optional).
Update mode: track GitHub releases (Version Code / tag).
```

Observação sobre Cast: `play-services-cast-framework` é dependência proprietária.
O IzzyOnDroid aceita (rotula como anti-feature), então o build atual serve. Para
o F-Droid principal, no futuro, é preciso o flavor `foss` sem Cast — ver
[android-distribution.md](android-distribution.md).
