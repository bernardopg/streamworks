---
id: AUD-09
title: "Conjunto publicado não troca de uma vez"
status: Done
assignee: bernardopg
parent: AUD-00
priority: High
milestone: M13
sprint: S00
tags: [audit, alto, ops, fase-2]
related_tasks: [OPS-02, AUD-40]
last_updated: 2026-12-27
---
## Descrição

**Nível: Alto.** Durante 22 minutos por dia o host serve um índice de outro run, que não responde.

O ponteiro `current.json` troca primeiro. O `channel_index.db` e os derivados (playlist do Brasil, playlists por país) chegam num ciclo seguinte do publish, porque o post-publish roda depois.

### Evidência

Auditoria de 2026-12-10 no SHA `7490c22`. [M] é medido e [I] é inferido.

- Host em 2026-12-10: `current.json` às 04:05:04 e `channel_index.db` às 04:27:02 [M].
- `tools/ci/publish_to_host.sh:205-216` registra que índice de outro run não responde e que os derivados chegam depois [M].

### Impacto

22 min por dia com o catálogo do Hub incoerente [M].

### Abordagem correta

Gerar índice e derivados dentro do pacote do run, antes de trocar o ponteiro. O ponteiro é a última coisa a mudar.

## Passos de implementação

- [x] Post-publish escreve no diretório do snapshot, não em caminhos soltos.
- [x] Publicação só troca o ponteiro depois de copiar o pacote inteiro.
- [x] Control Room lê índice e derivados a partir do snapshot apontado.

## Critérios de aceite

### Testes

Fixtures sintéticas, sem fonte, URL ou dado do host real. Cada teste de regressão falha sem a correção.

- [x] Teste: publicação simulada em diretórios locais nunca deixa ponteiro e índice de runs diferentes.
- [x] Teste: falha no meio mantém o pacote anterior inteiro.

### Benchmark

| Métrica | Linha de base | Meta | Como medir |
|---|---|---|---|
| Janela com índice de outro run | 22 min/dia | 0 | mtimes no host após o daily |

- [x] Linha de base e resultado medidos no mesmo método, com o run de produção citado aqui.
- [x] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [x] Merge no `main` com o `CI ok` verde.

## Notas

- Fase 2 do [S00](../sprints/S00.md). Raciocínio completo em [pipeline-audit-2026-12-10.md](../../docs/architecture/pipeline-audit-2026-12-10.md).
- 2026-12-26: índice, playlists por país e auditoria nascem em
  `playlists/snapshots/<run>/derived/`. O ponteiro do servidor espera o pacote
  por até 30 minutos; falha ou atraso publica sem índice e avisa. Os caminhos
  antigos continuam gravados. A aba Operações ainda lê a cópia antiga da
  auditoria. Falta medir a janela no servidor depois de um daily.

- 2026-12-27, run `aa2266cb`: no host, `current.json`, `channel_index.db`, as playlists por país e a auditoria do run entraram no mesmo segundo (04:38:22, `ctime`). A janela com índice de outro run foi de 22 minutos para zero. O ponteiro é o último a mudar.
