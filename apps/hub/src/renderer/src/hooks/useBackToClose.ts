import { useEffect, useRef } from 'react'

// O "voltar" do celular (botão do Android, gesto do Safari) fecha o que está
// por cima da página, como num app nativo. Cada camada aberta ocupa uma entrada
// no histórico, com a mesma URL e a profundidade em `state.layer`.
const layers: { close: () => void }[] = []
let traversing = false
let scheduled = false

const depth = () => Number((window.history.state as { layer?: number } | null)?.layer ?? 0)

/** Acerta o histórico com as camadas abertas; `go` é assíncrono e termina em `popstate`. */
function reconcile() {
  scheduled = false
  if (traversing) return
  const extra = depth() - layers.length
  if (extra > 0) {
    traversing = true
    window.history.go(-extra)
    return
  }
  for (let layer = depth() + 1; layer <= layers.length; layer += 1) window.history.pushState({ layer }, '')
}

// Fechar uma camada e abrir outra no mesmo gesto vira um acerto só.
function schedule() {
  if (scheduled) return
  scheduled = true
  queueMicrotask(reconcile)
}

function onPopState() {
  if (traversing) traversing = false
  else while (layers.length > depth()) layers.pop()?.close()
  schedule()
}

export function useBackToClose(open: boolean, onClose: () => void) {
  const close = useRef(onClose)
  useEffect(() => { close.current = onClose })
  useEffect(() => {
    if (!open) return undefined
    const layer = { close: () => close.current() }
    // Mesma função: registrar de novo não duplica o ouvinte.
    window.addEventListener('popstate', onPopState)
    layers.push(layer)
    schedule()
    return () => {
      const index = layers.indexOf(layer)
      if (index >= 0) layers.splice(index, 1)
      schedule()
    }
  }, [open])
}
