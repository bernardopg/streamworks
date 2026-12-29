import { fetchBackendState, releaseAcestream } from '@/api/client'

/** Intervalo entre as leituras do mpv do servidor, no modo web. */
export const MPV_POLL_MS = 10_000

/** Transmissão que o único mpv do servidor segura agora, no modo web. */
let onServer = () => {}

/**
 * Na web há um só mpv, o do servidor, e abrir outro endereço o tira do atual.
 * Chame antes de pedir a próxima transmissão: a vaga da anterior continuaria
 * presa até a próxima leitura do mpv, e o pedido novo voltaria "ocupado".
 */
export function releaseServerMpv(): void {
  onServer()
}

/**
 * ADD-21: transmissão AceStream entregue ao mpv. O mpv vive fora do player do
 * Hub, então fechar o painel não a encerra: quem encerra é o fim do mpv. No
 * desktop o processo principal avisa; na web, o estado do mpv do servidor diz.
 *
 * Chame antes de abrir o mpv, para não perder o aviso de um que fecha na hora.
 * Devolve a função que encerra já, para quando ele não abre.
 */
export function holdForMpv(url: string): () => void {
  let stopWatching = () => {}
  let released = false
  const release = () => {
    if (released) return
    released = true
    stopWatching()
    if (onServer === release) onServer = () => {}
    releaseAcestream(url)
  }
  if (window.electron) {
    stopWatching = window.electron.onMpvClosed?.(closed => { if (closed === url) release() }) ?? stopWatching
    return release
  }
  let missed = 0
  const timer = window.setInterval(() => {
    fetchBackendState().then(({ mpv }) => {
      missed = mpv.running && !mpv.idle && mpv.path === url ? 0 : missed + 1
      // Uma leitura só pode cair entre o mpv abrir e carregar o endereço.
      if (missed > 1) release()
    }).catch(() => { /* sem resposta não é mpv fechado; o servidor tem o próprio prazo */ })
  }, MPV_POLL_MS)
  stopWatching = () => window.clearInterval(timer)
  onServer = release
  return release
}
