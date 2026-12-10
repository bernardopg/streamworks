---
id: IOS-05
title: "Validação do app iOS no iPhone físico e ciclo completo de reassinatura"
status: To Do
assignee: bernardopg
parent: IOS-00
priority: Medium
milestone: M11
sprint: S14
tags: [ios, validation, device]
related_tasks: [IOS-04, COV-14, HUB-02]
last_updated: 2026-12-10
---
## Descrição

Provar no iPhone do dono que o app sideloaded é melhor que o PWA no uso real
e que sobrevive ao ciclo de 7 dias da assinatura gratuita.

## Passos de implementação

- [ ] Zapping de 20 canais ao vivo (HLS e TS) e 3 VODs; anotar tempo até o primeiro quadro e falhas.
- [ ] PiP, AirPlay, bloqueio de tela e volta do background durante o live.
- [ ] Comparar com o PWA no mesmo aparelho e na mesma rede: tempo até o primeiro quadro, autoplay, PiP.
- [ ] Dois ciclos completos de reassinatura automática (14 dias) sem USB e sem LocalDevVPN.
- [ ] Registrar resultados na tarefa e defeitos em `.tasks/testing/BUGS.md`.

## Critérios de aceite

- [ ] Zapping sem travar o app; falhas de canal explicadas (fonte fora do ar ou formato sem fallback).
- [ ] Dois ciclos de reassinatura sem intervenção.
- [ ] Resultado registrado aqui, sem dado pessoal nem endereço de rede.

## Notas

- Medição de desempenho e bateria só vale em aparelho físico, build release.
