import { fetchTracking, sendScrobble } from '@/api/client'
import type { TrackingService } from '@/api/client'
import type { Channel } from '@/types'
import { toRecord } from './library'

// ADD-11: o que a reprodução conta ao Trakt e ao SIMKL. Quem fala com eles é o
// servidor; aqui só saem início, pausa e fim, e nada sai sem conta conectada.

/** Uma pausa curta ou a troca de fonte não vira um evento para o serviço. */
export const SCROBBLE_SETTLE_MS = 2000
const STATUS_TTL_MS = 5 * 60_000
/** Reabrir o título nesse tempo é a mesma reprodução: não o marca duas vezes. */
const SESSION_MS = 6 * 3600_000

type Action = 'start' | 'pause' | 'stop'

let status: { at: number; services: Promise<TrackingService[]> } | null = null

/** Contas conectadas e ligadas; servidor antigo ou sem conta devolve lista vazia. */
export function activeServices(now = Date.now()): Promise<TrackingService[]> {
  if (!status || now - status.at > STATUS_TTL_MS) {
    status = {
      at: now,
      services: fetchTracking().then(response => response.services ?? []).catch(() => []),
    }
  }
  return status.services.then(services => services.filter(service => service.connected && service.enabled))
}

/** A tela de contas mudou alguma coisa: a próxima leitura pergunta de novo. */
export function forgetServices(): void {
  status = null
}

let last = { key: '', id: '', at: 0 }

function sessionFor(key: string, now = Date.now()): string {
  if (last.key !== key || now - last.at > SESSION_MS) {
    const random = crypto.getRandomValues(new Uint8Array(12))
    last = { key, id: Array.from(random, value => value.toString(16).padStart(2, '0')).join(''), at: now }
  }
  return last.id
}

export interface Scrobbler {
  notify: (action: Action) => void
  /** Fim da reprodução: manda já, mesmo com a página fechando. */
  close: () => void
}

/** `read` devolve posição e duração de agora, ou `null` antes de o vídeo abrir. */
export function createScrobbler(channel: Channel, read: () => { position: number; duration: number } | null): Scrobbler {
  const session = sessionFor(channel.id)
  let active = false
  let timer: number | undefined
  let sent: Action | '' = ''
  let point: { position: number; duration: number } | null = null
  void activeServices().then(services => { active = services.length > 0 })

  const send = (action: Action, closing = false) => {
    window.clearTimeout(timer)
    timer = undefined
    // A troca de fonte zera o vídeo antes do aviso: vale o último ponto bom.
    point = read() ?? point
    if (!active || !point || action === sent) return
    sent = action
    sendScrobble({
      action,
      key: channel.id,
      session,
      progress: toRecord({ channel, ...point, updatedAt: Date.now() }),
    }, closing).catch(() => { /* o servidor tem fila própria; sem ele não há o que marcar */ })
  }
  return {
    notify: action => {
      point = read() ?? point
      window.clearTimeout(timer)
      timer = window.setTimeout(() => send(action), SCROBBLE_SETTLE_MS)
    },
    // Quem nunca começou a ver não tem fim para contar.
    close: () => { if (sent || timer !== undefined) send('stop', true) },
  }
}
