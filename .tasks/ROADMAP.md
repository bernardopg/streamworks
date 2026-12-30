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
- **Distribuição nova:** app nativo para iOS por sideload, sem conta paga da
  Apple (M11), e app para TV Samsung com Tizen, começando pela Q80AA (M12).

O backlog operacional (deploy no homelab, fontes, medições de produção) fica
no `TODO.md` local, fora do repositório público.

## Calendário de sprints

Desde 2026-12-09 toda tarefa aberta tem sprint e milestone. Os sprints
futuros são um plano de backlog: no planning de cada um, revise a lista contra
o que sobrou.

| Sprint | Datas | Milestone | Foco |
|---|---|---|---|
| [S00](sprints/S00.md) | 2026-12-11 a 2026-12-24 | M13 | Saneamento dos pipelines: 40 defeitos da auditoria de 2026-12-10 e o escopo BR, com teste e benchmark |
| [S01](sprints/S01.md) | 2026-12-03 a 2026-12-16 | M1 | Baseline publicado, workflow de cobertura e pisos ativos |
| [S02](sprints/S02.md) | 2026-12-17 a 2026-12-30 | M9, M4 | Catálogo único no `main` e em produção; canal tocando com o controle |
| [S03](sprints/S03.md) | 2026-12-31 a 2027-01-13 | M9, M4 | Android no índice único, auditoria por run, design system v2 |
| [S04](sprints/S04.md) | 2027-01-14 a 2027-01-27 | M4 | Tela inicial nova, E2E do catálogo |
| [S05](sprints/S05.md) | 2027-01-28 a 2027-02-10 | M4 | Detalhes, player e busca no padrão novo |
| [S06](sprints/S06.md) | 2027-02-11 a 2027-02-24 | M4 | Desempenho em aparelho modesto e release Android 7+ |
| [S07](sprints/S07.md) a [S08](sprints/S08.md) | 2027-02-25 a 2027-03-24 | M5 | Pipeline em memória limitada e índice leve no host |
| [S09](sprints/S09.md) a [S10](sprints/S10.md) | 2027-03-25 a 2027-04-21 | M6 | Configuração ao vivo; Safari e iPad |
| [S11](sprints/S11.md) | 2027-04-22 a 2027-05-05 | M8 | Debrid, torrent e servidores remotos |
| [S12](sprints/S12.md) | 2027-05-06 a 2027-05-19 | M3 | App completo testado de verdade |
| [S13](sprints/S13.md) | 2027-01-11 a 2027-01-24 | M11 | **Próximo.** App iOS: stack, cliente mínimo, `.ipa` e reassinatura pelo Tailscale |
| [S15](sprints/S15.md) | 2026-12-27 a 2027-01-10 | M4, M5, M8, M9, M10 | **Agora:** release 1.28.0; passa na frente do S03 |
| [S14](sprints/S14.md) | 2027-01-11 a 2027-01-24 | M12, M11 | **Próximo.** App na TV Samsung Q80AA; validação do iOS no iPhone |

<!-- board:begin progress -->
## Progresso

_Gerado do front matter por `python tools/tasks_check.py sync`. Não edite à mão._

| Milestone | Done | In Progress | To Do | Progresso |
|---|---|---|---|---|
| M1 — Cobertura medida e publicada | 3 | 1 | 0 | 75% |
| M2 — Lacunas de unidade fechadas | 9 | 0 | 0 | 100% |
| M3 — App completo testado de verdade | 5 | 1 | 3 | 56% |
| M4 — App Android premium: Android 7+, TV e celular | 22 | 6 | 11 | 56% |
| M5 — Pipeline em memória limitada | 8 | 0 | 3 | 73% |
| M6 — Configuração ao vivo | 8 | 0 | 0 | 100% |
| M7 — Hub e PWA: plataforma e distribuição | 13 | 0 | 4 | 76% |
| M8 — Addons, provedores do usuário e servidores remotos | 17 | 6 | 3 | 65% |
| M9 — Catálogo único classificado e em produção | 13 | 1 | 0 | 93% |
| M10 — Operação contínua e observável | 6 | 1 | 1 | 75% |
| M11 — App nativo para iOS por sideload | 0 | 0 | 6 | 0% |
| M12 — StreamWorks na TV Samsung (Tizen) | 0 | 2 | 8 | 0% |
| M13 — Saneamento dos pipelines | 52 | 0 | 5 | 91% |

| Sprint | Datas | Done | In Progress | Progresso |
|---|---|---|---|---|
| [S00](sprints/S00.md) | 2026-12-11 a 2026-12-24 | 53/58 | 0 | 91% |
| [S01](sprints/S01.md) | 2026-12-03 a 2026-12-16 | 12/13 | 1 | 92% |
| [S02](sprints/S02.md) | 2026-12-17 a 2026-12-30 | 14/20 | 3 | 70% |
| [S03](sprints/S03.md) | 2026-12-31 a 2027-01-13 | 3/7 | 3 | 43% |
| [S04](sprints/S04.md) | 2027-01-14 a 2027-01-27 | 5/10 | 3 | 50% |
| [S05](sprints/S05.md) | 2027-01-28 a 2027-02-10 | 8/12 | 1 | 67% |
| [S06](sprints/S06.md) | 2027-02-11 a 2027-02-24 | 4/9 | 1 | 44% |
| [S07](sprints/S07.md) | 2027-02-25 a 2027-03-10 | 5/6 | 0 | 83% |
| [S08](sprints/S08.md) | 2027-03-11 a 2027-03-24 | 6/7 | 0 | 86% |
| [S09](sprints/S09.md) | 2027-03-25 a 2027-04-07 | 7/7 | 0 | 100% |
| [S10](sprints/S10.md) | 2027-04-08 a 2027-04-21 | 5/6 | 0 | 83% |
| [S11](sprints/S11.md) | 2027-04-22 a 2027-05-05 | 3/7 | 2 | 43% |
| [S12](sprints/S12.md) | 2027-05-06 a 2027-05-19 | 3/11 | 2 | 27% |
| [S13](sprints/S13.md) | 2027-01-11 a 2027-01-24 | 0/5 | 0 | 0% |
| [S14](sprints/S14.md) | 2027-01-11 a 2027-01-24 | 0/11 | 2 | 0% |
| [S15](sprints/S15.md) | 2026-12-27 a 2027-01-10 | 18/18 | 0 | 100% |
<!-- board:end progress -->

## M13 — Saneamento dos pipelines

**Agora, na frente do M9 desde 2026-12-10.** A auditoria crítica de
2026-12-10 mostrou que o pipeline encontra muito conteúdo e entrega pouco:
27% dos filmes distintos chegam ao Cinema, um terço do pool linear nunca é
testado e os clientes veem dois catálogos. Corrigir os 40 defeitos ponto a
ponto, cada um com teste de regressão e benchmark antes e depois, e trocar a
entrega pelo contrato v3 (snapshot compacto no aparelho, API com ETag e
play direto). Épico [AUD-00](audit/AUD-00-pipeline-remediation.md), sprint
[S00](sprints/S00.md), raciocínio em
[pipeline-audit-2026-12-10.md](../docs/architecture/pipeline-audit-2026-12-10.md).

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

**Pivô de 2026-12-13.** Com o Hub e a PWA estabilizados na v1.24.0, o esforço
passa para o Android. A caixa de referência foi medida na release 1.24.0
([android-benchmarks.md](../docs/platforms/android-benchmarks.md)): o
catálogo inteiro no heap custa 143 MB de PSS e 10,5 s de carga, e o recorte
do Brasil cai para 50 MB e 1,3 s sem mudar a fluidez. Ordem nova: bancada e
trava da caixa ([ATV-13](android/ATV-13-box-bench-harness.md)), cache do
catálogo ([ATV-15](android/ATV-15-catalog-cache-hygiene.md)), escopo de país
([ATV-14](android/ATV-14-country-scope-catalog.md)), defeitos da tela inicial
da TV ([ATV-16](android/ATV-16-tv-home-defects.md)), índice único
([CAT-02](catalog/CAT-02-android-index.md)), reprodução em hardware fraco
(ATV-08), e então o design system e as telas novas, com a paridade com o Hub
([ATV-17](android/ATV-17-hub-parity-live-home.md)) junto da tela inicial.
Cada entrega segue [android-delivery.md](../docs/platforms/android-delivery.md):
uma tarefa por vez, com revisão, QA na caixa e relatório antes/depois.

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
[ADD-00](addons/ADD-00-addons-platform.md). Tarefas: ADD-01 a ADD-22.

## M11 — App nativo para iOS por sideload

**Depois do M3.** Cliente nativo para iPhone e iPad sem conta paga do Apple
Developer Program: o CI gera um `.ipa` sem assinatura, a release publica a
fonte da SideStore, a instalação usa a SideStore e o iLoader e a reassinatura
a cada 7 dias roda na máquina de desenvolvimento pelo Tailscale, sem
LocalDevVPN, como já acontece com o WingDrive. Épico
[IOS-00](ios/IOS-00-native-ios-sideload.md). Tarefas: IOS-01 a IOS-05.

## M12 — StreamWorks na TV Samsung (Tizen)

**Depois do M11.** Web app Tizen (`.wgt`) para TVs Samsung, começando pela
Q80AA de 55" (2021, Tizen 6.0): instalação pessoal pelo modo desenvolvedor
com certificado Samsung ligado ao DUID da TV (ou pela TizenBrew), interface
10-foot operável só com o controle e player `webapis.avplay`. Épico
[TZN-00](tizen/TZN-00-samsung-tv-tizen.md). Tarefas TZN-01 a TZN-09. [Instalação e QA](../docs/platforms/samsung-tizen.md).
