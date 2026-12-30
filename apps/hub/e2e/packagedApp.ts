import { spawn, type ChildProcess } from 'node:child_process'
import { chromium, expect, type Page } from '@playwright/test'

/**
 * O pacote aberto como a pessoa abre, para medir segundo plano.
 *
 * Enquanto o Playwright está ligado à página, ele mantém a emulação de foco:
 * com a janela minimizada ou escondida ela segue `visible`, o Chromium não
 * segura nenhum temporizador, e o teste passaria sem medir nada. Aqui o
 * Playwright só prepara a tela (`withPage`) e solta a página. A medição vai
 * pelo processo principal (`main` e `renderer`), que não muda a visibilidade.
 */
export interface PackagedApp {
  /** Avalia uma expressão no processo principal, com `electron` e `win` à mão. */
  main: <T>(expression: string) => Promise<T>
  /** Avalia uma expressão na página, sem ligar o Playwright a ela. */
  renderer: <T>(expression: string) => Promise<T>
  /** Liga o Playwright à página só durante `run`. */
  withPage: (run: (page: Page) => Promise<void>) => Promise<void>
  close: () => Promise<void>
}

/** Espera a linha em que o Node ou o Chromium anunciam o endereço. */
function announced(child: ChildProcess, pattern: RegExp): Promise<string> {
  return new Promise((resolve, reject) => {
    let output = ''
    child.stderr!.on('data', chunk => {
      output += String(chunk)
      const found = pattern.exec(output)
      if (found) resolve(found[1])
    })
    child.once('error', reject)
    child.once('exit', code => { reject(new Error(`o pacote saiu com ${code}:\n${output}`)) })
  })
}

async function inspect(address: string) {
  const socket = new WebSocket(address)
  await new Promise((resolve, reject) => { socket.onopen = resolve; socket.onerror = reject })
  let last = 0
  const main = <T>(expression: string) => new Promise<T>((resolve, reject) => {
    const id = ++last
    const onMessage = ({ data }: MessageEvent) => {
      const reply = JSON.parse(String(data))
      if (reply.id !== id) return
      socket.removeEventListener('message', onMessage)
      const failure = reply.error ?? reply.result.exceptionDetails
      if (failure) reject(new Error(JSON.stringify(failure)))
      else resolve(reply.result.result.value as T)
    }
    socket.addEventListener('message', onMessage)
    socket.send(JSON.stringify({ id, method: 'Runtime.evaluate', params: {
      returnByValue: true, awaitPromise: true,
      expression: `(electron => { const win = electron.BrowserWindow?.getAllWindows()[0]; return (${expression}) })(
        process.getBuiltinModule('module').createRequire(process.execPath)('electron'))`,
    } }))
  })
  return { main, disconnect: () => { socket.close() } }
}

/** Abre o executável e espera a janela chegar a `url`. */
export async function openPackagedApp(executable: string, url: string, args: string[], env: Record<string, string>): Promise<PackagedApp> {
  const child = spawn(executable, ['--inspect=0', '--remote-debugging-port=0', ...args], { env, stdio: ['ignore', 'ignore', 'pipe'] })
  const exited = new Promise<void>(done => child.once('exit', () => { done() }))
  try {
    const [node, devtools] = await Promise.all([
      announced(child, /Debugger listening on (ws:\/\/\S+)/), announced(child, /DevTools listening on (ws:\/\/\S+)/),
    ])
    const { main, disconnect } = await inspect(node)
    await expect.poll(() => main('win?.webContents.getURL()'), { timeout: 30_000 }).toBe(url)
    return {
      main,
      renderer: expression => main(`win.webContents.executeJavaScript(${JSON.stringify(expression)})`),
      withPage: async run => {
        const browser = await chromium.connectOverCDP(devtools)
        try {
          const [page] = browser.contexts()[0].pages()
          page.setDefaultTimeout(10_000)
          await run(page)
        } finally {
          // Sem esperar: a página fica solta na hora, mas com um canal do FFmpeg
          // aberto o fechamento da conexão leva 30 s. O teste confere o `hidden`.
          void browser.close().catch(() => {})
        }
      },
      close: async () => {
        // O processo espera o inspetor soltar antes de encerrar.
        await main('void setTimeout(() => electron.app.quit(), 50)')
        disconnect()
        await exited
      },
    }
  } catch (error) {
    child.kill('SIGKILL')
    throw error
  }
}
