import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { Channel } from '@/types'
import ChannelLogo, { forgetFailedLogos } from './ChannelLogo'

const channel: Channel = {
  id: 'espn',
  title: 'ESPN HD',
  url: 'http://stream.test/espn.m3u8',
  logo: 'https://cdn.example/espn.png',
  group: 'Esportes',
  source: 'br',
  quality: 'HD',
  tvg_id: 'espn',
}

describe('ChannelLogo', () => {
  beforeEach(() => {
    window.electron = undefined
    forgetFailedLogos()
  })

  it('logo que falhou não é pedido de novo por outro card do mesmo canal', () => {
    const withCandidates = {
      ...channel,
      logo: 'http://morto.example/espn.png',
      logo_candidates: ['http://morto.example/espn.png', 'https://cdn.example/ok.png'],
    }
    const ok = '/api/logo-proxy?url=https%3A%2F%2Fcdn.example%2Fok.png'
    const first = render(<ChannelLogo channel={withCandidates} />)
    fireEvent.error(screen.getByAltText('ESPN HD'))
    expect(screen.getByAltText('ESPN HD')).toHaveAttribute('src', ok)
    first.unmount()

    // Outra tela, mesmo canal: começa direto no candidato que funciona.
    render(<ChannelLogo channel={withCandidates} />)
    expect(screen.getByAltText('ESPN HD')).toHaveAttribute('src', ok)
  })

  it('trocar de fonte com o mesmo logo mantém a imagem no lugar do monograma', async () => {
    const view = render(<ChannelLogo channel={channel} />)
    const image = screen.getByAltText('ESPN HD') as HTMLImageElement
    image.decode = () => Promise.resolve()
    fireEvent.load(image)
    await waitFor(() => expect(image).toHaveClass('visible'))

    // Mesmo `src`: o navegador não dispara `load` outra vez.
    view.rerender(<ChannelLogo channel={{ ...channel, id: 'espn-2', source: 'outra' }} />)
    expect(screen.getByAltText('ESPN HD')).toHaveClass('visible')
    expect(screen.queryByRole('img', { name: 'ESPN HD', hidden: false })).toBe(image)
  })

  it('a falha expira: logo que voltou ao ar é tentado de novo', () => {
    const now = vi.spyOn(Date, 'now').mockReturnValue(1_000)
    try {
      const first = render(<ChannelLogo channel={channel} />)
      fireEvent.error(screen.getByAltText('ESPN HD'))
      expect(screen.queryByAltText('ESPN HD')).not.toBeInTheDocument()
      first.unmount()

      now.mockReturnValue(1_000 + 5 * 60_000 + 1)
      render(<ChannelLogo channel={channel} />)
      expect(screen.getByAltText('ESPN HD')).toBeInTheDocument()
    } finally {
      now.mockRestore()
    }
  })

  it('usa proxy de logo relativo no navegador para funcionar via IP/LAN', () => {
    render(<ChannelLogo channel={channel} />)

    expect(screen.getByAltText('ESPN HD')).toHaveAttribute(
      'src',
      '/api/logo-proxy?url=https%3A%2F%2Fcdn.example%2Fespn.png',
    )
  })

  it('mantem URL absoluta do backend no Electron', () => {
    window.electron = {} as Window['electron']

    render(<ChannelLogo channel={channel} />)

    expect(screen.getByAltText('ESPN HD')).toHaveAttribute(
      'src',
      'http://127.0.0.1:8472/api/logo-proxy?url=https%3A%2F%2Fcdn.example%2Fespn.png',
    )
  })

  it('mantém fallback estável até a imagem terminar de decodificar', async () => {
    render(<ChannelLogo channel={channel} />)

    const image = screen.getByAltText('ESPN HD')
    expect(image).toHaveClass('invisible')
    Object.defineProperty(image, 'decode', { value: vi.fn().mockResolvedValue(undefined) })
    fireEvent.load(image)

    await waitFor(() => expect(image).toHaveClass('visible'))
  })

  it('tenta o proximo candidato quando a logo principal falha', () => {
    render(
      <ChannelLogo
        channel={{
          ...channel,
          logo_candidates: [
            'https://cdn.example/espn.png',
            'https://raw.githubusercontent.com/tv-logo/tv-logos/main/countries/brazil/espn-br.png',
          ],
        }}
      />,
    )

    const img = screen.getByAltText('ESPN HD')
    fireEvent.error(img)

    expect(img).toHaveAttribute(
      'src',
      '/api/logo-proxy?url=https%3A%2F%2Fraw.githubusercontent.com%2Ftv-logo%2Ftv-logos%2Fmain%2Fcountries%2Fbrazil%2Fespn-br.png',
    )
  })

  it.each([
    ['//cdn.example/x.png', '/api/logo-proxy?url=https%3A%2F%2Fcdn.example%2Fx.png'],
    ['data:image/png;base64,AAA', 'data:image/png;base64,AAA'],
    ['assets/local.png', 'assets/local.png'],
  ])('resolve %s para a origem certa', (logo, expected) => {
    render(<ChannelLogo channel={{ ...channel, logo }} size="sm" />)
    expect(screen.getByAltText('ESPN HD')).toHaveAttribute('src', expected)
  })

  it('sem logo mostra só o monograma, em tamanho grande', () => {
    const { container } = render(<ChannelLogo channel={{ ...channel, logo: ' ' }} size="lg" padding="p-1" />)
    expect(screen.queryByAltText('ESPN HD')).not.toBeInTheDocument()
    expect(container.querySelector('.p-1')).not.toBeNull()
  })

  it('não quebra com canal sem logo', () => {
    const bare = { id: 'x', title: 'Sem Logo', url: 'http://x', group: 'G', source: 's', quality: 'HD', tvg_id: 'x', logo_candidates: [undefined] } as unknown as Channel
    const { container } = render(<ChannelLogo channel={bare} />)
    expect(container.querySelector('img')).toBeNull()
    expect(container.textContent).not.toBe('')
  })
})
