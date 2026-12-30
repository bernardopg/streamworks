# Hub para Windows e macOS: fazer ou não

Em 2026-12-30 o dono decidiu deixar os pacotes para Windows e macOS para
implementações futuras, sem data definida ([HUB-06](../../.tasks/hub/HUB-06-windows-macos.md)).

O Hub empacota para os dois sistemas, mas o
backend não inicia no Windows, e manter os dois exige assinatura paga e
aparelhos de teste. Quem usa Windows ou macOS já abre a mesma interface pelo
navegador, com o servidor em outra máquina ([Web e iOS](../platforms/web-ios.md)).

## Quando rever

Reveja quando um destes fatos ocorrer:

- 10 pessoas diferentes pedirem o mesmo sistema em issues, em até 6 meses;
- alguém com Windows ou macOS assumir os testes de cada release;
- o backend deixar de depender de módulos exclusivos de Unix por outro motivo.

Antes de gastar com certificado, publique uma versão de teste sem assinatura.
Se ela não chegar a 50 downloads em 60 dias, pare. Os números 10 e 50 são
proposta deste documento, não medição.

## Custo de assinatura

"Lido na página" quer dizer que a página oficial abriu em 2026-12-29. "Extrato"
quer dizer que o valor veio de uma busca limitada ao site oficial na mesma data,
porque a máquina usada não alcança o endereço. Confira esses antes de comprar.

| Item | Preço | Conferência |
| --- | --- | --- |
| [Apple Developer Program](https://developer.apple.com/programs/whats-included/) | US$ 99 por ano | lido na página |
| Notarização da Apple | sem preço à parte encontrado | não conferido |
| [Azure Artifact Signing](https://azure.microsoft.com/en-us/products/artifact-signing), Basic | US$ 9,99 por mês, 5.000 assinaturas | extrato |
| [Azure Artifact Signing](https://learn.microsoft.com/en-us/azure/artifact-signing/how-to-change-sku), Premium | US$ 99,99 por mês, 100.000 assinaturas | extrato |
| [Certum Open Source na nuvem](https://shop.certum.eu/open-source-code-signing-on-simplysign.html) | € 49 (US$ 58); prazo e renovação não conferidos | extrato |
| [Certum padrão na nuvem](https://shop.certum.eu/code-signing.html) | a partir de € 209 (US$ 249) | extrato |
| SSL.com e DigiCert | cerca de US$ 129 e US$ 696 por ano, sem o armazenamento da chave | não conferido, sites de comparação |

**O serviço gerenciado da Microsoft não atende o Brasil.** Pessoa física só
entra nos EUA e no Canadá, e o Brasil não aparece na
[lista de países para organizações](https://learn.microsoft.com/en-us/azure/artifact-signing/quickstart)
(extrato). Sobra o certificado de uma autoridade. O da Certum para código aberto
é o mais barato encontrado e mostra "Open Source Developer" como editor.

**Assinar não tira o aviso do Windows no primeiro dia.** O SmartScreen dá
reputação com o tempo, e o certificado EV deixou de ser atalho
([opções de assinatura](https://learn.microsoft.com/en-us/windows/apps/package-and-deploy/code-signing-options), extrato).

**No macOS, a assinatura é quase obrigatória.** Desde o Sequoia, quem baixa um
app não notarizado precisa liberá-lo em Ajustes → Privacidade e Segurança
([aviso da Apple](https://developer.apple.com/news/?id=saqachfa), extrato). A
notarização exige Developer ID, hardened runtime e carimbo de tempo.

Custo mínimo no primeiro ano: **US$ 99 para o macOS e cerca de € 49 para o
Windows**, sem impostos nem câmbio.

## Custo de CI

O repositório é público, e os runners padrão são gratuitos nele
([cobrança do Actions](https://docs.github.com/en/billing/concepts/product-billing/github-actions),
extrato). A tabela mostra o custo se ele virasse privado, com os
[preços por minuto](https://docs.github.com/en/billing/reference/actions-runner-pricing)
do extrato.

| Runner | Por minuto | Minutos por build | Por build |
| --- | --- | --- | --- |
| Linux | US$ 0,006 | 8, medidos na última release | US$ 0,05 |
| Windows | US$ 0,010 | 15, estimados | US$ 0,15 |
| macOS | US$ 0,062 | 15, estimados, mais a fila da notarização | US$ 0,93 |

## Teste de empacotamento

Feito em 2026-12-28 em uma máquina Linux x86_64 com 4 vCPUs, Hub 1.28.0,
Electron 45.7.0 e electron-builder 26, com uma configuração temporária fora do
repositório. Nada foi executado em Windows ou macOS.

| Alvo | Resultado | Tamanho | Tempo |
| --- | --- | --- | --- |
| Windows, `zip` sem assinatura | montou, com CPython 3.11 e dependências para Windows | 184 MB; 450 MB aberto | 1 min 25 s, com downloads |
| Windows, instalador `nsis` | não montou: o electron-builder 26 precisa do Wine, e o Wine 9 do Ubuntu cai nesta máquina com `free(): invalid pointer` | carga de 147 MB | parou em 57 s |
| macOS, `zip` sem assinatura | montou só o app, sem Python para macOS | 152 MB, com o Python errado dentro | não medido |

### Repetir a medição

O repositório não declara alvos de Windows ou macOS. A configuração sai do
`package.json`, com o Python trocado, e fica fora do checkout. Rode na raiz, com
`uv`, e depois do `bun install` em `apps/hub`.

```bash
work=$(mktemp -d)
curl -fsSL -o "$work/python.tgz" \
  https://github.com/astral-sh/python-build-standalone/releases/download/20261211/cpython-3.11.18+20261211-x86_64-pc-windows-msvc-install_only_stripped.tar.gz
tar -xzf "$work/python.tgz" -C "$work"
uv pip install --python-platform x86_64-pc-windows-msvc --python-version 3.11 \
  --only-binary :all: --require-hashes -r requirements-runtime.txt \
  --target "$work/python/Lib/site-packages"
sh tools/prepare_electron_icons.sh
cd apps/hub && npm run build
WORK=$work node -e '
  const build = require("./package.json").build, work = process.env.WORK
  build.extraResources = build.extraResources.map(item =>
    item.to === "python" ? { from: `${work}/python`, to: "python" } : item)
  delete build.linux
  delete build.pacman
  build.directories = { output: `${work}/dist` }
  build.icon = "build/icons/512x512.png"
  build.win = { target: ["nsis", "zip"] }
  build.mac = { target: ["zip"] }
  require("fs").writeFileSync(`${work}/config.json`, JSON.stringify(build))'
time npx electron-builder --win zip --x64 --publish never -c "$work/config.json"
time npx electron-builder --win nsis --x64 --publish never -c "$work/config.json"
npx electron-builder --mac zip --x64 --publish never -c "$work/config.json"
ls -l "$work/dist"
```

O zip dos dois sistemas tem o mesmo nome: copie o do Windows antes de montar o
do macOS. Os tempos incluem downloads na primeira vez e mudam com a rede.

O instalador deve sair em um runner Windows, que dispensa o Wine. Assinatura e
notarização do macOS só funcionam em um Mac.

O zip do Windows não é um produto. Ele abriria a interface sem servidor: o
CPython para Windows não traz os módulos `fcntl` e `resource`, que
`device_tokens.py` e `control_room_server.py` importam ao iniciar.

## O que é só de Linux no código

Esforço estimado em dias de uma pessoa, sem medição.

| Onde | O que prende | Windows | macOS |
| --- | --- | --- | --- |
| `src/device_tokens.py`, `src/iptv_vod_sources.py` | trava com `fcntl.flock`; `os.fchmod` | 1 | 0 |
| `src/control_room_server.py`, `src/iptv_run_progress.py` | `import resource` no início; grupo de processos com `os.killpg` | 1,5 | 0 |
| `src/iptv_pipeline.py` | memória e descritores lidos de `/proc`; `prlimit` limita o FFmpeg | 2 | 1 |
| `src/control_room_server.py` | controle do mpv por soquete Unix, que no Windows é pipe nomeado | 1 | 0 |
| `apps/hub/src/main/pythonBackend.ts` | caminho `python/bin/python3`; encerra o grupo com `process.kill(-pid)` | 1 | 0,5 |
| `apps/hub/src/main/iptvProtocol.ts`, `ipc.ts` | busca FFmpeg e mpv em `/usr/bin` e com `which` | 0,5 | 0,5 |
| FFmpeg | nos pacotes Linux vem do sistema; nos outros teria de ir junto, com licença e atualização | 2 | 2 |
| `apps/hub/src/main/updates.ts` | troca só AppImage, com `/usr/bin/gpg` | 0 com aviso; 3 com instalação | 0 com aviso; 3 com instalação |
| `tools/prepare_python_runtime.sh` | baixa só o CPython de Linux x86_64 e apaga caminhos de Unix | 1 | 1, mais arm64 |
| `apps/hub/package.json` e release | alvos, ícones, assinatura e job próprio | 2 | 3, com notarização de cada binário do Python |
| Testes no sistema real | reprodução, codecs, suspensão, instalação e remoção | 3 | 3 |

Total aproximado, sem instalação automática de versões: **15 dias para Windows e
11 para macOS**. Depois, cada release ganha mais dois sistemas para conferir.

O processo principal já trata parte das diferenças: ID do app no Windows, evento
`open-url` e permanência aberta sem janela no macOS.

## Se a decisão for fazer

1. Comece pelo Windows, sem assinatura e marcado como teste.
2. Troque `fcntl`, `resource` e grupos de processos por um módulo único, com a
   suíte Python rodando em um runner Windows.
3. Leve o FFmpeg no pacote e confira a licença do build escolhido.
4. Só compre o certificado depois da meta de downloads.
5. Trate o macOS à parte: ele precisa da assinatura desde o primeiro dia.
