/**
 * PIPE-08: o que aconteceu entre o primeiro quadro e o fim da reprodução.
 *
 * O relógio só anda enquanto o usuário quer ver o vídeo. `playing` soma tempo
 * assistido; `stalled` soma tempo parado à espera de dados ou de reconexão.
 * `idle` (pausa do usuário, salto na linha do tempo) não soma nada: a espera
 * ali é do gesto, não da transmissão. Uma queda é uma travada só até a imagem
 * voltar a andar, mesmo com troca de fonte ou pausa no meio. O app Android faz
 * a mesma conta (`data/WatchMeter.kt`).
 *
 * Antes do primeiro quadro nada conta; a demora da abertura já é medida pelo
 * `startup_ms`.
 */
export type WatchState = 'playing' | 'stalled' | 'idle'

export interface WatchSummary {
  watchedMs: number
  stalledMs: number
  stalls: number
  switches: number
}

export class WatchMeter {
  private state: WatchState | null = null
  private since = 0
  private switches = 0
  private stalls = 0
  private stalledSincePicture = false
  private spent = { playing: 0, stalled: 0, idle: 0 }

  constructor(private readonly now: () => number = () => performance.now()) {}

  /** A imagem começou a andar; as chamadas seguintes não mudam nada. */
  start(): void {
    if (this.state) return
    this.state = 'playing'
    this.since = this.now()
  }

  set(next: WatchState): void {
    if (!this.state || next === this.state) return
    this.settle()
    if (next === 'playing') this.stalledSincePicture = false
    if (next === 'stalled' && !this.stalledSincePicture) {
      this.stalledSincePicture = true
      this.stalls += 1
    }
    this.state = next
  }

  /** O player trocou de fonte por conta própria, também durante a abertura. */
  switched(): void {
    this.switches += 1
  }

  /** Encerra e devolve o resumo, uma vez só; `null` se nunca houve imagem. */
  finish(): WatchSummary | null {
    if (!this.state) return null
    this.settle()
    this.state = null
    return {
      watchedMs: Math.round(this.spent.playing),
      stalledMs: Math.round(this.spent.stalled),
      stalls: this.stalls,
      switches: this.switches,
    }
  }

  private settle(): void {
    const now = this.now()
    if (this.state) this.spent[this.state] += Math.max(0, now - this.since)
    this.since = now
  }
}
