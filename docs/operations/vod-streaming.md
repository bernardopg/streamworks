# Inventário semanal de VOD

Com `IPTV_MERGE_SPLIT_VOD=1` e `IPTV_CATALOG_PERSIST_VOD=0`, o merge
escreve a primeira ocorrência de cada identidade em `vod-merged.m3u`.
O índice de hashes BLAKE2b de 8 bytes fica no volume de dados. O merge
continua respeitando as exceções de deduplicação por host. A configuração
de persistência integral de origens mantém o fluxo legado do merge.

O normalize deduplica canais e VOD no mesmo índice antes da separação.
O inventário usa um índice por grupo de origem, fonte, título em minúsculas
e URL, com desempate por ordem de chegada. A leitura pode ser repetida para
calcular o digest incremental, escrever a playlist e gerar a cópia datada.
O job semanal por amostragem também usa disco para contas, reservatórios,
rechecagens, resultados e identidades do carry. Cada lote HTTP recebe no
máximo 2.000 endereços. A validação exaustiva manual segue outro caminho.

Reserve espaço no volume de dados para o SQLite temporário, além dos M3U,
do cache e do catálogo publicado. Os diretórios privados `.vod-*` contêm
URLs de reprodução e são removidos ao sair da etapa. Depois de um SIGKILL,
confirme que nenhum job está usando o diretório antes de remover uma sobra.
Não copie esses arquivos para relatórios.

## Classificação local das fontes

Use `streamworks sources classify` ou `streamworks sources classify --json`.
O comando lê o último relatório de merge disponível. O nome exibido é o
do arquivo sem extensão. A contagem considera as entradas lidas antes da
deduplicação, até o limite configurado por fonte, mesmo com a separação
de VOD desativada.

Arquivos com pelo menos 90% de VOD ficam em `vod`. Os demais com algum VOD
ficam em `mixed` e os que só têm canais ficam em `linear`. Arquivos vazios
ou sem contagens em relatórios antigos ficam em `unknown`. O relatório é
local e pode conter nomes privados. O comando não altera configurações,
não faz downloads e não aceita `--apply`.

## Plano de migração das fontes (PIPE-03, ainda sem ativação)

1. Relacionar o arquivo ao identificador da linha no manifesto de fetch, com hash da
   configuração e da origem. Recusar correspondência ambígua, amostra
   truncada, vazia, antiga ou recuperada de cache. A primeira coleta de
   uma descoberta gera a mesma medição. Nome e grupo não decidem a mudança.
2. O relatório identifica fontes com predominância de VOD
   quando `10 * vod >= 9 * (linear + vod)`. Antes de aplicar, conferir outra
   vez a revisão dos dois arquivos sob o lock dos jobs. Gravar backups
   privados, preservar linhas e comentários, gravar primeiro o destino
   `sources-vod.txt` e só depois retirar da origem `sources.txt`. Uma
   interrupção deve permitir retomar sem duplicação. Manter o formato
   completo, inclusive modo e espelho. Não aplicar se faltar prova de
   preservação dos canais da minoria linear.
3. Antes de retirar uma fonte mista, ensaiar a coleta semanal em diretórios
   próprios de raw, cache, relatórios e saúde. Publicar localmente dois
   intermediários íntegros sob o lock global. O semanal combina seu VOD com
   o último inventário das mistas do daily. O daily e o full incorporam os
   canais do último intermediário semanal e excluem do fetch as origens
   transferidas, inclusive redescobertas. Sem arquivo de destino ativo,
   conservar o fluxo atual. Falha de coleta não substitui a última geração.
4. Manter a identidade anterior ao mover. Confrontar os dois manifestos
   antes de classificar ausência. Uma transferência não inicia o prazo
   de carry nem prova morte. Só uma validação real alimenta a saúde da
   origem. Gravar por fonte os resultados medidos, presumidos e pulados
   separadamente. Aplicar limites de amostra e taxa próprios em
   `suggest_quarantine*` e restringir a escrita à lista correspondente.
5. Propor ao Hub `GET /api/sources?type=stream|vod|mixed` com `id`, `name`,
   `type`, `file`, `linear`, `vod`, `measured_at`, `tested`, `valid`,
   `assumed`, `quarantined` e revisão. O tipo medido e o arquivo de coleta
   são independentes. Em `POST /api/sources`, validar o destino e exigir
   revisão para alterações. Nunca devolver credenciais no relatório.
6. Exercitar 89%, 90%, 100%, arquivos ausentes, repetição, recuperação entre
   escritas, descoberta duplicada, falha semanal e migração com positivos
   exclusivos. Comparar identidades e títulos nas duas publicações e testar
   retenção, prazo do carry, prova de morte e as travas antes de ativar.
