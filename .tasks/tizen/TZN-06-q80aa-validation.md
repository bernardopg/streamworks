---
id: TZN-06
title: "Validação na Q80AA: zapping, desligar e religar, memória"
status: To Do
assignee: bernardopg
parent: TZN-00
priority: Medium
milestone: M12
sprint: S14
tags: [tizen, tv, validation, device]
related_tasks: [TZN-04, TZN-05]
last_updated: 2026-12-30
---
## Descrição

Provar na TV do dono que o app é usável no dia a dia: zapping, VOD,
persistência da instalação e consumo de memória.

## Passos de implementação

- [ ] Zapping de 20 canais ao vivo e 3 VODs; anotar tempo até o primeiro quadro e falhas.
- [ ] Desligar pelo controle, desligar da tomada e religar: o app continua instalado e lembra o servidor e os favoritos.
- [ ] Sessão de 2 horas de live sem travar, com memória medida pelo Web Inspector (`sdb` + Chrome DevTools).
- [ ] Defeitos em `.tasks/testing/BUGS.md` e na tarefa dona.

## Critérios de aceite

- [ ] Zapping sem travar; falhas de canal explicadas.
- [ ] App persiste depois de desligar da tomada.
- [ ] Resultado registrado aqui, sem DUID, IP ou conta Samsung.

## Notas

2026-12-30. Roteiro em docs/platforms/samsung-tizen.md. Não houve sessão na TV. Vinte trocas no simulador de API e o vídeo do Playwright a 25 fps não medem fluidez, memória ou codecs na Q80AA.
