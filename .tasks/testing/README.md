# Plano de cobertura e de testes reais

Épico [COV-00](COV-00-test-coverage.md). Segue [PLANNING.md](../PLANNING.md):
roadmap, milestone, épico, tarefa e sprint de duas semanas. O estado medido e
publicado está em [COVERAGE.md](../../COVERAGE.md); o processo que todo agente
segue está na [skill de cobertura](../../.agents/skills/streamworks-test-coverage/SKILL.md).

## Metas de linhas

Referência: `main` em `2a033d5` (mesma árvore de `65827c4`), medido em
2026-12-03 no Linux local com Python 3.14, Vitest v8 e JaCoCo do AGP. Mesmos
coletores do workflow `Coverage` (`tools/coverage/`).

| Componente | Referência (linhas) | Branches | Meta final | Tarefa |
|---|---:|---:|---:|---|
| Pipeline, CLI e catálogo (`src/`) | 100% (12.721/12.721) | 100% (4.172/4.172) | 100% + mutação | [COV-04](COV-04-backend-mutation.md) |
| Control Room (`src/control_room_*`) | 100% (3.420/3.420) | 100% (1.178/1.178) | 100% + contratos | [COV-05](COV-05-control-room-contracts.md) |
| Ferramentas (`tools/`) | 73,5% (2.942/4.003) | 66,7% (876/1.314) | 90% | [COV-06](COV-06-tools.md) |
| Hub React (`apps/hub/src/renderer/`) | 93,4% (3.328/3.564) | 84,0% (3.451/4.109) | 95% linhas, 90% branches | [COV-07](COV-07-hub-react.md) |
| Hub Electron (`apps/hub/src/main/`, `preload/`) | 24,3% (287/1.183) | 30,3% (230/759) | 80% | [COV-08](COV-08-hub-electron.md) |
| Android JVM (`apps/android/app/src/main/`) | 22,9% (1.236/5.396) | 24,2% (767/3.167) | 80% unitário | [COV-09](COV-09-android-unit.md) |
| Android instrumentado (emulador) | sem medição; desde 2026-12-27 soma ao da JVM | sem medição | medido e publicado | [COV-10](COV-10-android-instrumented.md) |
| Relatório estático (`src/reporting/dashboard/`) | 0% estimado (0/1.186) | sem medição | 80% | [COV-11](COV-11-dashboard-js.md) |

Total medido: 76,0% (23.934/31.473 linhas). As porcentagens contam linhas
instrumentadas. Arquivo de produção que nenhum relatório cobre entra como
descoberto com linhas estimadas, para que "não importar" não suba a média.
Para 100%, cobertas e instrumentadas têm de ser iguais.

Não reduza exclusões nem escolha só arquivos fáceis para subir a média. Linha
de produção nova ou alterada tem piso de 80% (COV-03). Branch de erro relevante
exige asserção mesmo onde a métrica de branch não existe. Número de testes não
substitui medição.

## Ordem e capacidade

1. **M1**: COV-01 congela o baseline e o inventário; COV-02 publica a medição
   toda noite; COV-03 ativa pisos e a catraca.
2. **M2**: COV-08 (Electron main, maior risco sem teste) e COV-09 (Android,
   maior volume) primeiro; depois COV-06, COV-07 e COV-11; COV-04 e COV-05
   endurecem o backend que já está em 100%.
3. **M3**: COV-12 (E2E contra backend real) e COV-13 (pipeline completo em
   container) acham os bugs de integração; COV-14 leva o app a dispositivos;
   COV-15 amplia o fuzzing; COV-16 audita tudo e fecha o épico.

Puxe no máximo duas tarefas por vez para o sprint, preencha `sprint` e
atualize quadro e log juntos. Teste implementado só vira `Done` depois do
merge no `main` (Definition of Done).

## Como encontrar bugs reais

Linha coberta prova que o código rodou, não que está certo. As técnicas abaixo,
em ordem de bugs achados por hora, são as que o plano usa para achar defeitos:

1. **Asserção sobre efeito observável.** Todo teste confere retorno, arquivo
   gravado, linha no SQLite, status HTTP, cabeçalho, evento `iptv_events`, texto
   visível ou exit code. Teste que só executa a linha não conta como evidência.
2. **Incidente vira teste.** Cada falha de produção (run do pipeline, log do
   Control Room, crash do Android, relatório do usuário) ganha primeiro um
   reprodutor mínimo e determinístico, depois a correção. Registre em
   [BUGS.md](BUGS.md).
3. **E2E contra o backend real** (COV-12). O Playwright hoje usa
   `apps/hub/e2e/mockBackend.ts`; o mock concorda com o que o Hub espera, não
   com o que o servidor faz. A suíte real sobe `control_room_server.py` com
   banco e playlists sintéticos e uma origem HLS local (`ffmpeg` gera segmentos
   de teste) e percorre catálogo, busca, filtros, playback, proxy, transcode e
   fallbacks de `docs/architecture/playback.md`, no web e no Electron.
4. **Pipeline completo em container com escala** (COV-13). Rodar o pipeline da
   imagem Docker com fontes sintéticas servidas localmente, em tamanho de
   produção (centenas de milhares de entradas VOD), medindo pico de RSS e
   tempo. Regressão de memória (o OOM de 2026-12) vira teste com limite.
5. **Teste de mutação.** `mutmut` no backend Python e Stryker no Hub mostram
   asserções fracas onde a cobertura já é alta. Mutante sobrevivente em código
   crítico vira teste novo ou bug.
6. **Fuzzing** (COV-15). Atheris já roda o parser M3U (`fuzz.yml`); ampliar
   para EPG/XMLTV, manifestos HLS, URLs do proxy e JSON de configuração. Crash
   novo vira caso no corpus e teste de regressão.
7. **Dispositivos e simuladores reais** (COV-14). PWA no Safari do iOS
   Simulator, app Android no emulador e no aparelho, Electron empacotado:
   gravar o fluxo completo, conferir 60 fps sem quadros perdidos e
   comparar com o comportamento esperado.
8. **Contrato entre clientes e servidor** (COV-05). Os mesmos JSONs de exemplo
   validados pelo servidor Python, pelos tipos do Hub e pelo parser Kotlin
   pegam divergência de campo antes do usuário.

## Evidência por entrega

Registre SHA, ambiente, comandos, contagens cobertas/instrumentadas por arquivo
e componente, LCOV/summary e duração. Teste novo entra no runner normal (gate
do PR) e no coletor de cobertura. Rode os gates da área alterada antes do push.

Use diretórios temporários, SQLite descartável, portas efêmeras e processos
isolados. Não altere `HOME`/XDG do processo principal nem toque no backend de
produção do homelab. Nenhuma credencial externa é necessária: fontes, EPG e
streams de teste são sintéticos. Testes nativos e validação visual em
dispositivo são evidências distintas.

```bash
tools/coverage/coverage_python.sh coverage/python
tools/coverage/coverage_hub.sh coverage/hub
tools/coverage/coverage_android.sh coverage/android
python3 tools/coverage/coverage_report.py coverage/site \
  coverage/python/python.lcov coverage/hub/lcov.info@apps/hub \
  coverage/android/android-unit.xml
python3 tools/coverage/coverage_ratchet.py check --floors tools/coverage/floors.json \
  --summary coverage/site/summary.json --lcov coverage/site/merged.lcov --diff-base origin/main
```

O relatório completo é a referência das metas. Relatório focado serve para
diagnosticar arquivos; não comprova piso de componente. Coletor que falhou
deixa o componente sem evidência atual, mesmo que um badge antigo exista.
