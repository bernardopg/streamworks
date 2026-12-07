import { useState } from 'react'
import type { SyntheticEvent } from 'react'
import type { Channel } from '@/types'
import { apiBase } from '@/api/client'

interface Props {
  channel: Channel
  className?: string
  size?: 'sm' | 'md' | 'lg'
  /** Substitui o espaçamento padrão do tamanho (ex.: reservar a faixa dos selos). */
  padding?: string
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
  let hash = 0
  for (let index = 0; index < id.length; index++) {
    hash = (hash * 31 + id.charCodeAt(index)) & 0xffffffff
  }
  return GRADIENTS[Math.abs(hash) % GRADIENTS.length]
}

function logoSrc(logo: string): string {
  const value = logo.trim()
  if (!value) return ''
  if (/^https?:\/\//i.test(value)) {
    return `${apiBase()}/api/logo-proxy?url=${encodeURIComponent(value)}`
  }
  if (value.startsWith('//')) {
    return `${apiBase()}/api/logo-proxy?url=${encodeURIComponent(`https:${value}`)}`
  }
  if (/^(data:image\/|blob:|file:|app:)/i.test(value)) return value
  return value
}

function uniqueLogos(channel: Channel): string[] {
  const seen = new Set<string>()
  return [channel.logo, ...(channel.logo_candidates ?? [])]
    // Canal vindo de outro cliente pode chegar sem `logo`; ver completeChannel.
    .map(logo => (typeof logo === 'string' ? logo.trim() : ''))
    .filter(logo => {
      if (!logo || seen.has(logo)) return false
      seen.add(logo)
      return true
    })
}

interface LoadState {
  signature: string
  index: number
  loadedSrc: string
}

export default function ChannelLogo({ channel, className = '', size = 'md', padding: paddingOverride }: Props) {
  const logos = uniqueLogos(channel)
  const signature = `${channel.id}\u0000${logos.join('\u0000')}`
  const [state, setState] = useState<LoadState>({ signature, index: 0, loadedSrc: '' })
  const activeIndex = state.signature === signature ? state.index : 0
  const src = logos[activeIndex] ? logoSrc(logos[activeIndex]) : ''
  const loaded = state.signature === signature && state.loadedSrc === src && Boolean(src)
  const background = gradientFor(channel.id)
  const fontSize = size === 'sm' ? 'text-xs' : size === 'lg' ? 'text-2xl' : 'text-base'
  const padding = paddingOverride ?? (size === 'sm' ? 'p-2' : size === 'lg' ? 'p-5' : 'p-3')
  const frameClass = `relative flex ${className} ${padding} items-center justify-center overflow-hidden`

  const showLoadedImage = async (event: SyntheticEvent<HTMLImageElement>) => {
    const image = event.currentTarget
    try {
      await image.decode()
    } catch {
      if (!image.complete || image.naturalWidth === 0) return
    }
    setState(current => {
      const currentIndex = current.signature === signature ? current.index : 0
      if (currentIndex !== activeIndex) return current
      return { signature, index: activeIndex, loadedSrc: src }
    })
  }

  const tryNextLogo = () => {
    setState(current => {
      const currentIndex = current.signature === signature ? current.index : 0
      return { signature, index: currentIndex + 1, loadedSrc: '' }
    })
  }

  return (
    <div className={`${frameClass} bg-bg-elevated/70`}>
      <div
        className={`absolute inset-0 flex items-center justify-center bg-gradient-to-br ${background} ${fontSize} font-bold text-white select-none ${loaded ? 'invisible' : 'visible'}`}
        role={loaded ? undefined : 'img'}
        aria-label={loaded ? undefined : channel.title}
        title={channel.title}
      >
        {initials(channel.title)}
      </div>
      {src && (
        <img
          src={src}
          alt={channel.title}
          className={`relative block h-full w-full object-contain ${loaded ? 'visible opacity-100' : 'invisible opacity-0'}`}
          onLoad={event => { void showLoadedImage(event) }}
          onError={tryNextLogo}
          loading="lazy"
          decoding="async"
          referrerPolicy="no-referrer"
          draggable={false}
        />
      )}
    </div>
  )
}
