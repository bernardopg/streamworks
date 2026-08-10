import { useEffect, useState } from 'react'
import type { Channel } from '@/types'
import { apiBase } from '@/api/client'

interface Props {
  channel: Channel
  className?: string
  size?: 'sm' | 'md' | 'lg'
}

function initials(title: string): string {
  const letters = title
    .trim()
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map(word => Array.from(word)[0] ?? '')
    .join('')
    .toUpperCase()
  return letters || '?'
}

const GRADIENTS = [
  'from-violet-700 to-violet-950',
  'from-emerald-700 to-emerald-950',
  'from-blue-700 to-blue-950',
  'from-indigo-700 to-indigo-950',
  'from-purple-700 to-purple-950',
  'from-teal-700 to-teal-950',
  'from-fuchsia-700 to-fuchsia-950',
  'from-sky-700 to-sky-950',
]

function gradientFor(id: string): string {
  let h = 0
  for (let i = 0; i < id.length; i++) h = (h * 31 + id.charCodeAt(i)) & 0xffffffff
  return GRADIENTS[Math.abs(h) % GRADIENTS.length]
}

function logoSrc(logo: string): string {
  const value = logo.trim()
  if (!value) return ''

  // Logos remotos passam pelo proxy Python para evitar CORS, cachear e normalizar formatos.
  if (/^https?:\/\//i.test(value)) {
    return `${apiBase()}/api/logo-proxy?url=${encodeURIComponent(value)}`
  }

  // Playlists reais às vezes trazem URL protocol-relative.
  if (value.startsWith('//')) {
    return `${apiBase()}/api/logo-proxy?url=${encodeURIComponent(`https:${value}`)}`
  }

  // Data/blob/file/app URLs são usados diretamente; qualquer erro cai no fallback visual.
  if (/^(data:image\/|blob:|file:|app:)/i.test(value)) {
    return value
  }

  // Caminhos relativos/absolutos locais servidos pela própria UI.
  return value
}

function uniqueLogos(channel: Channel): string[] {
  const seen = new Set<string>()
  const logos = [channel.logo, ...(channel.logo_candidates ?? [])]

  return logos
    .map(logo => logo.trim())
    .filter(logo => {
      if (!logo || seen.has(logo)) return false
      seen.add(logo)
      return true
    })
}

export default function ChannelLogo({ channel, className = '', size = 'md' }: Props) {
  const logos = uniqueLogos(channel)
  const [activeIndex, setActiveIndex] = useState(0)
  const bg = gradientFor(channel.id)
  const fontSize = size === 'sm' ? 'text-xs' : size === 'lg' ? 'text-2xl' : 'text-base'
  // Margem interna preserva logos cujos pixels chegam até a borda do arquivo.
  // Assim o recorte visual do card nunca corta marca, escudo ou texto.
  const padding = size === 'sm' ? 'p-2' : size === 'lg' ? 'p-5' : 'p-3'
  const frameClass = `relative flex ${className} ${padding} items-center justify-center overflow-hidden`
  const src = logos[activeIndex] ? logoSrc(logos[activeIndex]) : ''

  useEffect(() => {
    setActiveIndex(0)
  }, [channel.logo, channel.logo_candidates, channel.id])

  if (!src) {
    return (
      <div
        className={`${frameClass} ${bg} ${fontSize} bg-gradient-to-br font-bold text-white select-none`}
        role="img"
        aria-label={channel.title}
        title={channel.title}
      >
        {initials(channel.title)}
      </div>
    )
  }

  return (
    <div className={`${frameClass} bg-bg-elevated/70`}>
      <img
        src={src}
        alt={channel.title}
        className="block h-full w-full object-contain"
        onError={() => setActiveIndex(index => index + 1)}
        loading="lazy"
        decoding="async"
        referrerPolicy="no-referrer"
        draggable={false}
      />
    </div>
  )
}
