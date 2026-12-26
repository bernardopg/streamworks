import { useEffect, useState } from 'react'
import type { UpdateAction, UpdateState } from '../../../preload/updates'

export function DesktopUpdates() {
  const bridge = window.streamworksUpdates
  const [state, setState] = useState<UpdateState | null>(null)
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    if (!bridge) return
    const unsubscribe = bridge.subscribe(setState)
    void bridge.request('status').then(setState, () => {})
    return unsubscribe
  }, [bridge])

  if (!bridge || !state) return null

  async function request(action: UpdateAction) {
    setFailed(false)
    try {
      setState(await bridge!.request(action))
    } catch {
      setFailed(true)
    }
  }

  const busy = state.phase === 'installing' || state.phase === 'restart'
  const button =
    'min-h-11 rounded-lg bg-violet-500/20 px-3 text-xs font-bold text-violet-100 focus-visible:outline focus-visible:outline-violet-300'

  return (
    <section className="space-y-2 rounded-xl border border-white/10 bg-white/[0.025] p-4 text-xs text-ink-300">
      <h3 className="text-sm font-black text-ink-100">Atualizações do Hub</h3>
      <button
        type="button"
        role="switch"
        aria-checked={state.enabled}
        disabled={busy}
        className={button}
        onClick={() => void request(state.enabled ? 'disable' : 'enable')}
      >
        Verificar diariamente · {state.enabled ? 'Ativado' : 'Desativado'}
      </button>
      <p>O Hub só baixa a atualização quando você pede.</p>
      <div role="status">
        {state.phase === 'restart'
          ? 'Atualização instalada. Encerre o Hub pela bandeja e abra novamente.'
          : state.phase === 'installing'
            ? 'Baixando e verificando a assinatura…'
            : state.version && <p>Versão {state.version} disponível.</p>}
        {state.phase === 'error' && <p>Não foi possível atualizar. A versão atual foi preservada.</p>}
        {failed && <p>Não foi possível concluir a ação.</p>}
      </div>
      {state.version && !busy && (
        <div className="space-y-2">
          {!state.portable && <p>Se instalou por um gerenciador de pacotes, atualize por ele.</p>}
          <button
            type="button"
            className={button}
            onClick={() => void request(state.portable ? 'install' : 'release')}
          >
            {state.portable ? 'Baixar e instalar' : 'Abrir página da versão'}
          </button>
        </div>
      )}
    </section>
  )
}
