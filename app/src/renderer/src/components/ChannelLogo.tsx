import { useState } from 'react'
import type { Channel } from '@/types'

const API_BASE = 'http://127.0.0.1:8472'

interface Props {
  channel: Channel
  className?: string
  size?: 'sm' | 'md' | 'lg'
}

function initials(title: string): string {
  return title
    .split(/\s+/)
    .slice(0, 2)
    .map(w => w[0] ?? '')
    .join('')
    .toUpperCase() || '?'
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
  if (!logo) return ''
  // Use proxy for external logos to avoid CORS & get caching
  return `${API_BASE}/api/logo-proxy?url=${encodeURIComponent(logo)}`
}

export default function ChannelLogo({ channel, className = '', size = 'md' }: Props) {
  const [failed, setFailed] = useState(false)
  const gradient = gradientFor(channel.id)
  const textSize = { sm: 'text-xs', md: 'text-base', lg: 'text-2xl' }[size]

  if (!channel.logo || failed) {
    return (
      <div
        className={`bg-gradient-to-br ${gradient} flex items-center justify-center
                    font-bold text-white select-none ${textSize} ${className}`}
        aria-label={channel.title}
      >
        {initials(channel.title)}
      </div>
    )
  }

  return (
    <img
      src={logoSrc(channel.logo)}
      alt={channel.title}
      className={`object-contain bg-bg-elevated ${className}`}
      onError={() => setFailed(true)}
      loading="lazy"
      decoding="async"
    />
  )
}
