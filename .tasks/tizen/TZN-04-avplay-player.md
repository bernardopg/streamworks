---
id: TZN-04
title: "Player Tizen com `webapis.avplay` e fallbacks"
status: To Do
assignee: bernardopg
parent: TZN-00
priority: Medium
milestone: M12
sprint: S14
tags: [tizen, tv, player]
related_tasks: [TZN-02, ATV-06]
last_updated: 2026-12-30
---
## Descrição

Tocar ao vivo e VOD com o player nativo da TV (`webapis.avplay`), que decodifica
HLS, MPEG-TS e HEVC por hardware, e cair para o relay do servidor quando a
origem não tocar direto, seguindo [playback.md](../../docs/architecture/playback.md).

## Passos de implementação

- [x] Player com `webapis.avplay` em tela cheia sob a UI (`<object type="application/avplayer">`).
- [x] Ordem de fallback: URL direta, depois relay HLS do servidor; reabertura do live que termina; volta à borda do live.
- [ ] Headers da fonte quando o catálogo pedir (`setStreamingProperty`), sem expor segredo na UI.
- [x] Faixas de áudio e legenda, qualidade, info do canal e zapping com canal +/-.
- [x] Liberar o player ao sair (`close()`), para a TV não segurar decodificador.

## Critérios de aceite

- [ ] Na Q80AA, HLS e TS tocam; uma origem que falha cai no relay sem erro visível.
- [ ] Zapping de 20 canais sem travar nem vazar decodificador.

## Notas

- `<video>` com hls.js fica como fallback se `avplay` falhar num formato; o
  motor web da TV é antigo, então medir antes de depender de MSE.

2026-12-30. HLS com falha direta e relay e MP4 com pausa e retomada decodificados em Chromium. AVPlay simulado cobriu descarte de callback, 20 trocas, áudio, legendas, USER_AGENT, seek e suspensão. Corrigida a posição de pausa entre eventos timeupdate. Referer e outros cabeçalhos não têm suporte direto. Não há relay exposto pelo gateway.
