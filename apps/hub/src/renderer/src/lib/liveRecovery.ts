import type { ChannelVariant } from '@/types'

/** Fonte que caiu descansa um minuto antes de ser tentada de novo. */
export const LIVE_SOURCE_REST_MS = 60_000
/** Com todas as fontes caídas, a espera entre uma tentativa e outra. */
export const LIVE_ROUND_DELAY_MS = 5_000
/** Sem nenhuma fonte de volta neste prazo, o player mostra o erro. */
export const LIVE_RECOVERY_LIMIT_MS = 10 * 60_000
/** Vídeo contínuo que dá crédito para reabrir o mesmo caminho na hora. */
export const LIVE_STABLE_MS = 10_000
/** Insistência no caminho que tocava antes de ir para outra fonte: três tentativas ou este prazo. */
export const LIVE_SWITCH_AFTER_MS = 8_000
const SWITCH_AFTER_ATTEMPTS = 3
/** Prazo de cada reabertura havendo outra fonte: origem muda não pode gastar o prazo cheio duas vezes. */
export const LIVE_REOPEN_TIMEOUT_MS = 5_000
/** O mesmo prazo pelo FFmpeg, que abre em alguns segundos; ali cabe uma tentativa só. */
export const LIVE_REOPEN_CONVERTED_MS = 12_000
/** Sem outra fonte, insiste nele por mais tempo antes de refazer tudo. */
export const LIVE_ONLY_SOURCE_MS = 120_000
const RETRY_DELAYS_MS = [0, 500, 1_500, 3_000]
/** Links novos pedidos sem o canal firmar no ar; depois disso o portal não está entregando. */
export const MAX_LINK_RENEWALS = 6
const FLAP_WINDOW_MS = 120_000
const MAX_FLAPS = 6

const QUALITY_RANK: Record<string, number> = { '4K': 4, FHD: 3, HD: 2, SD: 1 }

/**
 * Memória de um canal ao vivo entre quedas. Mesma ordem do Android
 * (`LiveRecovery.kt`): reabrir o que tocava, depois os outros caminhos da mesma
 * fonte, depois outra fonte, dando a volta na lista até uma delas voltar.
 */
export class LiveSession {
  private onAirAt: number | null = null
  private readyAt: number | null = null
  private drops: number[] = []
  private failedAt = new Map<string, number>()
  private downAt: number | null = null
  private attempts = 0
  private renewals = 0
  private heldAt: number | null = null
  private heldFor = 0
  /** Fontes que já se mostraram ao vivo: uma lista com fim é a transmissão encerrada. */
  readonly live = new Set<string>()

  /** O canal já esteve no ar: a queda não deve terminar em tela de erro. */
  get wasOnAir(): boolean { return this.onAirAt !== null }

  /** Relógio dos prazos. Para enquanto não há o que tentar: sem rede, ou com o vídeo pausado. */
  now(): number { return (this.heldAt ?? Date.now()) - this.heldFor }
  hold(): void { this.heldAt ??= Date.now() }
  release(): void {
    if (this.heldAt === null) return
    this.heldFor += Date.now() - this.heldAt
    this.heldAt = null
  }

  /** Stream de link que vence: conta mais um pedido. Falso: já pediu demais. */
  renewLink(): boolean {
    if (this.linksExhausted) return false
    this.renewals++
    return true
  }
  /** Pedidos desde que o canal firmou; espaça as voltas seguintes. */
  get linksAsked(): number { return this.renewals }
  get linksExhausted(): boolean { return this.renewals >= MAX_LINK_RENEWALS }
  /** Gesto do usuário ou canal firme no ar: a conta recomeça. */
  resetLinks(): void { this.renewals = 0 }

  ready(now: number): void {
    this.onAirAt ??= now
    this.readyAt = now
  }

  /** Queda com o canal no ar, com a imagem parada desde `stoppedAt`. Verdadeiro: insistir no mesmo caminho. */
  dropped(now: number, stoppedAt = now): boolean {
    const played = this.readyAt === null ? 0 : now - this.readyAt
    // Fonte que só mostra um quadro e cai não renova o prazo geral.
    if (played >= LIVE_STABLE_MS) {
      this.onAirAt = now
      this.resetLinks()
    }
    this.readyAt = null
    this.drops = [...this.drops.filter(at => now - at <= FLAP_WINDOW_MS), now]
    if (this.drops.length > MAX_FLAPS) this.downAt = null
    else if (played >= LIVE_STABLE_MS) {
      this.downAt = stoppedAt
      this.attempts = 0
    }
    return this.downAt !== null
  }

  /** Espera até a próxima tentativa no mesmo caminho; nulo: é hora de sair dele. */
  retry(now: number, hasAlternative: boolean, slowPath = false): number | null {
    const limit = hasAlternative ? LIVE_SWITCH_AFTER_MS : LIVE_ONLY_SOURCE_MS
    // Travada só se confirma depois de segundos: duas tentativas são garantidas,
    // ou uma quando o caminho demora a abrir.
    const guaranteed = slowPath && hasAlternative ? 1 : 2
    if (this.downAt === null || (hasAlternative && this.attempts >= SWITCH_AFTER_ATTEMPTS)
      || (this.attempts >= guaranteed && now - this.downAt >= limit)) {
      this.downAt = null
      return null
    }
    return RETRY_DELAYS_MS[Math.min(this.attempts++, RETRY_DELAYS_MS.length - 1)]
  }

  /** A fonte esgotou os próprios caminhos. Devolve para onde ir, ou nulo. */
  next(variants: ChannelVariant[] | undefined, currentId: string, now: number): { id: string; delayMs: number } | null {
    if (this.readyAt !== null) this.dropped(now)
    this.failedAt.set(currentId, now)
    if (this.onAirAt === null || now - this.onAirAt >= LIVE_RECOVERY_LIMIT_MS) return null
    const list = variants ?? []
    const index = list.findIndex(v => v.id === currentId)
    const current = list[index]
    const others = [...list.slice(index + 1), ...list.slice(0, Math.max(index, 0))]
    const ready = others.filter(v => now - (this.failedAt.get(v.id) ?? -Infinity) >= LIVE_SOURCE_REST_MS)
    const sameEdition = ready.filter(v => v.country === current?.country)
    const pick = sameEdition.find(v => v.quality === current?.quality)
      ?? [...sameEdition].sort((a, b) => (QUALITY_RANK[b.quality ?? ''] ?? 0) - (QUALITY_RANK[a.quality ?? ''] ?? 0))[0]
      ?? ready[0]
    if (pick) return { id: pick.id, delayMs: 0 }
    const oldest = [currentId, ...others.map(v => v.id)]
      .reduce((a, b) => (this.failedAt.get(b) ?? 0) < (this.failedAt.get(a) ?? 0) ? b : a)
    return { id: oldest, delayMs: LIVE_ROUND_DELAY_MS }
  }
}

/** Sem rede nenhuma fonte abre: espera ela voltar. Devolve o cancelamento. */
export function whenOnline(run: () => void, delayMs = 0): () => void {
  let timer: number | undefined
  const go = () => { timer = window.setTimeout(run, delayMs) }
  if (navigator.onLine !== false) {
    if (delayMs <= 0) { run(); return () => {} }
    go()
    return () => window.clearTimeout(timer)
  }
  const back = () => { delayMs = 0; go() }
  window.addEventListener('online', back, { once: true })
  return () => { window.removeEventListener('online', back); window.clearTimeout(timer) }
}
