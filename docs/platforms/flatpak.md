# Hub em Flatpak

**Estado em 2026-12-29:** o Flatpak é construído e aberto no CI. Não está no
Flathub nem nas releases. Tarefa [HUB-05](../../.tasks/hub/HUB-05-flatpak.md).

O ID é `br.com.bebitterbebetter.streamworks`, derivado do domínio do projeto. O
app usa o runtime `org.freedesktop.Platform` 26.08, só em x86_64.

## Construir e instalar

Você precisa de `flatpak`, `flatpak-builder`, `appstreamcli` e
`desktop-file-validate`.

```bash
flatpak remote-add --user --if-not-exists flathub \
  https://dl.flathub.org/repo/flathub.flatpakrepo
(cd apps/hub && bun install --frozen-lockfile && npm run package:linux:dir)
tools/build_flatpak.sh
flatpak install --user build/flatpak/*.flatpak
flatpak run br.com.bebitterbebetter.streamworks
```

O manifesto em `packaging/flatpak/` empacota o mesmo build do electron-builder
que gera o AppImage, com o CPython e o backend dentro. O script grava nos
metadados a versão do `package.json` e a data do `CHANGELOG.md`.

Para remover o app com os dados, use
`flatpak uninstall --delete-data br.com.bebitterbebetter.streamworks`.

## Permissões

| Permissão | Por quê |
| --- | --- |
| `--share=network` | playlists, streams, guia, capas e o backend local |
| `--share=ipc` | memória compartilhada do X11; sem ela a janela fica lenta ou não abre |
| `--socket=wayland` | janela em sessões Wayland |
| `--socket=fallback-x11` | X11 só quando a sessão não tem Wayland |
| `--socket=pulseaudio` | som, também com PipeWire |
| `--device=dri` | GPU para compor a janela e decodificar vídeo |

`tests/test_flatpak_packaging.py` reprova permissão a mais ou fora desta tabela.
Estas foram recusadas:

- `--filesystem=home`: o Hub não abre arquivos do usuário, e a permissão exporia
  chaves, documentos e perfis de outros programas.
- `--device=all`: daria câmera, microfone e USB. Para vídeo, `dri` basta.
- `--talk-name=org.freedesktop.Flatpak`: permitiria executar programas fora do
  sandbox, o que o anularia.
- `--talk-name=org.kde.StatusNotifierWatcher`: serviria só à bandeja.

## Convivência com outra instalação

Com `--share=network`, o app e o sistema dividem o endereço `127.0.0.1`. Os
outros pacotes usam a porta 8472 e reaproveitam um backend que já esteja nela.
No Flatpak isso misturaria os dados das duas instalações, então ele:

- usa a porta 18472 ou, se ela estiver ocupada, outra livre;
- guarda a escolha em `backend-port`, no perfil, porque as preferências da tela
  são separadas por porta. Se a porta mudar, as que só existem na tela voltam
  ao padrão; favoritos e progresso ficam no backend;
- só abre a interface depois que o processo iniciado por ele avisa que abriu a
  porta. Em até 30 segundos sem isso, mostra o erro com **Tentar de novo** e
  **Sair**. A interface local, que chamaria a API às cegas, não é usada;
- corta os pedidos da página se o backend cair e aplica o mesmo prazo e o mesmo
  aviso ao reinício. Quando ele volta em outra porta, a janela vai junto;
- só inicia outro backend depois que o anterior saiu.

AppImage, deb, rpm, pacman e AUR continuam como antes.

## Onde o app grava

Tudo fica em `~/.var/app/br.com.bebitterbebetter.streamworks/`:

| Pasta | Conteúdo |
| --- | --- |
| `config/streamworks/` | perfil do Electron, porta escolhida e `workspace/`, com código, configuração, playlists e bancos do backend |
| `cache/streamworks-tmp/` | conversão de vídeo, temporários da coleta e trava do pipeline |

Os caminhos fixos do código foram conferidos:

- `/usr/bin/ffmpeg` e `/usr/bin/mpv` são procurados dentro do runtime.
- `/tmp` é memória no sandbox. O backend recebe `TMPDIR` no cache, em disco. O
  Hub apaga essa pasta uma vez a cada abertura.
- `/run/lock` não existe no sandbox. `STREAMWORKS_PIPELINE_LOCK` aponta para o
  cache.
- `~/.kodi` seria uma pasta descartável, e a aba Kodi fica sem ações.
- Não há escrita em `/opt`, `/usr` nem no `~/.config` do sistema.

O Electron usa `$XDG_RUNTIME_DIR/app/<ID>` como `TMPDIR`. As instâncias do app
enxergam essa pasta, então um link `streamworks://` chega ao Hub já aberto.

## O que muda no sandbox

| Recurso | No Flatpak | Como a interface avisa |
| --- | --- | --- |
| mpv externo | indisponível | o botão some; Operações mostra "mpv não detectado" |
| VPN do sistema | o tráfego passa pela VPN ligada, mas o Hub não a controla | Configurações → Desktop |
| Docker e timers | sem acesso | Configurações → Desktop; Operações diz que não há agenda |
| Kodi do sistema | sem acesso | a aba Kodi explica e retira as ações |
| Bandeja | desligada; fechar a janela encerra o Hub | a opção aparece desativada |
| Atualização | manual, como descrito abaixo | Configurações → Desktop |

## Atualizar

O arquivo `.flatpak` não tem repositório de atualização. `flatpak update` traz só
o runtime. Para trocar a versão do Hub, construa ou baixe o arquivo novo e rode o
`flatpak install` outra vez; os dados ficam. Isso muda se o app entrar no
Flathub, e o texto em Configurações → Desktop precisa mudar junto.

## Sandbox do Chromium

O binário `chrome-sandbox` exige setuid, que o Flatpak não permite. O
`zypak-wrapper`, do `org.electronjs.Electron2.BaseApp`, troca essa camada por
instâncias criadas com `flatpak-spawn --sandbox`. Nada usa `--no-sandbox`. O
teste confere no kernel que o renderer só enxerga a interface `lo`, enquanto o
backend vê a rede, e que ele tem mais filtros seccomp que o backend.

O Zypak precisa do barramento D-Bus da sessão e do portal do Flatpak. Todo
ambiente gráfico os oferece. Em um terminal sem sessão, use `dbus-run-session`.

## O que o CI confere

`.github/workflows/flatpak.yml` roda à mão e em PR que toca `packaging/flatpak/`,
o processo principal e o preload do Electron, as dependências do Hub, o runtime
Python ou o próprio workflow. Ele valida o `.desktop` e os metadados, constrói,
instala o arquivo final e roda `apps/hub/e2e/flatpak.spec.ts` em uma tela
virtual. O teste:

- abre a janela com um Hub nativo falso na 8472, que não pode receber pedido;
- confere o aviso de limites e o isolamento do renderer;
- coleta uma lista sintética, reabre o app e toca um canal H.264 e outro MPEG-2,
  que o FFmpeg do runtime converte;
- abre com a porta guardada tomada e o arquivo dela impossível de gravar, e
  confere que nenhum pedido vai para outro programa;
- fecha pela janela e reprova se algum processo ficar para trás.

O teste troca a configuração do app. Fora do CI, ele se recusa a rodar se
`~/.var/app/<ID>` já tiver dados. Só defina `STREAMWORKS_HUB_FLATPAK_DISPOSABLE=1`
em um perfil que possa ser perdido.

Em falha, os artefatos trazem o stdout e o stderr do Hub em cada abertura.

O arquivo `.flatpak` fica 7 dias nos artefatos da execução.

**Este workflow não entra no `CI ok`, então não bloqueia o merge.** Ele baixa
runtime, SDK e BaseApp do Flathub, e uma queda de lá travaria mudanças sem
relação. Quem revisa um PR que o dispara precisa olhar o resultado. Mudança só na
interface React ou em `src/` não o dispara.

O CI não tem GPU, placa de som, Wayland nem portal de arquivos. Esses pontos
faltam provar em um computador real.

## Caminho para o Flathub

Regras lidas em 2026-12-29 por busca limitada a `docs.flathub.org`, porque a
máquina usada não abre o site. Releia os
[requisitos](https://docs.flathub.org/docs/for-app-authors/requirements) antes de
enviar.

**O manifesto deste repositório não serve para o envio.** Ele empacota o build
pronto, e o Flathub exige que uma pessoa escreva o manifesto, o pedido, os commits
e as respostas aos revisores. O Flathub também tem uma política própria para
conteúdo gerado por ferramentas; leia-a nos requisitos antes de abrir o pedido.

| Requisito | Situação |
| --- | --- |
| Metadados AppStream e `.desktop` válidos | pronto |
| Permissões mínimas e runtime com suporte | pronto |
| Manifesto escrito por uma pessoa | falta, só o dono |
| Compilar do código-fonte | falta: hoje entra o build pronto |
| Build sem rede, com cada dependência declarada | falta: o gerador do Flathub não lê `bun.lock`; seria preciso derivar outro lockfile só para o Flatpak |
| Electron e CPython como fontes com hash | falta: hoje o electron-builder e `prepare_python_runtime.sh` baixam |
| `flatpak-builder-lint` sem erros | não executado |
| Uso em aparelho real, com Wayland, GPU e som | não executado |

Depende do dono:

1. Escrever o manifesto e conferir a política do Flathub sobre conteúdo gerado.
2. Ter conta no GitHub e abrir o pedido no repositório `flathub/flathub`.
3. Responder à revisão. Um app que lê listas de TV pode receber perguntas sobre
   conteúdo; o texto da loja já diz que ele não fornece canais.
4. Provar o domínio depois da aprovação. O painel do Flathub gera um código, que
   vai em
   `https://bebitterbebetter.com.br/.well-known/org.flathub.VerifiedApps.txt` ou
   em um registro DNS TXT
   ([verificação](https://docs.flathub.org/docs/for-app-authors/verification)).
   O arquivo fica no domínio principal, fora deste repositório.
5. Manter o runtime atualizado: uma troca por ano.

O ID não muda depois da publicação sem um novo pedido. Confirme-o antes.
