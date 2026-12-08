# Roadmap do StreamWorks

Atualizado em 2026-12-06. Método e regras em [PLANNING.md](PLANNING.md); o
backlog inteiro, priorizado e com o plano de ação por sprint, está em
[BACKLOG.md](BACKLOG.md).

Duas frentes andam juntas, cada uma com no máximo uma tarefa `In Progress`
por vez:

- **Qualidade:** provar com testes reais que o app completo (pipeline,
  Control Room, Hub desktop/PWA e Android) funciona e achar bugs antes do
  usuário (M1–M3). A cobertura é o instrumento de medida, não a meta em si.
- **Produto:** app Android premium no celular e na TV, do Android 7 em
  diante e operável pelo controle remoto (M4), pipeline que
  cabe em memória limitada (M5), configuração ao vivo (M6), pendências do
  Hub e do PWA (M7) e addons e provedores do usuário (M8).

O backlog operacional (deploy no homelab, fontes, medições de produção) fica
no `TODO.md` local, fora do repositório público.

## Calendário de sprints

| Sprint | Datas | Milestone | Foco |
|---|---|---|---|
| [S01](sprints/S01.md) | 2026-12-03 a 2026-12-16 | M1 | Baseline publicado, workflow de cobertura e pisos ativos |

Sprints futuros são abertos no planning, puxando do backlog do milestone atual.

<!-- board:begin progress -->
## Progresso

_Gerado do front matter por `python tools/tasks_check.py sync`. Não edite à mão._

| Milestone | Done | In Progress | To Do | Progresso |
|---|---|---|---|---|
| M1 — Cobertura medida e publicada | 0 | 3 | 1 | 0% |
| M2 — Lacunas de unidade fechadas | 0 | 0 | 8 | 0% |
| M3 — App completo testado de verdade | 0 | 0 | 5 | 0% |
| M4 — App Android premium: Android 7+, TV e celular | 4 | 8 | 13 | 16% |
| M5 — Pipeline em memória limitada | 0 | 0 | 9 | 0% |
| M6 — Configuração ao vivo | 0 | 1 | 7 | 0% |
| M7 — Hub e PWA: plataforma e distribuição | 0 | 0 | 8 | 0% |
| M8 — Addons, provedores do usuário e servidores remotos | 2 | 7 | 6 | 13% |

| Sprint | Datas | Done | In Progress | Progresso |
|---|---|---|---|---|
| [S01](sprints/S01.md) | 2026-12-03 a 2026-12-16 | 0/4 | 3 | 0% |
<!-- board:end progress -->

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
