# StreamWorks Hub

O Hub é o launcher e a aplicação principal. A tela inicial apresenta em grade
as superfícies TV/Desktop, Web/iOS, Android/TV e Operações/CLI, com versão,
descrição e ambiente. Todas levam à mesma identidade e ao mesmo catálogo.

## Abrir

```bash
streamworks                 # produção local
streamworks desktop --dev   # hot reload
streamworks desktop --rebuild
```

Na primeira execução, o launcher usa `npm ci`, compila o renderer e abre o
Electron. O aplicativo mantém instância única, inicia o backend, registra tray,
notifica quando os serviços ficam prontos e encerra processos filhos ao sair.

## Áreas internas

- Hub: plataformas e ambientes.
- Biblioteca: destaques, categorias, marcas, busca e player.
- Pessoal: favoritos, recentes e perfil.
- Operações: estatísticas, pipeline, Kodi, diagnóstico e configuração.

## Desktop Linux

```bash
streamworks install
```

O instalador cria `~/.local/bin/streamworks`, instala um único `.desktop`,
copia todos os tamanhos hicolor, atualiza caches XDG e remove launchers antigos.
O `.desktop` usa `Icon=streamworks` e `StartupWMClass=streamworks`.

## Empacotar

```bash
cd apps/hub
npm run package:linux
```

O AppImage inclui o backend Python, configuração inicial, renderer e assets.
O mesmo projeto pode gerar targets Windows/macOS quando executado nos ambientes
de build correspondentes.

Para validar exatamente o artefato produzido, execute em uma sessão gráfica:

```bash
sh tools/smoke_linux_package.sh \
  apps/hub/dist/StreamWorks-Hub-<versão>-x86_64.AppImage
```

O smoke só passa quando o Python portátil inicia o backend e `/api/state`
responde corretamente; assim, dependências ausentes no pacote não ficam
mascaradas pelos testes Electron com backend controlado.

## Segurança e testes de boot

O renderer Electron usa `contextIsolation`, sandbox e `webSecurity`, sem
`nodeIntegration`. O preload expõe somente a bridge documentada; IPCs rejeitam
origens fora do renderer empacotado, da PWA local e do servidor de
desenvolvimento explicitamente configurado. Navegações inesperadas e permissões
do Chromium são bloqueadas por padrão, e a CSP de produção não contém
`unsafe-eval` nem scripts inline.

Depois de compilar, valide Web e Electron em Linux headless com:

```bash
cd apps/hub
npm run build
npm run test:e2e
```

O smoke Electron reutiliza um perfil temporário entre dois starts e verifica a
URL final, sandbox, preload, token de controle, IPCs e bloqueio de navegação.
