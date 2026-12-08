import { createRef } from 'react'
import { act, fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { SubtitleTrack } from '@/types'
import SubtitleControl from './SubtitleControl'

vi.mock('@/api/client', () => ({ apiBase: () => 'http://127.0.0.1:8472' }))

const tracks: SubtitleTrack[] = [
  { url: '/api/addons/subtitle?url=pt', lang: 'por', label: 'Português', source: 'Legendas' },
  { url: '/api/addons/subtitle?url=en', lang: 'eng', label: 'Inglês' },
]

class FakeTrack extends EventTarget {
  mode = 'disabled'
  activeCues: { text: string; getCueAsHTML?: () => DocumentFragment }[] | null = null
  /** Falas como o navegador as entrega: a marcação do WebVTT já analisada. */
  speak(...texts: string[]) {
    this.activeCues = texts.map(text => ({
      text,
      getCueAsHTML: () => {
        const fragment = document.createDocumentFragment()
        const holder = document.createElement('span')
        holder.innerHTML = text
        fragment.append(...holder.childNodes)
        return fragment
      },
    }))
    this.dispatchEvent(new Event('cuechange'))
  }
}

function setup(list?: SubtitleTrack[]) {
  const video = document.createElement('video')
  document.body.appendChild(video)
  const ref = createRef<HTMLVideoElement | null>()
  ref.current = video
  // O jsdom não cria o TextTrack do <track>; o teste fornece um para ler o modo.
  const modes = new Map<Element, FakeTrack>()
  const original = video.appendChild.bind(video)
  video.appendChild = (<T extends Node>(node: T): T => {
    const state = new FakeTrack()
    modes.set(node as unknown as Element, state)
    Object.defineProperty(node, 'track', { value: state })
    return original(node)
  }) as typeof video.appendChild
  const view = render(<SubtitleControl videoRef={ref} tracks={list} />)
  const shown = () => [...video.querySelectorAll('track')].map(element => modes.get(element)?.mode)
  const fake = (index: number) => modes.get(video.querySelectorAll('track')[index]) as FakeTrack
  return { video, view, ref, shown, fake }
}

describe('SubtitleControl', () => {
  beforeEach(() => {
    window.localStorage.clear()
    document.body.innerHTML = ''
  })

  it('não aparece sem legendas', () => {
    const { video, view } = setup([])
    expect(view.container).toBeEmptyDOMElement()
    expect(video.querySelectorAll('track')).toHaveLength(0)
    expect(setup(undefined).view.container).toBeEmptyDOMElement()
  })

  it('cria as faixas desligadas e liga a escolhida', () => {
    const { video, shown } = setup(tracks)
    const elements = [...video.querySelectorAll('track')]
    expect(elements.map(element => element.getAttribute('src'))).toEqual([
      'http://127.0.0.1:8472/api/addons/subtitle?url=pt',
      'http://127.0.0.1:8472/api/addons/subtitle?url=en',
    ])
    expect(elements[0]).toHaveAttribute('srclang', 'por')
    expect(elements[0]).toHaveAttribute('label', 'Português')
    expect(shown()).toEqual(['disabled', 'disabled'])

    fireEvent.click(screen.getByRole('button', { name: 'Legendas' }))
    expect(screen.getByRole('menuitemradio', { name: 'Desligadas' })).toHaveAttribute('aria-checked', 'true')
    expect(screen.getByText('Legendas', { selector: 'span' })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('menuitemradio', { name: /Inglês/ }))
    expect(shown()).toEqual(['disabled', 'hidden'])
    expect(screen.queryByRole('menu')).not.toBeInTheDocument()
    expect(window.localStorage.getItem('iptv_subtitle_label')).toBe('Inglês')

    fireEvent.click(screen.getByRole('button', { name: 'Legendas' }))
    fireEvent.click(screen.getByRole('menuitemradio', { name: 'Desligadas' }))
    expect(shown()).toEqual(['disabled', 'disabled'])
    expect(window.localStorage.getItem('iptv_subtitle_label')).toBe('')
  })

  it('lembra a língua escolhida no próximo título e limpa as faixas ao trocar', () => {
    window.localStorage.setItem('iptv_subtitle_label', 'Inglês')
    const { video, view, ref, shown } = setup(tracks)
    expect(shown()).toEqual(['disabled', 'hidden'])

    const next: SubtitleTrack[] = [{ url: '/api/addons/subtitle?url=outro', lang: 'eng', label: 'Inglês' }]
    view.rerender(<SubtitleControl videoRef={ref} tracks={next} />)
    expect(video.querySelectorAll('track')).toHaveLength(1)
    expect(shown()).toEqual(['hidden'])

    view.rerender(<SubtitleControl videoRef={ref} tracks={[{ url: '/x', lang: 'jpn', label: 'Japonês' }]} />)
    expect(shown()).toEqual(['disabled'])
    view.unmount()
    expect(video.querySelectorAll('track')).toHaveLength(0)
  })

  it('desenha as falas ativas como texto puro e limpa ao desligar', () => {
    const { video, fake } = setup(tracks)
    fireEvent.click(screen.getByRole('button', { name: 'Legendas' }))
    fireEvent.click(screen.getByRole('menuitemradio', { name: /Português/ }))
    expect(screen.queryByTestId('subtitle-overlay')).not.toBeInTheDocument()

    act(() => fake(0).speak('<i>Olá</i>', '  ', '<b>mundo</b>'))
    const overlay = screen.getByTestId('subtitle-overlay')
    expect(overlay.parentElement).toBe(video.parentElement)
    // A marcação sai; o que sobra é texto, nunca elemento.
    expect(overlay).toHaveTextContent('Olá mundo')
    expect(overlay.querySelector('i, b')).toBeNull()

    // Navegador sem `getCueAsHTML`: o texto cru aparece literal, sem virar elemento.
    act(() => { fake(0).activeCues = [{ text: '<script>alert(1)</script>cru' }]; fake(0).dispatchEvent(new Event('cuechange')) })
    expect(screen.getByTestId('subtitle-overlay')).toHaveTextContent('<script>alert(1)</script>cru')
    expect(screen.getByTestId('subtitle-overlay').querySelector('script')).toBeNull()

    act(() => fake(0).speak())
    expect(screen.queryByTestId('subtitle-overlay')).not.toBeInTheDocument()
    act(() => { fake(0).activeCues = null; fake(0).dispatchEvent(new Event('cuechange')) })
    expect(screen.queryByTestId('subtitle-overlay')).not.toBeInTheDocument()

    act(() => fake(0).speak('Ainda na tela'))
    fireEvent.click(screen.getByRole('button', { name: 'Legendas' }))
    fireEvent.click(screen.getByRole('menuitemradio', { name: 'Desligadas' }))
    expect(screen.queryByTestId('subtitle-overlay')).not.toBeInTheDocument()
    // Faixa desligada não desenha mais nada.
    act(() => fake(0).speak('Não deve aparecer'))
    expect(screen.queryByTestId('subtitle-overlay')).not.toBeInTheDocument()
  })

  it('funciona sem armazenamento local e sem vídeo montado', () => {
    const getItem = vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => { throw new Error('bloqueado') })
    const setItem = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw new Error('bloqueado') })
    const empty = createRef<HTMLVideoElement | null>()
    render(<SubtitleControl videoRef={empty} tracks={tracks} />)
    fireEvent.click(screen.getByRole('button', { name: 'Legendas' }))
    fireEvent.click(screen.getByRole('menuitemradio', { name: /Português/ }))
    expect(screen.getByRole('button', { name: 'Legendas' })).toHaveClass('text-violet-300')
    getItem.mockRestore()
    setItem.mockRestore()
  })
})
