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
