// A seleção pertence a este navegador. Nunca altera o catálogo publicado.
const KEY = 'streamworks.live.playlists.v1'

export function livePlaylists(): string[] {
  try {
    const value: unknown = JSON.parse(localStorage.getItem(KEY) ?? 'null')
    if (Array.isArray(value) && value.every(id => typeof id === 'string' && /^[a-z0-9-]+$/.test(id))) return value
  } catch { /* armazenamento bloqueado ou inválido */ }
  return ['functional']
}

export function togglePlaylist(current: string[], slug: string): string[] {
  const next = current.includes(slug)
    ? current.filter(id => id !== slug)
    : slug === 'functional' ? [slug] : [...current.filter(id => id !== 'functional'), slug]
  localStorage.setItem(KEY, JSON.stringify(next))
  return next
}
