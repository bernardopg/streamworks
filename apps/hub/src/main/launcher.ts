import { ADDON_LINK_SCHEME } from './addonLink'

/** null deixa o Electron seguir com a abertura do Hub. */
export function launcherReply(argv: readonly string[], packaged: boolean, version: string) {
  // Em desenvolvimento, electron-vite passa o caminho do app após o binário.
  // O AppRun do AppImage pode acrescentar --no-sandbox antes dos argumentos.
  const command = argv.slice(packaged ? 1 : 2).find(arg => arg !== '--no-sandbox')
  switch (command) {
    case '--version':
    case '-V':
    case 'version':
      return { code: 0, text: version }
    case '--help':
    case '-h':
    case 'help':
      return {
        code: 0,
        text: [
          'StreamWorks Hub',
          'Uso: streamworks-hub [opção | streamworks://…]',
          '  -V, --version  Imprime a versão',
          '  -h, --help     Mostra esta ajuda',
          'Sem argumentos, abre o Hub. Para operações, use ./streamworks no checkout.',
        ].join('\n'),
      }
    default:
      // Em desenvolvimento a posição do caminho do app varia (Playwright,
      // --inspect), então argumento desconhecido nunca impede a abertura.
      if (!packaged || !command || command.startsWith('-') ||
          command.toLowerCase().startsWith(`${ADDON_LINK_SCHEME}:`)) return null
      return {
        code: 2,
        text: 'Comando indisponível no Hub. Use a CLI Python na raiz do projeto (ex.: ./streamworks doctor).',
      }
  }
}
