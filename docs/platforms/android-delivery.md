# Entrega do app Android: papéis, bancada e registro de cada tarefa

Status: aberto em 2026-12-13, quando o esforço do projeto passou para o app
Android (épicos [`ATV-00`](../../.tasks/android/ATV-00-android-tv.md) e
[`UX-00`](../../.tasks/android/UX-00-android-premium-design.md)). Este
documento define como cada tarefa do M4 é feita, revisada, testada e
registrada. Os números ficam em [android-benchmarks.md](android-benchmarks.md).

## Regras

1. **Uma tarefa por vez.** O repositório não usa worktrees, então só um
   agente escreve na árvore de trabalho. O limite de 2 tarefas `In Progress`
   do sprint continua valendo, mas a segunda só pode ser de leitura ou de
   espera (CI, medição longa).
2. **Um dono por aparelho.** A caixa de TV, o Moto G7 e o emulador têm uma
   trava cada. Quem não segura a trava não instala, não abre o app, não manda
   tecla e não mede. Só um emulador fica ligado por vez
   (skill `streamworks-android-devices`).
3. **Antes e depois no mesmo método.** A linha de base é medida no `main`
   antes da primeira linha de código, e o resultado no ramo da tarefa, com o
   mesmo script, o mesmo aparelho, build release e o painel de aparelhos
   fechado.
4. **Nada de dado real versionado.** Capturas, JSON e relatórios não levam
   host, URL de fonte, token nem serial. Fontes de teste são sintéticas.
5. **`Done` só depois do merge no `main` com o `CI ok` verde**, com o
   relatório da tarefa escrito.

## Papéis

Os papéis são de agentes diferentes para que quem escreve não aprove o
próprio trabalho. Um agente só recebe o que o papel precisa.

| Papel | Faz | Não faz | Acesso |
| --- | --- | --- | --- |
| Líder técnico | Lê a tarefa, fecha o plano, distribui o trabalho, integra, abre o PR, registra o resultado | Aprovar sozinho a própria mudança | Árvore de trabalho, Git, trava dos aparelhos |
| Implementador | Código e testes unitários da tarefa; gates da JVM | Tocar em aparelho; mexer fora do escopo da tarefa | Árvore de trabalho |
| Revisor | Lê o diff contra a tarefa e as convenções; aponta defeito com arquivo e linha | Editar código | Só leitura |
| QA | Confere cada critério de aceite contra evidência; procura caso de borda e regressão no celular | Editar código de produção | Só leitura, e os resultados da bancada |
| Testador de aparelho | Roda a bancada e o roteiro de teclas na caixa (ou no celular), captura telas, lê o diagnóstico | Editar código; usar aparelho sem a trava | Trava do aparelho |

Com um agente só (sem subagentes), os papéis viram etapas na mesma ordem, e
a revisão é feita depois dos gates, relendo o diff inteiro.

## Fluxo de uma tarefa

| # | Etapa | Dono | Saída |
| --- | --- | --- | --- |
| 1 | Planejar: ler a tarefa, o código e a linha de base; fechar o que muda e o que se mede | Líder | Plano curto nas Notas da tarefa; status `In Progress` |
| 2 | Medir o antes no `main` | Testador | `antes.json` e capturas |
| 3 | Implementar com testes | Implementador | Diff no ramo da tarefa |
| 4 | Gates locais do `AGENTS.md` para o que mudou | Implementador | Exit code 0 de cada comando |
| 5 | Revisão e QA, em paralelo (os dois só leem) | Revisor e QA | Lista de achados com gravidade |
| 6 | Corrigir os achados e repetir 4 e 5 até não sobrar achado alto ou médio | Implementador | Diff final |
| 7 | Medir o depois no ramo, em release | Testador | `depois.json` e capturas |
| 8 | Relatório antes/depois | Líder | Seção nova em `android-benchmarks.md`, gráficos e capturas |
| 9 | PR, `CI ok` verde, merge | Líder | Tarefa `Done`, quadros sincronizados |
| 10 | Memória | Líder | Decisões, armadilhas e números na memória Headroom |

A etapa 2 pode rodar enquanto a 1 termina, e a 5 roda com dois agentes ao
mesmo tempo. As demais são em série: escrevem na mesma árvore ou usam o
mesmo aparelho.

Uma tarefa volta à etapa 3 quando o depois é pior que o antes em qualquer
métrica fora da margem de ruído (±5% em memória, ±2 ms em tempo de quadro),
a menos que a troca esteja escrita e aceita na tarefa.

## Trava dos aparelhos

A trava é do `tools/android_device.sh`
([ATV-13](../../.tasks/android/ATV-13-box-bench-harness.md)):

- uma trava `flock` por alvo (`phone`, `tv`, `emulator`) em
  `$XDG_RUNTIME_DIR`. `tools/android_device.sh lock <alvo> -- <comando>`
  roda o comando como dono do aparelho; `lock-status` mostra quem segura
  cada uma;
- todo comando do script que muda o aparelho (`install`, `open`, `keys`,
  `shot`, `gfx`, `mem`, `emulator up|down`) e a bancada
  (`tools/android_bench.sh`) entram pela trava e recusam, com exit 4, se
  outro processo a segura, com o pid, o comando e a idade do dono na
  mensagem;
- a bancada segura a trava do começo ao fim, para ninguém instalar um APK no
  meio da medição;
- quem recebe a recusa espera (`lock <alvo> --wait <segundos>`) ou faz outra
  etapa; não mata o dono da trava;
- a trava é do apelido do alvo, não do serial, e fica com quem trabalha: o
  comando (ou a bancada) a segura no próprio processo, então ela não cai se
  o processo do `lock` morrer antes dele;
- o `adb` cru e o `agent-device` não conhecem a trava: quem os usa roda
  dentro de `lock <alvo> --`. Subagente só recebe tarefa de aparelho com
  essa instrução.

Regras da caixa que não mudam: só teclas (toque injetado derruba o
`system_server`), um cliente ADB pela rede por vez, e
`cmd package compile -m speed -f` depois de instalar para medir.
Na TV física API 25, a bancada confere `compilation_filter=speed` e
`status=kOatUpToDate` no pacote. Se não puder confirmar os dois, sai com
código 5 antes de abrir o app. Confira a compilação mesmo se o comando
tiver retornado sucesso. A instalação seguinte pode voltar a
`interpret-only`.

## O que se mede

| Grupo | Métrica | Como |
| --- | --- | --- |
| Abertura | A frio até a tela inicial | `am start -W` (`TotalTime`), `Displayed` e `Fully drawn` no logcat; 3 rodadas |
| Catálogo | Da tela inicial ao catálogo inteiro | Intervalo entre `home_slice_loaded` e `cache_loaded` no diagnóstico |
| Memória | PSS e heap Java ociosos na tela inicial, e PSS depois de navegar | `dumpsys meminfo` antes e depois da sequência de teclas |
| Fluidez | p50, p90, p95 e quadros lentos | `dumpsys gfxinfo` depois da sequência de teclas do plano |
| Reprodução | Tempo até o primeiro quadro, decodificador, quadros perdidos | Diagnóstico do player com stream sintético (ATV-13) |
| Disco | Tamanho dos dados do app | `du` em `files/` |
| Visual | Tela inicial, fileiras e ficha pela bancada; busca, player e configurações são capturas manuais por enquanto | `screencap` em arquivo no aparelho e `adb pull` |

Sequência de teclas do plano: baixo, baixo, direita ×4, esquerda ×4, cima,
cima, repetida até passar de 300 quadros.

`tools/android_bench.sh <phone|tv> <rótulo>` faz essa medição e grava um
`bench.json`; `tools/android_bench_report.py <antes.json> <depois.json> --out
<dir>` gera a tabela, o gráfico e a página com as capturas lado a lado
(copiadas para dentro de `<dir>`), e aponta o que piorou além da margem de
ruído e o que deixou de ser medido. A linha de reprodução ainda não é medida
pela bancada (`--play` grava `"playback": null`). Na caixa de referência,
`Displayed` e `Fully drawn` não aparecem no logcat (nível de log da ROM) e
ficam `null`; a abertura a frio é o `TotalTime`.

## Relatório de cada tarefa

Cada tarefa fechada ganha uma seção em
[android-benchmarks.md](android-benchmarks.md) com:

1. o que mudou, em uma frase, com o SHA do antes e o do depois;
2. tabela antes/depois e gráfico de barras (`docs/assets/android-bench/<data>-<tarefa>/`);
3. capturas antes e depois, lado a lado, das telas que a tarefa tocou;
4. pontos de falha encontrados (na revisão, no QA e no aparelho) e como
   cada um foi resolvido ou para qual tarefa foi;
5. melhorias possíveis que ficaram de fora;
6. o que não foi verificado.

Defeito achado por teste também vai para
[`.tasks/testing/BUGS.md`](../../.tasks/testing/BUGS.md), com o teste de
regressão.
