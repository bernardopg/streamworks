import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fetchAddonStreams, fetchAddonSubtitles } from '@/api/client'
import type { AddonStream, AddonSubtitle } from '@/api/client'
import AddonSources, { formatSize, streamChannel, subtitleTracks } from './AddonSources'
import type { SourceTitle } from './AddonSources'

vi.mock('@/api/client', () => ({
  fetchAddonStreams: vi.fn(),
  fetchAddonSubtitles: vi.fn(),
}))

const title: SourceTitle = { id: 'tt1', name: 'Filme Um', poster: 'https://img.exemplo.invalid/um.jpg', genre: 'Drama', kind: 'movie' }

const subtitle: AddonSubtitle = {
  url: 'https://s.exemplo.invalid/pt.srt',
  lang: 'por',
  label: 'Português',
  track: '/api/addons/subtitle?url=pt',
  addon: 'org.exemplo.legendas',
}

const stream: AddonStream = {
  kind: 'url',
  name: 'Sintético',
  title: '<script>alert(1)</script>',
  headers: { Referer: 'https://cdn.exemplo.invalid/' },
  not_web_ready: true,
  quality: 'FHD',
  audio: 'dub',
  web_ready: false,
  subtitles: [{ ...subtitle, url: 'https://s.exemplo.invalid/inline.vtt', track: '/api/addons/subtitle?url=inline', label: 'Inglês', lang: 'eng', addon: undefined }],
  filename: '',
  size: 3 * 1024 ** 3,
  url: 'https://cdn.exemplo.invalid/um.m3u8',
  addon: 'org.exemplo.um',
  addon_name: 'Addon Um',
  playable: true,
  reason: '',
}

describe('AddonSources', () => {
  it('torrent pelo motor do servidor toca e mostra o aviso de P2P (ADD-08)', async () => {
    const notice = 'P2P pelo servidor: o IP do servidor entra no enxame'
    vi.mocked(fetchAddonSubtitles).mockResolvedValue({ ok: true, subtitles: [] })
    vi.mocked(fetchAddonStreams).mockResolvedValue({
      ok: true,
      streams: [{ ...stream, kind: 'infoHash', name: 'Lab', url: 'http://backend.test/api/addons/torrent/b.1.9.ab/f.mp4', p2p: true, notice, subtitles: [] }],
      addons: [{ id: 'org.exemplo.um', name: 'Addon Um', status: 'ok', message: '', count: 1 }],
    })
    const onPlay = vi.fn()
    render(<AddonSources type="movie" id="tt1" title={title} onPlay={onPlay} />)

    expect(await screen.findByText(notice)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Assistir Lab' }))
    expect(onPlay.mock.calls[0][0].url).toBe('http://backend.test/api/addons/torrent/b.1.9.ab/f.mp4')
  })

  beforeEach(() => {
    vi.resetAllMocks()
    vi.mocked(fetchAddonSubtitles).mockResolvedValue({ ok: true, subtitles: [] })
  })

  it('lista streams por addon, toca só o que é url e leva as legendas', async () => {
    vi.mocked(fetchAddonStreams).mockResolvedValue({
      ok: true,
      hidden_adult: 2,
      streams: [
        stream,
        { ...stream, kind: 'infoHash', name: '', title: '', url: undefined, playable: false, reason: 'torrent precisa de um resolvedor', size: null, quality: '', audio: '', subtitles: [] },
        { ...stream, kind: 'externalUrl', name: 'Loja', title: '', url: undefined, external_url: 'https://loja.exemplo.invalid/t', playable: false, size: 5 * 1024 ** 2, quality: '', audio: '', subtitles: [], addon: 'org.exemplo.dois', addon_name: 'Addon Dois' },
        { ...stream, kind: 'ytId', name: 'Trailer', title: '', url: undefined, yt_id: 'abcDEF123_-', playable: false, size: null, quality: '', audio: '', subtitles: [], addon: 'org.exemplo.dois', addon_name: 'Addon Dois' },
      ],
      addons: [
        { id: 'org.exemplo.um', name: 'Addon Um', status: 'ok', message: '', count: 2 },
        { id: 'org.exemplo.legendas', name: 'Legendas', status: 'ok', message: '', count: 0 },
        { id: 'org.exemplo.lento', name: 'Lento', status: 'timeout', message: 'o addon não respondeu a tempo', count: 0 },
      ],
    })
    vi.mocked(fetchAddonSubtitles).mockResolvedValue({ ok: true, subtitles: [subtitle] })
    const onPlay = vi.fn()
    const onSubtitles = vi.fn()
    const { container } = render(<AddonSources type="movie" id="tt1" alt={['tmdb:1']} title={title} onPlay={onPlay} onSubtitles={onSubtitles} />)

    expect(screen.getByText('Consultando os addons…')).toBeInTheDocument()
    expect(await screen.findByText('<script>alert(1)</script>')).toBeInTheDocument()
    expect(container.querySelector('script')).toBeNull()
    expect(fetchAddonStreams).toHaveBeenCalledWith('movie', 'tt1', expect.any(AbortSignal), ['tmdb:1'], { audio: '', binge: '' })
    expect(fetchAddonSubtitles).toHaveBeenCalledWith('movie', 'tt1', expect.any(AbortSignal), ['tmdb:1'])
    expect(screen.getByText('FHD')).toBeInTheDocument()
    expect(screen.getByText('Dublado')).toBeInTheDocument()
    expect(screen.getByText('3.0 GB · pode precisar de conversão')).toBeInTheDocument()
    expect(screen.getByText('torrent precisa de um resolvedor')).toBeInTheDocument()
    expect(screen.getByText('Indisponível')).toBeInTheDocument()
    expect(screen.getByText('5 MB')).toBeInTheDocument()
    const links = screen.getAllByRole('link', { name: 'Abrir fora' })
    expect(links.map(link => link.getAttribute('href'))).toEqual([
      'https://loja.exemplo.invalid/t',
      'https://www.youtube.com/watch?v=abcDEF123_-',
    ])
    expect(links[0]).toHaveAttribute('rel', 'noreferrer noopener')
    expect(await screen.findByText('1 legenda disponível no player.')).toBeInTheDocument()
    expect(screen.getByText('2 fontes com cara de conteúdo adulto foram ocultadas.')).toBeInTheDocument()
    expect(screen.getByText('Sem resposta: Lento (o addon não respondeu a tempo).')).toBeInTheDocument()
    await waitFor(() => expect(onSubtitles).toHaveBeenLastCalledWith([
      { url: '/api/addons/subtitle?url=pt', lang: 'por', label: 'Português', source: 'Legendas' },
    ]))

    fireEvent.click(screen.getByRole('button', { name: 'Assistir Sintético' }))
    // Um só stream toca: não há outra fonte para oferecer.
    expect(onPlay.mock.calls[0][1]).toBeUndefined()
    expect(onPlay).toHaveBeenCalledWith(expect.objectContaining({
      id: 'addon:tt1#0',
      label: 'Addon Um · Sintético',
      url: 'https://cdn.exemplo.invalid/um.m3u8',
      headers: { Referer: 'https://cdn.exemplo.invalid/' },
      quality: 'FHD',
      source: 'Addon Um',
      subtitles: [
        { url: '/api/addons/subtitle?url=inline', lang: 'eng', label: 'Inglês', source: '' },
        { url: '/api/addons/subtitle?url=pt', lang: 'por', label: 'Português', source: 'Legendas' },
      ],
    }), undefined)
  })

  describe('link que vence (portal Stalker)', () => {
    const expiring: AddonStream = { ...stream, name: 'Portal', url: 'http://live.exemplo.invalid/1?t=velho', expires: true, subtitles: [] }
    const answer = (...streams: AddonStream[]) => ({ ok: true, streams, addons: [] })
    const open = async (onPlay: () => void) => {
      const view = render(<AddonSources type="tv" id="lista:0:tv:1" title={title} onPlay={onPlay} />)
      fireEvent.click(await screen.findByRole('button', { name: 'Assistir Portal' }))
      return view
    }

    it('pede outro link na hora de tocar', async () => {
      const other = { ...stream, name: 'Fixo', addon: 'org.exemplo.dois' }
      vi.mocked(fetchAddonStreams)
        .mockResolvedValueOnce(answer(other, expiring))
        .mockResolvedValueOnce(answer(other, { ...expiring, url: 'http://live.exemplo.invalid/1?t=novo' }))
      const onPlay = vi.fn()
      await open(onPlay)
      await waitFor(() => expect(onPlay).toHaveBeenCalledTimes(1))
      expect(onPlay.mock.calls[0][0].url).toBe('http://live.exemplo.invalid/1?t=novo')
      expect(onPlay.mock.calls[0][1].map((variant: { url: string }) => variant.url)).toEqual([
        'http://live.exemplo.invalid/1?t=novo', stream.url,
      ])
    })

    it('toca o link da lista se o portal não entrega outro', async () => {
      vi.mocked(fetchAddonStreams).mockResolvedValueOnce(answer(expiring)).mockResolvedValueOnce(answer())
      const onPlay = vi.fn()
      await open(onPlay)
      await waitFor(() => expect(onPlay.mock.calls[0]?.[0].url).toBe(expiring.url))
      vi.mocked(fetchAddonStreams).mockRejectedValueOnce(new Error('fora do ar'))
      fireEvent.click(screen.getByRole('button', { name: 'Assistir Portal' }))
      await waitFor(() => expect(onPlay).toHaveBeenCalledTimes(2))
      expect(onPlay.mock.calls[1][0].url).toBe(expiring.url)
    })

    it('ficha fechada durante o pedido não abre o player', async () => {
      let finish: (value: ReturnType<typeof answer>) => void = () => {}
      vi.mocked(fetchAddonStreams)
        .mockResolvedValueOnce(answer(expiring))
        .mockReturnValueOnce(new Promise(resolve => { finish = resolve }))
      const onPlay = vi.fn()
      const view = await open(onPlay)
      const signal = vi.mocked(fetchAddonStreams).mock.calls[1][2]
      view.unmount()
      expect(signal?.aborted).toBe(true)
      finish(answer(expiring))
      await Promise.resolve()
      await Promise.resolve()
      expect(onPlay).not.toHaveBeenCalled()
    })
  })

  it('entrega os outros streams que tocam como fontes, com o escolhido primeiro', async () => {
    vi.mocked(fetchAddonStreams).mockResolvedValue({
      ok: true,
      streams: [
        { ...stream, name: 'Primeiro', url: 'https://cdn.exemplo.invalid/1.m3u8' },
        { ...stream, kind: 'infoHash', name: 'Torrent', url: undefined, playable: false, reason: 'sem resolvedor' },
        { ...stream, name: 'Segundo', url: 'https://cdn.exemplo.invalid/2.m3u8', quality: 'HD', addon: 'org.exemplo.dois', addon_name: 'Addon Dois' },
        { ...stream, name: '', url: 'https://cdn.exemplo.invalid/3.m3u8', quality: '', addon: 'org.exemplo.dois', addon_name: 'Addon Dois' },
      ],
      addons: [],
    })
    const onPlay = vi.fn()
    render(<AddonSources type="movie" id="tt1" title={title} onPlay={onPlay} />)

    fireEvent.click(await screen.findByRole('button', { name: 'Assistir Segundo' }))
    const [chosen, variants] = onPlay.mock.calls[0]
    expect(chosen).toEqual(expect.objectContaining({ id: 'addon:tt1#1', url: 'https://cdn.exemplo.invalid/2.m3u8', label: 'Addon Dois · Segundo' }))
    // Ids únicos por fonte; o torrent não entra; o escolhido vem primeiro.
    expect(variants.map((variant: { id: string }) => variant.id)).toEqual(['addon:tt1#1', 'addon:tt1#0', 'addon:tt1#2'])
    expect(variants[0]).toBe(chosen)
    expect(variants[2]).toEqual(expect.objectContaining({ label: 'Addon Dois', quality: 'HD' }))
  })

  it('avisa quando não há stream e quando a consulta falha', async () => {
    vi.mocked(fetchAddonStreams).mockResolvedValue({ ok: true, streams: [], addons: [], hidden_adult: 1 })
    const first = render(<AddonSources type="movie" id="tt1" title={title} onPlay={vi.fn()} />)
    expect(await screen.findByText('Nenhum addon habilitado tem stream para este título.')).toBeInTheDocument()
    expect(screen.getByText('1 fonte com cara de conteúdo adulto foi ocultada.')).toBeInTheDocument()
    first.unmount()

    vi.mocked(fetchAddonStreams).mockRejectedValue(new Error('HTTP 502'))
    vi.mocked(fetchAddonSubtitles).mockRejectedValue(new Error('HTTP 502'))
    render(<AddonSources type="movie" id="tt2" title={title} onPlay={vi.fn()} />)
    expect(await screen.findByRole('alert')).toHaveTextContent('HTTP 502')
  })

  it('em modo discreto some quando nenhum addon atende o título', async () => {
    vi.mocked(fetchAddonStreams).mockResolvedValue({ ok: true, streams: [], addons: [] })
    vi.mocked(fetchAddonSubtitles).mockResolvedValue({ ok: true, subtitles: [subtitle, { ...subtitle, url: 'https://s.exemplo.invalid/en.srt', track: '/api/addons/subtitle?url=en' }] })
    const onSubtitles = vi.fn()
    const { container, rerender } = render(<AddonSources quiet heading="Mais fontes" type="movie" id="tt1" title={title} onPlay={vi.fn()} onSubtitles={onSubtitles} />)
    await waitFor(() => expect(onSubtitles).toHaveBeenLastCalledWith(expect.arrayContaining([expect.objectContaining({ lang: 'por' })])))
    expect(container).toBeEmptyDOMElement()

    // Addon que falhou aparece mesmo no modo discreto.
    vi.mocked(fetchAddonStreams).mockResolvedValue({
      ok: true, streams: [], addons: [{ id: 'a', name: 'Lento', status: 'timeout', message: 'o addon não respondeu a tempo', count: 0 }],
    })
    rerender(<AddonSources quiet heading="Mais fontes" type="movie" id="tt2" title={title} onPlay={vi.fn()} />)
    expect(await screen.findByText('Mais fontes')).toBeInTheDocument()
    expect(screen.getByText('2 legendas disponíveis no player.')).toBeInTheDocument()
  })

  it('não repete a fonte que a ficha já toca', async () => {
    const house = { ...stream, addon: 'streamworks', addon_name: 'StreamWorks', subtitles: [] }
    vi.mocked(fetchAddonStreams).mockResolvedValue({
      ok: true,
      streams: [house, { ...house, url: 'https://cdn.exemplo.invalid/copia-4k.mkv', quality: '4K' }],
      addons: [{ id: 'streamworks', name: 'StreamWorks', status: 'ok', message: '', count: 2 }],
    })
    const onPlay = vi.fn()
    const { container, rerender } = render(<AddonSources quiet heading="Mais fontes" excludeUrl={stream.url} type="movie" id="tt1" title={title} onPlay={onPlay} />)
    expect(await screen.findByText('StreamWorks')).toBeInTheDocument()
    const buttons = screen.getAllByRole('button')
    expect(buttons).toHaveLength(1)
    fireEvent.click(buttons[0])
    expect(onPlay).toHaveBeenCalledWith(expect.objectContaining({ url: 'https://cdn.exemplo.invalid/copia-4k.mkv' }), undefined)

    // Só a própria fonte: em modo discreto a seção some.
    vi.mocked(fetchAddonStreams).mockResolvedValue({ ok: true, streams: [house], addons: [] })
    rerender(<AddonSources quiet heading="Mais fontes" excludeUrl={stream.url} type="movie" id="tt3" title={title} onPlay={onPlay} />)
    await waitFor(() => expect(container).toBeEmptyDOMElement())
  })
})

describe('helpers de fonte', () => {
  it('formata tamanhos', () => {
    expect(formatSize(null)).toBe('')
    expect(formatSize(1024)).toBe('1 MB')
    expect(formatSize(700 * 1024 ** 2)).toBe('700 MB')
    expect(formatSize(2.5 * 1024 ** 3)).toBe('2.5 GB')
  })

  it('monta o canal do player sem cabeçalhos nem legendas vazios', () => {
    const channel = streamChannel({ ...stream, headers: {}, url: undefined, quality: '' }, { ...title, kind: 'episode', genre: '' })
    expect(channel.url).toBe('')
    expect(channel.headers).toBeUndefined()
    expect(channel.subtitles).toBeUndefined()
    expect(channel.clear_keys).toBeUndefined()
    // ADD-18: as chaves ClearKey do stream chegam ao canal do player.
    const keys = { '00112233445566778899aabbccddeeff': 'ffeeddccbbaa99887766554433221100' }
    expect(streamChannel({ ...stream, clear_keys: keys }, title).clear_keys).toEqual(keys)
    expect(streamChannel({ ...stream, clear_keys: {} }, title).clear_keys).toBeUndefined()
    expect(channel.quality).toBe('HD')
    expect(channel.catalog).toEqual(expect.objectContaining({ kind: 'episode', genre: '' }))
  })

  it('junta legendas sem repetir a mesma URL', () => {
    const tracks = subtitleTracks([subtitle], [subtitle, { ...subtitle, url: 'https://s.exemplo.invalid/b.srt', addon: 'desconhecido' }], {})
    expect(tracks.map(track => track.source)).toEqual(['', ''])
    expect(tracks).toHaveLength(2)
  })

  it('episódio de série: pede o grupo do anterior e o áudio preferido, e lembra o grupo que tocou', async () => {
    localStorage.setItem('iptv_addon_audio', 'dub')
    localStorage.setItem('iptv_addon_binge_v1', JSON.stringify({ sx1: { group: 'rel-a', at: 1 } }))
    vi.mocked(fetchAddonStreams).mockResolvedValue({
      ok: true,
      streams: [
        { ...stream, name: 'Mesmo release', binge_group: 'rel-a' },
        { ...stream, name: 'Outro release', binge_group: 'rel-b', url: 'https://cdn.exemplo.invalid/b.m3u8' },
      ],
      addons: [{ id: 'org.exemplo.um', name: 'Addon Um', status: 'ok', message: '', count: 2 }],
    })
    const onPlay = vi.fn()
    const episode: SourceTitle = { ...title, id: 'sx1:1:2', kind: 'episode' }
    render(<AddonSources type="series" id="sx1:1:2" title={episode} series="sx1" onPlay={onPlay} />)
    expect(await screen.findByText('Mesma fonte do episódio anterior')).toBeInTheDocument()
    expect(screen.getAllByText('Mesma fonte do episódio anterior')).toHaveLength(1)
    expect(fetchAddonStreams).toHaveBeenCalledWith('series', 'sx1:1:2', expect.any(AbortSignal), [], { audio: 'dub', binge: 'rel-a' })

    fireEvent.click(screen.getByRole('button', { name: 'Assistir Outro release' }))
    const [chosen, variants] = onPlay.mock.calls[0]
    // Progresso do título: o mesmo para qualquer stream.
    expect(chosen.progress_key).toBe('addon:episode:sx1:1:2')
    expect(variants.every((variant: { progress_key?: string }) => variant.progress_key === 'addon:episode:sx1:1:2')).toBe(true)
    expect(JSON.parse(localStorage.getItem('iptv_addon_binge_v1') ?? '{}').sx1.group).toBe('rel-b')
    localStorage.clear()
  })
})
