# Observabilidade e diagnóstico operacional

StreamWorks separa três sinais: sucesso técnico da execução, saúde do catálogo
e saúde da infraestrutura. Uma publicação pode terminar corretamente e ainda
ser classificada como degradada quando fontes ou hosts perdem muitos streams.

## Mensagens Telegram

| Mensagem | Significado | Ação |
| --- | --- | --- |
| `Pipeline iniciado` | Lock adquirido e execução criada | Aguarde a conclusão; `/status` mostra o estágio atual. |
| `Pipeline concluído` | Snapshot publicado atomicamente | Compare funcionais, taxa e duração com a mediana. |
| `Watchdog: fonte QUEBROU` | Streak mínimo de falhas atingido | Verifique fetch, DNS e amostra antes de quarentenar. |
| `fonte voltou ao normal` | Streak de recuperação confirmado | Nenhuma ação se a fonte continua ativa. |
| `fonte em quarentena REVIVEU` | Sonda repetida passou | Revise e reative manualmente em `sources.txt`. |
| `host ... caiu` | Queda relevante de streams funcionais do host | Investigue origem, DNS, token e circuit breaker. |

O watchdog só anuncia transições. Uma fonte não deve oscilar entre quebrada e
saudável por uma única amostra: `IPTV_SOURCE_FAILURE_STREAK`,
`IPTV_SOURCE_RECOVERY_STREAK` e os streaks de quarentena controlam a histerese.

## Métricas comparativas

Use simultaneamente:

- `functional_entries`: volume publicado;
- `success_rate`: válidos sobre testados;
- `not_tested`: itens pulados por proteção/circuit breaker;
- mediana e execução anterior: tendência sem confundir outlier com regressão;
- duração por estágio: diferencia lentidão de fetch, normalize, validate e logos;
- ranking por fonte/host: localiza a origem da variação agregada;
- cobertura de logos: declaradas, acessíveis, fallback adotado e não testadas.

Uma queda de streams com aumento da taxa pode significar que um host inteiro
foi removido antes da validação. Por isso volume, taxa e `not_tested` nunca devem
ser avaliados isoladamente.

## Artefatos úteis

```text
data/reports/<data>/daily.json
data/reports/<data>/validation.json
data/reports/<data>/ranking.csv
data/reports/<data>/logo_report.json
data/performance_history.json
data/source-health-state.json
data/host_counts.json
logs/pipeline-<data>.log
logs/telegram-sent.log
playlists/current.json
playlists/snapshots/<run_id>/manifest.json
```

Relatórios e playlists podem conter metadados privados. Não os anexe a issues,
MRs ou releases sem sanitização.

`daily.json` e `run-<run_id>.json` guardam apenas o resumo de cada estágio: as
coleções por stream ficam no relatório do próprio estágio, e no lugar delas
aparece um marcador com `omitted`, `items` e `see` apontando o arquivo com o
conteúdo integral. `IPTV_DAILY_REPORT_MAX_INLINE_BYTES=0` desativa a poda.
`validation.json` segue o mesmo critério para `qos`, `predictions` e
`live_guide`, que já têm arquivo próprio no mesmo diretório.

## Diagnóstico seguro

1. Execute `streamworks stats` e confirme o `run_id`, snapshot e frescor.
2. Compare `validation.json` e `ranking.csv` com as últimas execuções.
3. Use `streamworks catalog-verify` para validar SQLite e snapshot.
4. Consulte `streamworks catalog-cutover-status --required-runs 7` antes de
   qualquer promoção.
5. Se a execução falhou antes da publicação, mantenha o ponteiro anterior; não
   copie parcialmente arquivos de staging para `current/`.
6. Reative fontes em quarentena somente após streak de revival e revisão do
   domínio/URL configurado.

## Critérios de release

Uma release só está pronta quando lint, tipos, testes Python/Hub/E2E,
auditorias, builds e pipeline da tag estão verdes. Tags publicadas são
imutáveis: uma correção posterior recebe nova versão patch.
