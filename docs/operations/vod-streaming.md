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
local e pode conter nomes privados. Sem opções de migração, o comando só lê os relatórios.

## Ativar e desfazer a separação (PIPE-03)

A ativação é manual na configuração efetiva da máquina de cálculo. Com
`sources-vod.txt` ausente, vazio ou só com comentários, o runner mantém a
cadência anterior. Não coloque listas, backups ou inventários no Git.

1. Espere um fetch completo e o merge do mesmo dia, já na versão nova.
   Confira `streamworks sources classify --json` e rode
   `streamworks sources classify --dry-run` no ambiente dos jobs. O ensaio
   mostra em `move` as linhas candidatas sem baixar ou mover nada. O manifesto
   liga URL por SHA-256, revisão do texto, versão e hash do arquivo às
   contagens. Recuperação, limite de bytes, arquivo deduplicado entre fontes
   e amostra vazia não habilitam a mudança. O nome de uma descoberta não
   basta. Ela passa pela medição no primeiro merge e só linhas configuradas
   em `sources.txt` podem ser movidas.
2. Confira os candidatos e o espaço para as duas listas intermediárias.
   `streamworks sources classify --apply` usa o lock global dos jobs.
   Reprocessa os arquivos íntegros locais e exige as mesmas contagens antes
   de transferir. Se a heurística de nome do player divergir da medição,
   a transferência para. Os backups de ambas as listas ficam em
   `data/vod-sources/backup-*/` (diretório 0700, arquivos 0600).
   O destino recebe primeiro as linhas completas. Em caso de interrupção,
   repita o comando para concluir sem duplicar.
3. O daily e o full incorporam os canais do último inventário semanal.
   O runner de VOD executa `streamworks cli sources fetch-vod` sob o lock,
   baixa apenas a lista semanal e combina seus filmes e séries com os das
   mistas do daily. A coleta é sequencial, sem fallback de cache ou espelho.
   A fonte que falha, vem truncada ou sem VOD conserva a última coleta dela,
   com aviso no log. O lote só é cancelado quando nenhuma fonte responde.
   `data/vod-sources/current.json` aponta para as duas metades da geração.
   Uma fonte incluída direto na lista semanal fica fora do daily, com aviso,
   até a primeira coleta.
4. Compare os canais e títulos exclusivos nas duas publicações antes de
   encerrar a migração. A identidade por origem permanece no M3U. O carry
   e as travas de publicação continuam usando o inventário combinado.
   `streamworks quarantine-check --vod` lê
   `data/vod-validated/AAAA-MM-DD/sources.json`. O padrão exige oito testes
   frescos e taxa inferior a 10%. Ajuste com `--vod-min-total` e
   `--min-success-pct`. A opção `--trend` compara a média das taxas de pelo
   menos quatro dias elegíveis na janela. Presumidos, cache e pulados não
   contam como testes. Com `--apply` só a lista semanal é comentada.
5. Para desfazer, sob o mesmo lock, restaure primeiro `sources.txt` e depois
   `sources-vod.txt` do backup anterior à mudança. Se o destino não existia,
   a cópia vazia o desativa. Preserve edições posteriores ao reconciliar.
   Faça um novo daily completo antes da próxima validação de VOD.

No Hub, **Configurações → Fontes** separa a lista de todo run da lista semanal
do Cinema e mostra o tipo medido de cada fonte (canais, misto ou Cinema), com
filtro. O tipo vem da medição mais recente dos últimos sete relatórios de merge
ou da coleta semanal, nunca do nome. Uma fonte criada em cada lista vai para o
arquivo dela, e a mesma URL não pode ficar ativa nas duas.

## Desenho da migração (PIPE-03)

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
5. O Hub usa `GET /api/config-items` com `kind=sources` ou `vod_sources`, com
   `type`, `linear`, `vod` e `measured_at` em cada item. O tipo medido e o
   arquivo de coleta são independentes. As escritas passam pela mesma
   validação, revisão e auditoria das outras listas.
6. Exercitar 89%, 90%, 100%, arquivos ausentes, repetição, recuperação entre
   escritas, descoberta duplicada, falha semanal e migração com positivos
   exclusivos. Comparar identidades e títulos nas duas publicações e testar
   retenção, prazo do carry, prova de morte e as travas antes de ativar.

## Reteste diário do Cinema

O job de VOD é semanal e aceita por amostra a maior parte dos endereços. Sem
outro teste, um filme que sai do ar fica no Cinema até o run seguinte. O daily
roda `streamworks vod-recheck` no fim, com três conjuntos:

- as fontes visíveis dos 1.000 filmes publicados com mais votos no TMDB;
- os filmes e episódios cuja reprodução falhou nos últimos 7 dias. O servidor
  registra só o hash do endereço;
- o que falhou no reteste anterior, até responder.

O histórico assistido não entra: ele fica no servidor que atende os aparelhos.

Fonte que falha em dois dias diferentes, sem abrir entre eles, deixa de ser
oferecida. Filme sem nenhuma fonte viva some da lista, e episódio some da
temporada. Os dois voltam no primeiro teste em que abrirem. Um favorito
continua abrindo, com todas as fontes. Host pulado ou resposta 429 não conta
como falha. Se mais da metade falhar de uma vez, o problema é a rede local e
nada muda.

O teste cobre cerca de 1% das fontes, mas uma conta de painel que cai leva
centenas de milhares delas. Por isso o reteste também julga a **origem**: host
e conta, separados por filme e episódio.

- Origem com 95% ou mais de falha em pelo menos 20 testes está fora do ar. Se os
  filmes de uma conta caem, os episódios dela ganham uma amostra de 20 em vez
  de herdar o resultado.
- No primeiro dia, as fontes dela somem só dos títulos que têm outra viva. O
  player deixa de começar por uma fonte que falha, e nada sai do Cinema.
- No segundo dia somem todas, com os filmes e as séries que só tinham essa
  origem. Um teste com resposta boa traz tudo de volta.
- A trava de rede local olha as outras origens. Uma conta grande fora do ar não
  impede o reteste, desde que 50 endereços de outras sirvam de testemunha.

O banco publicado não é alterado. O resultado é `playlists/vod-dead.json`, com
ids, datas e o hash das origens, sem endereço, e a publicação o leva ao host. A lista só vale para
a geração em que foi medida. O run semanal recebe os hashes por
`data/vod-recheck/recheck.txt`, testa cada endereço e decide de novo.

`STREAMWORKS_VOD_RECHECK_TITLES` muda a quantidade de filmes, e 0 desliga. Para
voltar atrás na hora, apague `vod-dead.json` nas duas máquinas.
