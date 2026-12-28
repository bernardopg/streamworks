import { useRef, useState } from 'react'
import { exportLibrary, importLibrary, installAddon } from '@/api/client'
import type { LibraryImportSummary } from '@/api/client'

// ADD-11: exportar e importar a biblioteca. Quem valida e mescla é o servidor;
// a tela mostra o resumo antes e instala os addons pela rota comum, um a um.

/** O arquivo é indentado; compacto, no envio, ele cabe nos 4 MiB do servidor. */
const MAX_FILE_BYTES = 8 * 1024 * 1024

function message(error: unknown): string {
  return error instanceof Error ? error.message : String(error)
}

function count(value: number, one: string, many: string): string {
  return `${value} ${value === 1 ? one : many}`
}

export default function LibraryTransferPanel({ onImported }: { onImported?: () => void }) {
  const file = useRef<HTMLInputElement>(null)
  const [plan, setPlan] = useState<{ document: unknown; summary: LibraryImportSummary } | null>(null)
  const [busy, setBusy] = useState(false)
  const [notes, setNotes] = useState<string[]>([])
  const [error, setError] = useState('')

  const run = async (action: () => Promise<void>) => {
    setBusy(true)
    setError('')
    setNotes([])
    try {
      await action()
    } catch (e) {
      setError(message(e))
    } finally {
      setBusy(false)
    }
  }

  const save = () => run(async () => {
    const blob = new Blob([JSON.stringify(await exportLibrary(), null, 2)], { type: 'application/json' })
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = 'streamworks-biblioteca.json'
    link.click()
    URL.revokeObjectURL(url)
  })

  const choose = (chosen: File) => run(async () => {
    setPlan(null)
    if (chosen.size > MAX_FILE_BYTES) throw new Error('arquivo grande demais')
    let parsed: unknown
    try {
      parsed = JSON.parse(await chosen.text())
    } catch {
      throw new Error('este arquivo não é um JSON válido')
    }
    setPlan({ document: parsed, summary: await importLibrary(parsed) })
  })

  const apply = () => run(async () => {
    if (!plan) return
    const summary = await importLibrary(plan.document, true)
    const results = [`${count(summary.favorites.new, 'favorito novo', 'favoritos novos')} e ${count(summary.progress.new + summary.progress.updated, 'título atualizado', 'títulos atualizados')}.`]
    for (const addon of summary.addons.filter(item => item.state === 'new')) {
      try {
        await installAddon(addon.url)
        results.push(`${addon.name}: instalado.`)
      } catch (e) {
        // Um addon fora do ar não desfaz o resto da importação.
        results.push(`${addon.name}: ${message(e)}`)
      }
    }
    setPlan(null)
    setNotes(results)
    onImported?.()
  })

  const summary = plan?.summary
  const fresh = summary?.addons.filter(addon => addon.state === 'new') ?? []
  const manual = summary?.addons.filter(addon => addon.state === 'needs_url') ?? []
  return (
    <div className="space-y-3">
      <h3 className="text-sm font-bold text-ink-100">Exportar e importar</h3>
      <p className="text-xs text-ink-400">O arquivo leva favoritos, progresso e a lista de addons. Endereço de stream, senha e addon configurado ficam de fora.</p>
      <div className="flex flex-wrap gap-2">
        <button className="btn-ghost min-h-11 text-xs" disabled={busy} onClick={() => void save()}>Exportar biblioteca</button>
        <button className="btn-ghost min-h-11 text-xs" disabled={busy} onClick={() => file.current?.click()}>Importar biblioteca</button>
        <input ref={file} type="file" accept="application/json,.json" className="hidden" aria-label="Arquivo da biblioteca"
          onChange={event => {
            const chosen = event.target.files?.[0]
            event.target.value = ''
            if (chosen) void choose(chosen)
          }} />
      </div>
      {summary && (
        <section aria-label="Resumo da importação" className="space-y-2 rounded-xl border border-violet-400/25 p-4 text-sm text-ink-200">
          <p>Favoritos: {count(summary.favorites.new, 'novo', 'novos')}, {summary.favorites.existing} que você já tem{summary.favorites.waiting > 0 && `, ${summary.favorites.waiting} à espera de canal no catálogo ou de vaga na lista`}{summary.favorites.over_limit > 0 && `, ${summary.favorites.over_limit} além do limite`}.</p>
          <p>Progresso: {count(summary.progress.new, 'título novo', 'títulos novos')}, {count(summary.progress.updated, 'atualizado', 'atualizados')}, {summary.progress.unchanged} sem mudança{summary.progress.over_limit > 0 && `, ${summary.progress.over_limit} sem espaço`}.</p>
          {fresh.length > 0 && <p>Addons a instalar: {fresh.map(addon => `${addon.name} (${addon.url})`).join(', ')}.</p>}
          {manual.length > 0 && <p>Instale com a sua URL: {manual.map(addon => addon.name).join(', ')}.</p>}
          {summary.ignored > 0 && <p className="text-amber-200">{count(summary.ignored, 'item inválido será ignorado', 'itens inválidos serão ignorados')}.</p>}
          <p className="text-xs text-ink-400">Nada é apagado.</p>
          <div className="flex gap-2">
            <button className="btn-ghost min-h-11 text-xs text-violet-200" disabled={busy} onClick={() => void apply()}>Confirmar importação</button>
            <button className="btn-ghost min-h-11 text-xs" disabled={busy} onClick={() => setPlan(null)}>Cancelar</button>
          </div>
        </section>
      )}
      {notes.length > 0 && <ul role="status" className="text-xs text-emerald-200">{notes.map(note => <li key={note}>{note}</li>)}</ul>}
      {error && <p role="alert" className="text-sm text-red-300">{error}</p>}
    </div>
  )
}
