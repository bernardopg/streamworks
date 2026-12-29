import { useEffect, useState } from 'react'

const LIMITS = [
  ['mpv externo', 'O botão do mpv não aparece. Os vídeos tocam no player do Hub.'],
  ['VPN', 'O Hub usa a rede do sistema, com a VPN que já estiver ligada, mas não a liga nem desliga.'],
  ['Docker e agendamentos', 'O Hub não controla contêineres nem timers do computador. A coleta roda quando você pede.'],
  ['Kodi', 'O Hub não alcança o Kodi instalado no sistema. A aba Kodi fica desligada.'],
  ['Bandeja', 'Fechar a janela encerra o Hub.'],
  ['Atualizações', 'O Hub não se atualiza sozinho. Baixe o arquivo .flatpak da versão nova e instale por cima; seus dados ficam.'],
] as const

/** Verdadeiro quando o Hub desktop roda dentro do Flatpak. */
export function useFlatpak(): boolean {
  const [flatpak, setFlatpak] = useState(false)
  useEffect(() => {
    void window.electron?.getWindowPreferences?.().then(
      preferences => setFlatpak(Boolean(preferences.flatpak)),
      () => {},
    )
  }, [])
  return flatpak
}

/** HUB-05: o que muda no Hub instalado por Flatpak. */
export function FlatpakNotice({ hidden }: { hidden?: boolean }) {
  return (
    <section hidden={hidden} aria-label="Limites do Flatpak" className="space-y-2 rounded-xl border border-amber-400/20 bg-amber-400/[0.06] p-4 text-xs text-ink-300">
      <h3 className="text-sm font-black text-ink-100">Instalado por Flatpak</h3>
      <p>Esta versão roda isolada do sistema. Por isso:</p>
      <ul className="space-y-1">
        {LIMITS.map(([name, text]) => (
          <li key={name}><strong className="text-ink-100">{name}:</strong> {text}</li>
        ))}
      </ul>
    </section>
  )
}
