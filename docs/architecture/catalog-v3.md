# ADR · Entrega v3 do catálogo linear

Proposta de 26/12/2026 para [AUD-39](../../.tasks/audit/AUD-39-delivery-contract-v3.md).
O servidor anuncia `catalog_snapshot_v3` em `/api/state` e mantém os contratos anteriores.

## Decisão e evidência

Gerar no cálculo até **16 partes de um único tipo**, com todas as variantes e
logos junto ao card. Uma alteração de nome, saúde, URL ou cabeçalho invalida
uma parte. Trocar a chave pode atingir duas. Trocar só o run preserva todas.
O servidor de publicação precisa apenas autenticar e servir arquivos estáticos.

A [auditoria de dezembro](pipeline-audit-2026-12-10.md) dimensionou a entrega
para dezenas de milhares de cards. Desde então, filmes passaram ao VOD e as
rotas do índice já atendem consultas paginadas. A cópia local de 25/12 tinha
7.310 cards e 16.431 variantes após juntar cópias, das quais 9.861 estavam
funcionando e 310 instáveis. A consulta padrão contou 5.428 cards. As abas e
contagens geradas coincidiram com as da rota do índice nessa cópia.

Medição local em Linux, CPython 3.11.18, base `d029d406` com o gerador novo.
Copiamos o SQLite antes de abri-lo em modo de leitura. Cada linha usa um
processo novo, saída vazia, uma execução de `build` cronometrada com
`perf_counter` e pico RSS do processo até seu retorno (`ru_maxrss`).
Variamos apenas o número de partes ou o escopo. Os bytes incluem gzip
nível 6 e manifesto sem compressão, sem cabeçalhos HTTP.

| Escopo e partes | Manifesto (B) | Partes gzip (B) | Sync completo (B) | Delta (B) | Tempo (s) | RSS (KiB) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Global, 1 | 1.313 | 1.286.354 | 1.287.667 | 1.287.668 | 1,060 | 138.440 |
| Global, 16 | 3.057 | 1.501.364 | 1.504.421 | 91.624 | 1,225 | 34.316 |
| Global, 64 | 8.669 | 1.654.516 | 1.663.185 | 28.953 | 1,049 | 28.228 |
| Brasil, 16 | 3.059 | 1.403.855 | 1.406.914 | — | 1,366 | 33.284 |

Bytes gzip por parte, em ordem de bucket, de 0 a 15.

| Escopo | 0–3 | 4–7 | 8–11 | 12–15 |
| --- | --- | --- | --- | --- |
| Global | 108072, 95358, 98302, 86375 | 94384, 90515, 92429, 95656 | 83953, 98892, 84935, 97691 | 90214, 88565, 100118, 95905 |
| Brasil | 100607, 88903, 90082, 80852 | 86872, 84077, 88533, 90493 | 78217, 91474, 79806, 92337 | 85466, 85147, 91387, 89602 |

Havia um único índice disponível. O delta simula acrescentar um caractere
ao nome do primeiro card por chave em uma segunda cópia e baixar o manifesto
e os hashes ausentes. Com 16 partes mudou só o bucket 13. Saúde ou URLs que
mudem em massa podem invalidar tudo, e é o que acontece: em 27/12, entre dois
runs diários reais, 85% dos cards ficaram iguais e mesmo assim as 16 partes
mudaram. Com 64 ou 256 baldes também mudariam todas ou quase todas, com 11% a
27% mais bytes. O sync diário é o catálogo inteiro, 1,32 MiB
([AUD-14](../../.tasks/audit/AUD-14-chunk-delta-illusory.md)). Os 1,43 MiB globais ficam abaixo de 6 MiB nesta
escala. A meta para 75 mil canais continua sem prova. Uma resposta 304 teria
zero bytes de corpo. Os cerca de 300 bytes de cabeçalhos, o custo HTTP e a
ausência de processamento do catálogo no host ainda precisam de medição.

### Alternativas

- Um arquivo economiza bytes no primeiro acesso, mas exige baixar tudo de
  novo a cada edição. Com 64 partes o delta isolado economizou 62.671 bytes
  frente a 16, ao custo de 48 requisições extras na primeira carga e 158.764
  bytes a mais. Com a frequência real de mudanças (27/12), 64 partes baixam
  mais por dia, não menos.
- Separar cards, variantes, logos e títulos VOD exigiria junções e versões
  coordenadas. O gzip já comprime repetições e todas as fontes cabem sem
  corte de três por card. O índice linear não contém o catálogo do Cinema.
  Manter o VOD na API própria e tratar títulos offline como entrega separada.
- Adiar SQLite, Paging e FTS4 no Android. Os 9.327.920 bytes de JSON global
  podem ser lidos uma parte por vez do cache local. Usar as rotas do índice
  para paginação online. Medir abertura, busca e PSS na TV física antes de
  encerrar AUD-15. Se a home local exceder 1 s ou o PSS atingir 100 MB,
  testar ingestão por lote em SQLite. RSS do gerador não mede heap Android.
  Medido em 2026-12-27 na caixa de 1 GB: home em 0,8 s e PSS de 77 a 81 MB.
  O SQLite não entra e a AUD-15 fechou.

## Formato streamworks_catalog_v3

JSON UTF-8 sem BOM nem quebra final, objetos com chaves ordenadas, separadores
compactos, Unicode sem escape quando possível. Os leitores validam os bytes
originais antes de interpretar o JSON. Campos adicionais podem ser ignorados.
Mudança incompatível exige outra versão.

### Manifesto

`manifest.json` é o único ponteiro mutável de cada escopo.

| Campo | Tipo e regra |
| --- | --- |
| `contract` | Texto fixo `streamworks_catalog_v3`. |
| `run_id` | Texto não vazio do índice. Não entra nas partes nem compõe caminhos. |
| `country` | Texto vazio para o mundo ou duas letras ASCII maiúsculas. |
| `tabs` | Lista ordenada de objetos com `slug` e `title` textuais e `count` inteiro. |
| `working` | Lista de códigos de saúde aceitos por padrão, hoje `ok` e `instavel`. |
| `health` | Mapa de código para rótulo do índice, incluindo `nao_testado`, `descansando` e `falhou`. |
| `qualities` | Lista em ordem preferencial do índice, 4K, FHD, HD e SD. |
| `parts` | Lista não vazia em ordem crescente de `bucket`, sem repetir nem listar vazios. |
| `parts[].bucket` | Inteiro de 0 a 15, primeiro byte sem sinal do SHA-256 da chave UTF-8 módulo 16. |
| `parts[].sha256` | 64 dígitos hexadecimais minúsculos do JSON descomprimido, como no v2. |
| `parts[].bytes` | Comprimento inteiro desse mesmo JSON em bytes. |
| `parts[].cards` | Quantidade inteira de cards na parte. |

As abas são filtros sobre cards livres com ao menos uma variante em `working`.
`destaque` reserva 24 posições como na rota global, com até quatro cards com
logo por gênero da vitrine. A seleção efetiva pode ser menor. Seguem os
gêneros não vazios de `channel_index.GENRES` com filtro `genre == slug`.
`todos` dispensa esse filtro. Cada card conta uma vez. O cliente reaplica
restrições de perfil e filtros de variante antes de contar ou tocar.

### Parte e recorte

O arquivo `<sha256>.json.gz` contém um objeto com `bucket` igual ao descritor
e `cards` em ordem binária crescente de chave. Essa ordem estabiliza os bytes.
A apresentação continua seguindo a ordenação do índice.

| Campo do card | Significado |
| --- | --- |
| `key` | Identificador textual opaco, incluindo a edição quando presente. |
| `name`, `brand` | Nome exibido e emissora, textos. |
| `genre`, `sports` | Slug de categoria e lista de modalidades textuais. |
| `adult` | Booleano de classificação +18. |
| `logo`, `logo_candidates` | URL textual ou vazio e lista ordenada de alternativas. Na ausência, consultar o logo da primeira variante. |
| `variants` | Lista não vazia na ordem gravada pelo construtor do índice. |

Cada variante preserva os campos abaixo.

| Campo | Significado |
| --- | --- |
| `id`, `title`, `label` | Identificador da fonte, título e rótulo do seletor, textos. |
| `url`, `headers` | URL de reprodução e mapa de nomes para valores textuais de requisição, inclusive mapa vazio. |
| `source`, `tvg_id`, `logo` | Origem, referência do guia e URL de logo, textos que podem ser vazios. |
| `country`, `quality`, `format` | Edição, qualidade e formato textuais. País vazio indica edição desconhecida. |
| `health`, `reason` | Código de saúde e motivo textual, possivelmente vazio. |
| `copies` | Inteiro opcional de cópias agrupadas. Ausência equivale a uma. |

O recorte de entrega segue o v2. Exige ao menos uma variante do país e
retém primeiro essas variantes e depois as sem país, preservando a ordem
dentro de cada grupo. Não há truncamento anterior. Um país sem cards falha
sem publicar manifesto vazio. O filtro interativo no catálogo global pode
priorizar uma edição mantendo outras, como na consulta do índice. A primeira
variante após os filtros é a primária. Não reclassificar pela extensão ou nome.

## Geração, integridade e publicação

```sh
python src/catalog_v3.py --index data/channel_index.db
python src/catalog_v3.py --index data/channel_index.db --verify
python src/catalog_v3.py --index data/channel_index.db --country BR
```

Saída padrão ao lado do índice em `catalog-v3/` ou `catalog-v3/BR/`.
`--output` substitui o diretório final, exclusivo por escopo. Usar um escritor
por diretório. O gerador lê uma transação SQLite em modo somente leitura,
ordena chaves e materializa um bucket por vez. Gzip com nível 6 e `mtime=0`
retira o relógio do resultado. Fixar Python e zlib para repetir também os
bytes comprimidos entre máquinas. O digest independe do compressor.

O gerador compara objetos existentes sem reescrevê-los e publica novos por
troca atômica no mesmo diretório. Troca o manifesto por último, só quando
mudou. Uma interrupção pode deixar partes órfãs. Manter as anteriores até
expirar a janela de consumo e rollback. `--verify` recompõe o resultado do
índice, confere manifesto e conteúdo descomprimido de cada parte sem gravar,
e sai com 2 diante de erro. Os [vetores](../../tests/fixtures/catalog_v3/)
guardam o manifesto e JSONs descomprimidos por número de bucket para testes
nas três linguagens. O teste Python compara os bytes com uma geração nova.

O Control Room atende GET e HEAD em `/api/catalog-v3/manifest` e
`/api/catalog-v3/parts/<sha256>`. Repetir `?country=XX` em ambas as rotas.
Sem manifesto do run ou do país, 404 permite voltar ao v2. Só as partes
também são procuradas nos snapshots retidos do mesmo escopo. Se uma parte
já expirou, buscar de novo o manifesto sem condição. Enviar explicitamente
`Accept-Encoding: gzip` nas partes ou o servidor responde 406.
A capacidade indica suporte no servidor, sem garantir pacote ou rota no gateway.
Acesso externo requer HTTPS com token de aparelho em Authorization, inclusive
para partes e respostas condicionais. Restringir leitura ao serviço, sem
listagem nem logs de URLs de origem ou cabeçalhos. Garantir que o perfil
possa receber todo o escopo, inclusive conteúdo adulto, antes de liberá-lo.
País é seleção de conteúdo, não autorização. Não encaminhar o token do
catálogo às origens. Tratar os headers da variante como dados da origem,
sem propagá-los a outro domínio em redirecionamentos.

Servir o manifesto com `Cache-Control: private, no-cache` e ETag do conteúdo
por escopo. Revalidar com If-None-Match. Servir os objetos gzip diretamente
com `Content-Type: application/json`, `Content-Encoding: gzip` e
`Cache-Control: private, max-age=31536000, immutable`, sem recomprimir.
Validar contrato, escopo, limites locais, tamanho, digest e contagens antes
de trocar a geração ativa. Descomprimir uma única vez. Hash detecta corrupção,
a autenticidade depende do transporte autenticado.

## Migração e desligamento

1. Incluir o diretório no pacote do run, publicar partes antes do manifesto
   e medir 304, transferência, CPU e churn entre runs. Manter v1 e v2.
2. Hub desktop e PWA validam os vetores TypeScript e adotam as abas, com
   cache privado por conta e escopo. Desktop usa reprodução direta. A PWA
   tenta HTTPS com CORS, inclusive para logos, e mantém os
   [fallbacks de playback](playback.md) quando a origem ou os headers exigirem.
3. Android valida os mesmos vetores em Kotlin e baixa apenas hashes ausentes
   para cache privado. Vincular ETag à conta, ao escopo e à geração completa.
   Preservar favoritos por chave e ID. Limpar o cache ao sair da conta.
   Se o país estiver indisponível, oferecer o global autorizado. Se faltar
   suporte ao v3, usar o fluxo v2/v1 existente. Em corrupção, manter a última
   geração íntegra e sinalizar erro. Nunca aceitar 304 sem cache completo.
4. Comparar abas, fontes e reprodução nos três clientes. Após a versão
   mínima suportar v3 e a telemetria confirmar o fim do uso legado, retirar
   `/api/catalog-snapshot` e `/api/catalog-v2/*`, depois os caches antigos.
   Até lá, permitir rollback por cliente e por pacote.
