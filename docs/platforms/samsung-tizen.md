# StreamWorks na Samsung Q80AA

O cliente em `apps/tizen/` gera um módulo TizenBrew e um widget completo
para assinatura local. A versão 0.1.0 é de desenvolvimento. A publicação e
os testes em TV física ficam separados do build. Este build local não publica o StreamWorks
na loja Samsung ou no registro npm.

## Qual caminho usar

**Para instalar em casa sem publicar**, use o widget. A interface, o player
e o hls.js ficam no pacote. O catálogo e a mídia precisam de rede.
**Para atualizar pelo TizenBrew**, use o módulo depois que estiver publicado.
Ambos usam a mesma tela e os mesmos comandos.

A Q80AA de 2021 tem como referência o [motor Chromium M76 do Tizen 6.0](https://developer.samsung.com/smarttv/develop/specifications/web-engine-specifications.html).
A interface usa JavaScript clássico, oito cards por página, dimensões
proporcionais a 1920×1080 e foco explícito. O Hub completo depende de um
motor mais recente. Um carregador remoto acrescentaria dependência de outra
página para abrir os ajustes e diagnosticar falhas. Por isso o widget inclui
a interface inteira. Não há scripts de CDN dentro dela.

## Antes de sair do computador

Na raiz, com Node 24 ou 26, FFmpeg, zip, unzip, tar e Caddy ou Docker, rode os comandos abaixo. O módulo usa
o hls.js do lock do Hub. O teste reutiliza o renderer compilado da fixture
do Control Room e precisa das dependências Python de desenvolvimento.

```bash
(cd apps/hub && bun install --frozen-lockfile && npm run build && ./node_modules/.bin/playwright install chromium)
tools/tizen_device.sh build
tools/tizen_device.sh test
```

O build cria `build/tizen/module/`, `build/tizen/widget/` e dois arquivos
em `build/tizen/release/`. No [CI](https://github.com/bernardopg/streamworks/actions/workflows/ci.yml),
abra a execução do commit desejado e baixe `streamworks-tizen` em **Artifacts**
após o grupo `demais` passar. Extraia o arquivo do GitHub uma vez.

| Arquivo | Uso |
| --- | --- |
| `StreamWorks-Tizen-widget.zip` | Widget com `config.xml` na raiz, pronto para a assinatura Samsung. |
| `StreamWorks-TizenBrew.tgz` | Módulo npm para o responsável pela publicação. |

A versão 1.29.0 não inclui esses arquivos. Quando disponíveis em uma
[release](https://github.com/bernardopg/streamworks/releases), confira as
[assinaturas GPG e as somas](../ci-cd-release.md#artefatos) antes de usar.
Para empacotar o ZIP já verificado, a partir da pasta que contém o ZIP e
com a CLI no PATH, use um diretório novo e o perfil cadastrado para a TV.

```bash
destino=$(mktemp -d)
unzip -q StreamWorks-Tizen-widget.zip -d "$destino/app"
tizen package -t wgt -s "$TIZEN_PROFILE" -o "$destino" -- "$destino/app"
# Só em casa, após configurar o IP da TV e o modo desenvolvedor
tools/tizen_device.sh install "$destino/StreamWorks.wgt"
```

Aponte para o script do checkout se estiver fora da raiz do projeto.
O pacote instalável termina em `.wgt`. Renomear o ZIP não cria as assinaturas.

Não inclua o perfil Samsung, tokens, capturas ou o widget assinado no CI.
Em outra máquina, instale o Tizen Studio com CLI, TV Extensions, Certificate
Manager e Samsung Certificate Extension pelo Package Manager. O comando
`doctor` exibe as versões e os perfis locais, sem acessar a TV.

## Instalar o widget em casa

Na máquina preparada, com a TV ligada e o modo desenvolvedor configurado
para o IP atual do computador, rode **`tools/tizen_device.sh setup`**.
O assistente solicita o IP da TV, mostra o DUID localmente, abre o gerenciador
para você criar o perfil Samsung e instala o widget após a assinatura.
Use `install` nas próximas vezes. O fluxo guiado depende da validação física.

Para fazer cada etapa separadamente, siga este roteiro.

1. Use a mesma rede local para a TV e o computador. Em Apps, abra o teclado
   numérico do controle e digite `12345`. Confirme o modo desenvolvedor e o
   IPv4 **atual do computador**. Reinicie a TV se tiver mudado esse ajuste.
   Consulte [Conexão entre TV e SDK](https://developer.samsung.com/smarttv/develop/getting-started/using-sdk/tv-device.html).
2. Use `~/.config/streamworks/tizen/device.env` com permissão 600.
   Se ainda não existir, copie `tools/tizen_device.env.example`. Descomente
   e preencha `TIZEN_TV_IP` com o IPv4 **da TV**. Opcionalmente defina
   `TIZEN_SDK` como a raiz do SDK. Este é um arquivo shell local de confiança.
3. Rode `tools/tizen_device.sh connect` e `tools/tizen_device.sh duid`.
   Mantenha o resultado privado. Abra `tools/tizen_device.sh certificates`.
   No ambiente local preparado para este projeto, a primeira execução oferece
   os termos da extensão Samsung 2.0.75 antes de ativá-la. Se a licença
   não for aceita, a extensão continua desativada.
4. No gerenciador, crie um perfil **Samsung → TV**, autor e distribuidor,
   com sua conta Samsung e o DUID da TV. Guarde uma cópia protegida do
   certificado de autor. Veja o [guia da Samsung](https://developer.samsung.com/smarttv/develop/getting-started/setting-up-sdk/creating-certificates.html).
   Se necessário, use **Permit to install applications** no Device Manager.
   Defina `TIZEN_PROFILE` no arquivo local com o nome do perfil exibido por
   `tools/tizen_device.sh doctor`. Não coloque a senha no arquivo.
5. Execute **`tools/tizen_device.sh install`**. O script monta, assina em
   pasta temporária, verifica o ID e a presença dos dois arquivos de
   assinatura, instala e abre só no serial configurado. A TV ainda precisa
   validar a cadeia, o distribuidor e o DUID. O perfil padrão da CLI serve
   apenas no emulador. Um código de saída zero da CLI não garante assinatura.

Use `package` para só assinar e `install caminho/StreamWorks.wgt` para instalar
um pacote próprio já assinado. Atualize com o mesmo autor e ID, aumentando a
versão em `config.xml` e `package.json`. Guarde o pacote anterior e o perfil.
Para reverter, reinstale uma versão compatível assinada pelo mesmo autor.
Se a TV exigir remoção, `tools/tizen_device.sh uninstall` pode apagar os
favoritos e o progresso locais. O script nunca desinstala por conta própria.

## Distribuir pelo TizenBrew

O [formato oficial do módulo](https://github.com/reisxd/TizenBrew/blob/main/docs/MODULES.md)
usa `packageType: app`, `appPath: web/index.html` e oito teclas de mídia.
O [carregador](https://github.com/reisxd/TizenBrew/blob/main/tizenbrew-app/TizenBrew/service-nextgen/service/utils/moduleLoader.js)
busca o manifesto na raiz do pacote e serve o app pelo loopback da TV.
O repositório inteiro do StreamWorks e um arquivo local solto não são
endereços de módulos.

1. Confira o conteúdo com `npm publish --dry-run --ignore-scripts --access public build/tizen/release/StreamWorks-TizenBrew.tgz`
   em uma saída com uma única versão. Para publicar, o responsável precisa
   ter acesso ao escopo npm, revisar o conteúdo e autorizar a publicação.
   Use o arquivo da versão escolhida, nunca a raiz do projeto.
2. Depois da publicação, instale ou abra o [TizenBrew](https://github.com/reisxd/TizenBrew/blob/main/docs/README.md).
   No gerenciador de módulos escolha npm e informe o nome publicado
   (proposto `@bernardopg/streamworks-tv`). Confira nome e versão antes de abrir.
3. Para atualizar, publique uma nova versão e recarregue os módulos. Para
   remover, exclua a entrada do gerenciador. Use apenas módulos confiáveis,
   pois o carregador compartilha a origem entre eles.

A Samsung Apps tem outro processo no [TV Seller Office](https://seller.samsungapps.com/).
Uma eventual submissão exige verificar direitos do catálogo, política de
privacidade, materiais de loja, conta de teste e certificação. Esta entrega
não envia nenhum desses itens.

## Conectar e assistir

Digite a origem do Control Room na LAN de confiança ou a URL HTTPS do gateway
com o sufixo `/catalog`. Use token de aparelho com escopo `catalog`. Sem token,
apenas o servidor configurado para leitura aberta funciona. Não exponha o
Control Room na internet. HTTP local não cifra o tráfego. Prefira HTTPS para
credenciais. O endereço, os favoritos de canais e até 150 posições de VOD
ficam locais. O token precisa ser digitado novamente após encerrar o app.
O player e os logos não recebem o bearer.

O servidor precisa publicar `/api/catalog-v3/manifest` e suas partes gzip.
Um servidor antigo sem v3 precisa atualizar o catálogo. No gateway, VOD
requer a configuração de `deploy/docker/Caddyfile` desta versão. Ela
responde ao preflight das leituras de filmes, séries e episódios e mantém
o bearer obrigatório no modo protegido. Não publica o relay na internet.
A alteração no repositório só entra em operação depois do deploy do gateway.

| Controle | Ação |
| --- | --- |
| Setas, OK e Voltar | Navegar, escolher e retornar com o foco anterior |
| Dígitos | Buscar pelo nome do canal, inclusive sem acentos |
| CH +/− | Mudar de página na lista ou de canal no player |
| OK, Play/Pause, Stop | Pausar, retomar ou fechar o player |
| ←/→ ou rebobinar/avançar | Pular 10 s no VOD |
| ↑ e ↓ durante o vídeo | Alternar áudio e legendas no AVPlay quando o formato permitir |

Na ficha, selecione a variante desejada ou favorite o canal. As alternativas
permanecem na mesma edição nacional. O cliente tenta [AVPlay](https://developer.samsung.com/smarttv/develop/guides/multimedia/media-playback/using-avplay.html),
relay local quando disponível e vídeo HTML5 com hls.js para HLS sem suporte
nativo. O player usa `USER_AGENT` da [API Samsung](https://developer.samsung.com/smarttv/develop/api-references/samsung-product-api-references/avplay-api.html).
Fontes que exigem outros cabeçalhos, como Referer, podem depender de outra
variante. O relay atual não injeta cabeçalhos arbitrários. Nem todos os
formatos permitem trocar faixa. A suspensão fecha o decodificador. Ao
voltar, o ao vivo reabre a origem e o VOD tenta retomar a posição.

## Diagnóstico e E2E

Em **Ajustes → Diagnóstico**, confira motor, AVPlay, MSE, canais e últimos
eventos. O tempo até o primeiro avanço do relógio é um indicador.
Confirme imagem e som na tela. O histórico omite endereços e credenciais.

- Sem catálogo, confira endereço, rede e publicação v3. Em 401/403, confira
  o escopo e a validade do token. Se só o VOD falhar, verifique o preflight
  pelo gateway e se o snapshot VOD está publicado.
- Para inspecionar o widget, feche-o e rode `tools/tizen_device.sh debug`.
  Use a porta devolvida pelo SDB no Web Inspector compatível com a TV.
  Se necessário, adicione o alvo em `chrome://inspect/#devices`. Veja Console,
  Network, Memory e a sequência de callbacks. `tools/tizen_device.sh logs`
  mostra o dlog se o firmware autorizar. Não compartilhe logs brutos,
  cabeçalhos, histórico de rede, capturas com dados privados ou identificadores.
- Na máquina de desenvolvimento, `TV_RECORD=1 tools/tizen_device.sh test`
  grava WebM e PNG em `build/tizen/`. O script usa Caddy local, `TV_CADDY`
  ou uma cópia da imagem pinada em Docker. Chromium roda o widget via
  arquivo e o módulo com a origem do TizenBrew. Os testes usam Control Room
  temporário, VOD SQLite, catálogo gzip e mídia FFmpeg sintética. O teste
  HLS provoca uma falha direta e exige vídeo decodificado via relay.
  O teste do instalador usa executáveis substitutos. AVPlay e as temporadas
  são simulados. A gravação do Playwright a 25 fps não mede a fluidez da TV.
- Na Q80AA, use uma instância isolada acessível pela TV e mídia de teste
  autorizada. Registre firmware, motor, versão, caminho de instalação e
  tempos de início sem identificadores. Teste sinal ausente, token revogado,
  teclado, Voltar em cada nível, foco, áudio, legenda, TS, HLS e HEVC.
  Faça 20 trocas, três VODs com seek, suspensão e retorno, depois duas horas
  de live. Compare memória inicial, após as trocas e no fim. Confira a
  persistência dos favoritos e do app após desligamento completo, atualização
  e remoção. Registre evidências em [TZN-06](../../.tasks/tizen/TZN-06-q80aa-validation.md).
