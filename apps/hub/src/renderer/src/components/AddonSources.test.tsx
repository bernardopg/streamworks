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

  it('torrent da conta debrid: selo só quando o serviço confirma o cache (ADD-07)', async () => {
    const torrent = { ...stream, kind: 'infoHash' as const, url: undefined, playable: false, reason: 'atualize o aplicativo', subtitles: [], headers: {}, info_hash: 'a'.repeat(40), file_idx: 0, filename: 'lua.mkv' }
    vi.mocked(fetchAddonSubtitles).mockResolvedValue({ ok: true, subtitles: [] })
    vi.mocked(fetchAddonStreams).mockResolvedValue({
      ok: true,
      streams: [
        { ...torrent, name: 'Pronto', debrid: { service: 'torbox', name: 'TorBox', cached: true } },
        { ...torrent, name: 'Talvez', file_idx: undefined, debrid: { service: 'realdebrid', name: 'Real-Debrid', cached: null }, playable: true, url: 'http://backend.test/api/addons/torrent/b/f', p2p: true, notice: 'P2P pelo servidor' },
        { ...torrent, name: 'Fora' },
      ],
      addons: [],
    })
    const onPlay = vi.fn()
    render(<AddonSources type="movie" id="tt1" title={title} onPlay={onPlay} />)
    fireEvent.click(await screen.findByRole('button', { name: 'Assistir Pronto' }))
    const [chosen, variants] = onPlay.mock.calls[0]
    expect(chosen).toMatchObject({ url: '', debrid: { info_hash: torrent.info_hash, file_idx: 0, filename: 'lua.mkv', name: 'TorBox' } })
    expect(variants).toHaveLength(2)
    expect(variants[1].debrid.file_idx).toBeNull()
    expect(screen.getAllByText('Em cache')).toHaveLength(1)
    expect(screen.getByText(/pela sua conta TorBox/)).toBeInTheDocument()
    expect(screen.getByText(/Real-Debrid não informa se está em cache/)).toBeInTheDocument()
    expect(screen.getByText('Se o debrid falhar: P2P pelo servidor')).toBeInTheDocument()
    // Sem conta que o entregue, continua indisponível e com o motivo.
    expect(screen.queryByRole('button', { name: 'Assistir Fora' })).not.toBeInTheDocument()
    expect(screen.getByText('atualize o aplicativo')).toBeInTheDocument()
  })

  it('NZB e AceStream: selo por tipo, aviso de P2P e motivo sem quem entregue (ADD-21)', async () => {
    const pending = { ...stream, url: undefined, playable: false, reason: 'atualize o aplicativo', subtitles: [], headers: {}, size: null, title: '' }
    const notice = 'P2P: o IP da máquina do motor fica visível a outros participantes'
    vi.mocked(fetchAddonStreams).mockResolvedValue({
      ok: true,
      streams: [
        { ...pending, kind: 'nzb', name: 'Jornal', nzb_id: 'n1', filename: 'lua.mkv', resolver: { service: 'torbox', name: 'TorBox', cached: true } },
        { ...pending, kind: 'acestream', name: 'Jogo', ace_id: 'c'.repeat(40), p2p: true, notice, resolver: { service: 'acestream', name: 'AceStream', cached: null } },
        { ...pending, kind: 'acestream', name: 'Parado', ace_id: 'd'.repeat(40), p2p: true, notice, reason: 'nenhum motor AceStream configurado' },
        // Servidor que anuncia quem entrega, mas não o id: não há o que pedir.
        { ...pending, kind: 'nzb', name: 'Sem id', resolver: { service: 'torbox', name: 'TorBox', cached: null } },
      ],
      addons: [],
    })
    const onPlay = vi.fn()
    render(<AddonSources type="movie" id="tt1" title={title} onPlay={onPlay} />)
    fireEvent.click(await screen.findByRole('button', { name: 'Assistir Jogo' }))
    const [chosen, variants] = onPlay.mock.calls[0]
    expect(chosen).toMatchObject({ url: '', resolver: { kind: 'acestream', id: 'c'.repeat(40), name: 'AceStream' } })
    expect(variants).toHaveLength(2)
    expect(variants[1]).toMatchObject({ url: '', resolver: { kind: 'nzb', id: 'n1', filename: 'lua.mkv', name: 'TorBox' } })
    expect(screen.getAllByText('AceStream')).toHaveLength(2)
    expect(screen.getAllByText('Usenet')).toHaveLength(2)
    expect(screen.getAllByText('Em cache')).toHaveLength(1)
    expect(screen.getAllByText(notice)).toHaveLength(2)
    expect(screen.getByText(/só quando você escolher/)).toBeInTheDocument()
    expect(screen.getByText('nenhum motor AceStream configurado')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Assistir Parado' })).not.toBeInTheDocument()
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

  it('stream de link que vence leva ao player o que é preciso para pedir outro', async () => {
    const expiring: AddonStream = { ...stream, name: 'Portal', title: 'Canal', url: 'http://live.exemplo.invalid/1', expires: true, subtitles: [] }
    vi.mocked(fetchAddonStreams).mockResolvedValue({
      ok: true,
      streams: [expiring, { ...stream, name: 'Fixo', addon: 'org.exemplo.dois' }, { ...expiring, url: 'http://live.exemplo.invalid/2' }],
      addons: [],
    })
    const onPlay = vi.fn()
    render(<AddonSources type="tv" id="lista:0:tv:1" alt={['tmdb:1']} title={title} onPlay={onPlay} />)
    const buttons = await screen.findAllByRole('button', { name: 'Assistir Portal' })
    fireEvent.click(buttons[1])
    const [chosen, sources] = onPlay.mock.calls[0]
    const identity = { type: 'tv', id: 'lista:0:tv:1', alt: ['tmdb:1'], addon: 'org.exemplo.um', name: 'Portal', title: 'Canal' }
    expect(chosen.temporary).toEqual({ ...identity, position: 1 })
    expect(sources.map((source: { temporary?: unknown }) => source.temporary)).toEqual([
      { ...identity, position: 1 }, { ...identity, position: 0 }, undefined,
    ])
    // Quem pede o link é o player, ao abrir: a ficha não gasta um a mais.
    expect(fetchAddonStreams).toHaveBeenCalledTimes(1)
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
