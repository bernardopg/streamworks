import { useEffect, useState } from 'react'
import type { Channel } from '@/types'

const API_BASE = 'http://127.0.0.1:8472'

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
    return `${API_BASE}/api/logo-proxy?url=${encodeURIComponent(value)}`
  }

  // Playlists reais às vezes trazem URL protocol-relative.
  if (value.startsWith('//')) {
    return `${API_BASE}/api/logo-proxy?url=${encodeURIComponent(`https:${value}`)}`
  }

  // Data/blob/file/app URLs são usados diretamente; qualquer erro cai no fallback de iniciais.
  if (/^(data:image\/|blob:|file:|app:)/i.test(value)) {
    return value
  }

  // Caminhos relativos/absolutos de playlist costumam quebrar no Electron; melhor fallback limpo.
  return ''
}

export default function ChannelLogo({ channel, className = '', size = 'md' }: Props) {
  const [failed, setFailed] = useState(false)
  const src = logoSrc(channel.logo)
  const gradient = gradientFor(channel.id)
  const textSize = { sm: 'text-xs', md: 'text-base', lg: 'text-2xl' }[size]

  useEffect(() => {
    setFailed(false)
  }, [channel.logo, channel.id])

  if (!src || failed) {
    return (
      <div
        role="img"
        className={`flex items-center justify-center bg-gradient-to-br ${gradient}
                    font-bold text-white select-none ${textSize} ${className}`}
        aria-label={channel.title}
        title={channel.title}
      >
        {initials(channel.title)}
      </div>
    )
  }

  return (
    <img
      src={src}
      alt={channel.title}
      className={`bg-bg-elevated object-contain ${className}`}
      onError={() => setFailed(true)}
      loading="lazy"
      decoding="async"
      referrerPolicy="no-referrer"
      draggable={false}
    />
  )
}
