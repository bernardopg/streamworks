# Roadmap do StreamWorks

Atualizado em 2026-12-09. Método e regras em [PLANNING.md](PLANNING.md); o
backlog inteiro, priorizado e com o plano de ação por sprint, está em
[BACKLOG.md](BACKLOG.md).

Duas frentes andam juntas, cada uma com no máximo uma tarefa `In Progress`
por vez:

- **Qualidade:** provar com testes reais que o app completo (pipeline,
  Control Room, Hub desktop/PWA e Android) funciona e achar bugs antes do
  usuário (M1–M3). A cobertura é o instrumento de medida, não a meta em si.
- **Produto:** catálogo único de canais classificado e em produção (M9,
  prioridade desde 2026-12-09), app Android premium no celular e na TV, do
  Android 7 em diante e operável pelo controle remoto (M4), pipeline que
  cabe em memória limitada (M5), configuração ao vivo (M6), pendências do
  Hub e do PWA (M7), addons e provedores do usuário (M8) e operação contínua
  e observável (M10).

O backlog operacional (deploy no homelab, fontes, medições de produção) fica
no `TODO.md` local, fora do repositório público.

## Calendário de sprints

Desde 2026-12-09 toda tarefa aberta tem sprint e milestone. Os sprints
futuros são um plano de backlog: no planning de cada um, revise a lista contra
o que sobrou.

| Sprint | Datas | Milestone | Foco |
|---|---|---|---|
| [S01](sprints/S01.md) | 2026-12-03 a 2026-12-16 | M1 | Baseline publicado, workflow de cobertura e pisos ativos |
| [S02](sprints/S02.md) | 2026-12-17 a 2026-12-30 | M9, M4 | Catálogo único no `main` e em produção; canal tocando com o controle |
| [S03](sprints/S03.md) | 2026-12-31 a 2027-01-13 | M9, M4 | Android no índice único, auditoria por run, design system v2 |
| [S04](sprints/S04.md) | 2027-01-14 a 2027-01-27 | M4 | Tela inicial nova, versões visíveis, E2E do catálogo |
| [S05](sprints/S05.md) | 2027-01-28 a 2027-02-10 | M4 | Detalhes, player e busca no padrão novo |
| [S06](sprints/S06.md) | 2027-02-11 a 2027-02-24 | M4 | Desempenho em aparelho modesto e release Android 7+ |
| [S07](sprints/S07.md) a [S08](sprints/S08.md) | 2027-02-25 a 2027-03-24 | M5 | Pipeline em memória limitada e índice leve no host |
| [S09](sprints/S09.md) a [S10](sprints/S10.md) | 2027-03-25 a 2027-04-21 | M6 | Configuração ao vivo; Safari e iPad |
| [S11](sprints/S11.md) | 2027-04-22 a 2027-05-05 | M8 | Debrid, torrent e servidores remotos |
| [S12](sprints/S12.md) | 2027-05-06 a 2027-05-19 | M3 | App completo testado de verdade |

<!-- board:begin progress -->
## Progresso

_Gerado do front matter por `python tools/tasks_check.py sync`. Não edite à mão._

| Milestone | Done | In Progress | To Do | Progresso |
|---|---|---|---|---|
| M1 — Cobertura medida e publicada | 0 | 3 | 1 | 0% |
| M2 — Lacunas de unidade fechadas | 0 | 0 | 8 | 0% |
| M3 — App completo testado de verdade | 0 | 0 | 6 | 0% |
| M4 — App Android premium: Android 7+, TV e celular | 4 | 8 | 13 | 16% |
| M5 — Pipeline em memória limitada | 0 | 0 | 9 | 0% |
| M6 — Configuração ao vivo | 0 | 1 | 7 | 0% |
| M7 — Hub e PWA: plataforma e distribuição | 0 | 1 | 10 | 0% |
| M8 — Addons, provedores do usuário e servidores remotos | 6 | 3 | 6 | 40% |
| M9 — Catálogo único classificado e em produção | 0 | 2 | 8 | 0% |
| M10 — Operação contínua e observável | 0 | 2 | 3 | 0% |

| Sprint | Datas | Done | In Progress | Progresso |
|---|---|---|---|---|
| [S01](sprints/S01.md) | 2026-12-03 a 2026-12-16 | 0/4 | 3 | 0% |
| [S02](sprints/S02.md) | 2026-12-17 a 2026-12-30 | 0/10 | 5 | 0% |
| [S03](sprints/S03.md) | 2026-12-31 a 2027-01-13 | 0/10 | 3 | 0% |
| [S04](sprints/S04.md) | 2027-01-14 a 2027-01-27 | 0/9 | 3 | 0% |
| [S05](sprints/S05.md) | 2027-01-28 a 2027-02-10 | 0/9 | 2 | 0% |
| [S06](sprints/S06.md) | 2027-02-11 a 2027-02-24 | 0/8 | 2 | 0% |
| [S07](sprints/S07.md) | 2027-02-25 a 2027-03-10 | 0/7 | 0 | 0% |
| [S08](sprints/S08.md) | 2027-03-11 a 2027-03-24 | 0/6 | 0 | 0% |
| [S09](sprints/S09.md) | 2027-03-25 a 2027-04-07 | 0/7 | 2 | 0% |
| [S10](sprints/S10.md) | 2027-04-08 a 2027-04-21 | 0/6 | 0 | 0% |
| [S11](sprints/S11.md) | 2027-04-22 a 2027-05-05 | 0/6 | 0 | 0% |
| [S12](sprints/S12.md) | 2027-05-06 a 2027-05-19 | 0/9 | 0 | 0% |
<!-- board:end progress -->

## M9 — Catálogo único classificado e em produção

**Agora.** Todas as URLs de cada run num índice único com categoria, país,
qualidade, formato, saúde e classificação, servido igual ao Hub, ao PWA e ao
Android, com um card por canal e a fonte e a qualidade escolhidas dentro
dele. Primeiro mesclar e implantar o que já está pronto
([CAT-01](catalog/CAT-01-merge-and-deploy.md)) com o host de publicação
acompanhando o `main` ([OPS-01](ops/OPS-01-host-continuous-deploy.md)); depois o
Android no índice ([CAT-02](catalog/CAT-02-android-index.md)) e a qualidade da
classificação na origem (CAT-03, CAT-04). Épico
[CAT-00](catalog/CAT-00-single-channel-catalog.md); desenho em
[catalog.md](../docs/operations/catalog.md).

## M10 — Operação contínua e observável

**Depois.** Um merge no `main` chega aos runs e ao host sem passo manual,
falhas dos derivados do snapshot avisam no mesmo run e as versões em uso
aparecem no Control Room. Épico [OPS-00](ops/OPS-00-continuous-operations.md).

## M1 — Cobertura medida e publicada

**Agora.** Medir todos os componentes no mesmo SHA, publicar relatório e
badges, e travar regressões com pisos e com a catraca de linhas alteradas.
Tarefas: [COV-01](testing/COV-01-baseline-and-inventory.md),
[COV-02](testing/COV-02-coverage-workflow.md),
[COV-03](testing/COV-03-floors-and-ratchet.md).

## M4 — App Android premium: Android 7+, TV e celular

**Agora.** Um APK que instala do Android 7.0 ao 17, com acabamento de
streaming premium no celular e na TV, operável só com o controle remoto e
fluido numa caixa de 1 GB. Dois épicos que compartilham o design system:
[ATV-00](android/ATV-00-android-tv.md) (compatibilidade e TV, desenho em
[android-tv-plan.md](../docs/platforms/android-tv-plan.md)) e
[UX-00](android/UX-00-android-premium-design.md) (design e desempenho, em
[android-design.md](../docs/platforms/android-design.md)). Primeiro o que
destrava "abrir um canal com o controle" (ATV-01 a ATV-04) e a linha de base
(UX-01); depois o design system (UX-02, UX-03), que a tela inicial do celular
(UX-04) e a da TV (ATV-05) usam juntas; depois navegação, detalhes e player
(UX-05, UX-06, UX-08, ATV-06); por fim desempenho e distribuição (UX-10,
ATV-08, ATV-09, ATV-12).

## M5 — Pipeline em memória limitada

**Depois.** VOD fora do caminho do linear, dieta de memória do merge, fontes
separadas por tipo e só então tempo de validação e custo por fonte. Épico
[PIPE-00](pipeline/PIPE-00-pipeline-memory-cost.md). Sobe para **Agora** se
uma run de produção voltar a morrer por falta de memória.

## M2 — Lacunas de unidade fechadas

**Depois.** Levar cada componente à meta do [plano](testing/README.md):
backend mantido em 100% com teste de mutação, `tools/` a 90%, Hub React a 95%,
Electron main a 80%, Android unitário a 60%, dashboard estático instrumentado.
Tarefas: COV-04 a COV-11.

## M6 — Configuração ao vivo

**Mais tarde.** Catálogo único de configurações, recarga sem deploy, segredos
fora de texto cru e todas as abas de Configurações no padrão novo. Épico
[CFG-00](config/CFG-00-config-live.md); a primeira entrega já está no `main`.

## M3 — App completo testado de verdade

**Mais tarde.** Testes ponta a ponta contra backend real, pipeline completo em
container com fixtures de escala, dispositivos e simuladores reais, fuzzing
ampliado e validação final do épico. Tarefas: COV-12 a COV-16.

## M7 — Hub e PWA: plataforma e distribuição

**Mais tarde**, exceto o bug do player ao vivo do Hub
([HUB-03](hub/HUB-03-live-validating-origin.md)), que entra no primeiro
sprint com folga por ser risco de playback. Épico
[HUB-00](hub/HUB-00-hub-pwa-platforms.md).

## M8 — Addons, provedores do usuário e servidores remotos

**Depois do M4.** O usuário instala addons por URL (protocolo compatível com o
do Stremio), acrescenta listas M3U e contas Xtream, liga servidores remotos
(Jellyfin, Plex, NAS) e resolve torrents por debrid ou pelo motor do servidor.
Desenho em [addons.md](../docs/architecture/addons.md); épico
[ADD-00](addons/ADD-00-addons-platform.md). Tarefas: ADD-01 a ADD-14.
