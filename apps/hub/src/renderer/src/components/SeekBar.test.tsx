import { createRef } from 'react'
import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import SeekBar from '@/components/SeekBar'

function setup(opts: { paused?: boolean; deferScrub?: boolean; currentSrc?: string } = {}) {
  const video = document.createElement('video')
  Object.defineProperty(video, 'paused', { configurable: true, get: () => opts.paused ?? false })
  Object.defineProperty(video, 'currentSrc', { configurable: true, value: opts.currentSrc ?? '' })
  video.pause = vi.fn()
  video.play = vi.fn(() => Promise.resolve())
  const videoRef = createRef<HTMLVideoElement>() as { current: HTMLVideoElement | null }
  videoRef.current = video
  const onSeek = vi.fn()
  render(
    <SeekBar deferScrub={opts.deferScrub} videoRef={videoRef} position={30} duration={100} onSeek={onSeek} formatTime={s => `t${Math.round(s)}`} />,
  )
  const slider = screen.getByRole('slider', { name: 'Posição do vídeo' })
  // Trilha de 200px a partir de x=0: cada pixel vale 0,5 s.
  slider.getBoundingClientRect = () => ({ left: 0, right: 200, top: 0, bottom: 20, width: 200, height: 20 }) as DOMRect
  return { video, onSeek, slider }
}

describe('SeekBar', () => {
  it('durante a conversão só solicita o ponto final ao soltar', () => {
    const { onSeek, slider } = setup({ deferScrub: true })
    fireEvent.pointerDown(slider, { button: 0, clientX: 20 })
    fireEvent.pointerMove(slider, { clientX: 140 })
    expect(onSeek).not.toHaveBeenCalled()
    fireEvent.pointerUp(slider, { clientX: 180 })
    expect(onSeek).toHaveBeenCalledExactlyOnceWith(90)
  })


  it('hover mostra o timestamp do ponto sem buscar', () => {
    const { onSeek, slider } = setup()
    fireEvent.pointerEnter(slider)
    fireEvent.pointerMove(slider, { clientX: 100 })
    expect(screen.getByTestId('seek-preview')).toHaveTextContent('t50')
    expect(onSeek).not.toHaveBeenCalled()
    fireEvent.pointerLeave(slider)
    expect(screen.queryByTestId('seek-preview')).not.toBeInTheDocument()
  })

  it('clicar pausa, arrastar busca e soltar retoma o que estava tocando', () => {
    const { video, onSeek, slider } = setup({ paused: false })
    fireEvent.pointerDown(slider, { clientX: 40, button: 0 })
    expect(video.pause).toHaveBeenCalled()
    expect(onSeek).toHaveBeenLastCalledWith(20)
    expect(slider).toHaveAttribute('aria-valuenow', '20')

    fireEvent.pointerMove(slider, { clientX: 150 })
    expect(onSeek).toHaveBeenLastCalledWith(75)

    fireEvent.pointerUp(slider, { clientX: 300, clientY: 10 })
    expect(onSeek).toHaveBeenLastCalledWith(100)
    expect(video.play).toHaveBeenCalled()
    expect(screen.queryByTestId('seek-preview')).not.toBeInTheDocument()
  })

  it('não retoma vídeo que já estava pausado e ignora botão direito', () => {
    const { video, onSeek, slider } = setup({ paused: true })
    fireEvent.pointerDown(slider, { clientX: 40, button: 2 })
    expect(onSeek).not.toHaveBeenCalled()
    fireEvent.pointerDown(slider, { clientX: 40, button: 0 })
    fireEvent.pointerUp(slider, { clientX: 60, clientY: 10 })
    expect(onSeek).toHaveBeenLastCalledWith(30)
    expect(video.play).not.toHaveBeenCalled()
    expect(screen.getByTestId('seek-preview')).toHaveTextContent('t30')
  })

  it('preview de frame só usa fonte progressiva reabrível', () => {
    const { slider } = setup({ currentSrc: 'iptv://stream?url=http%3A%2F%2Fx%2Fmovie.mp4' })
    fireEvent.pointerEnter(slider)
    fireEvent.pointerMove(slider, { clientX: 100 })
    const preview = screen.getByTestId('seek-preview').querySelector('video') as HTMLVideoElement
    expect(preview.getAttribute('src')).toContain('movie.mp4')
    expect(preview.currentTime).toBe(50)
    fireEvent(preview, new Event('seeked'))
    expect(preview).not.toHaveClass('invisible')
    fireEvent(preview, new Event('error'))
    expect(screen.getByTestId('seek-preview').querySelector('video')).toBeNull()
  })

  it('não abre preview sobre blob de MSE', () => {
    const { slider } = setup({ currentSrc: 'blob:http://localhost/abc' })
    fireEvent.pointerEnter(slider)
    fireEvent.pointerMove(slider, { clientX: 100 })
    expect(screen.getByTestId('seek-preview').querySelector('video')).toBeNull()
  })
})
