import { beforeEach, describe, expect, it } from 'vitest'
import type { Channel } from '@/types'
import { channelToGroup } from './groups'
import * as library from './library'

function channel(id: string, extra: Partial<Channel> = {}): Channel {
  return { id, title: `Canal ${id}`, url: `http://x/${id}`, logo: '', group: 'G', source: 's', quality: 'HD', tvg_id: id, ...extra }
}

beforeEach(() => localStorage.clear())

describe('library', () => {
  it('tira o título da lista por qualquer fonte, cada uma com data acima da sua, e não mexe nos outros', () => {
    const at = (updated_at: number, ...ids: string[]) => ({ updated_at, position: 25, duration: 120, finished: false, ids })
    const start = library.mergeProgress(library.EMPTY_LIBRARY, {
      vod_a: at(1, 'vod_b'), vod_b: at(100, 'vod_c'), vod_c: at(3), vod_x: at(4, 'vod_y'),
    })
    const state = library.saveVodProgress(start, start.vodProgress.vod_c.channel, 0, 120, 12)
    expect(library.continueWatching(state).map(entry => entry.channel.id)).toEqual(['vod_x'])
    // Cada uma passa só da própria data: o servidor corta a que está no futuro.
    for (const [id, updatedAt] of [['vod_a', 12], ['vod_b', 101], ['vod_c', 12]] as const) {
      expect(state.vodProgress[id]).toMatchObject({ deleted: true, updatedAt })
    }
    // O aparelho que ainda tem a fonte mais nova não a traz de volta.
    expect(library.continueWatching(library.mergeProgress(state, { vod_b: at(100, 'vod_c') }))).toHaveLength(1)
  })

  it('migra favoritos e recentes da v1 e carimba quando há dados', () => {
    localStorage.setItem('iptv_favorites_v1', JSON.stringify([channel('a'), { id: '' }, 'lixo']))
    localStorage.setItem('iptv_history_v1', JSON.stringify([channel('h')]))
    const state = library.loadLibrary(42)
    expect(state.favorites).toEqual([{ key: 'a', channel: channel('a'), addedAt: 0 }])
    expect(state.history.map(item => item.id)).toEqual(['h'])
    expect(state.updatedAt).toBe(42)

    localStorage.clear()
    expect(library.loadLibrary(42)).toEqual(library.EMPTY_LIBRARY)
    localStorage.setItem('iptv_favorites_v1', '{ruim')
    expect(library.loadLibrary(42).favorites).toEqual([])
  })

  it('lê e grava a v2 descartando entradas inválidas', () => {
    library.saveLibrary({
      updatedAt: 7,
      favorites: [{ key: 'K', channel: channel('a'), addedAt: 1 }, { key: '', channel: channel('b'), addedAt: 1 }],
      history: [channel('h'), { id: 1 } as unknown as Channel],
      vodProgress: {
        m: { channel: channel('m'), position: 100, duration: 200, updatedAt: 1 },
        bad: { channel: channel('x'), position: Number.NaN, duration: 1, updatedAt: 1 },
      },
    })
    const state = library.loadLibrary()
    expect(state.updatedAt).toBe(7)
    expect(state.favorites.map(entry => entry.key)).toEqual(['K'])
    expect(state.history.map(item => item.id)).toEqual(['h'])
    expect(Object.keys(state.vodProgress)).toEqual(['m'])
    localStorage.setItem(library.LIBRARY_KEY, JSON.stringify({ updatedAt: 'x', vodProgress: 3 }))
    expect(library.loadLibrary()).toEqual(library.EMPTY_LIBRARY)
  })

  it('completa canais vindos de outro cliente sem os campos de texto', () => {
    // O app Android omite campo vazio: canal sem logo chega sem `logo`.
    const bare = { id: 'x', url: 'http://x/x', quality: 'HD', logo_candidates: ['a', 3] } as unknown as Channel
    const state = library.fromDocument({
      updated_at: 9,
      favorites: [{ key: 'K', channel: bare, addedAt: 1 }],
      history: [bare, { id: 'y', logo: null, logo_candidates: 'x' } as unknown as Channel],
      vod_progress: { v: { channel: bare, position: 10, duration: 100, updatedAt: 1 } },
    })
    const filled = { id: 'x', url: 'http://x/x', quality: 'HD', title: '', logo: '', group: '', source: '', tvg_id: '', logo_candidates: ['a'] }
    expect(state.favorites[0].channel).toEqual(filled)
    expect(state.history[0]).toEqual(filled)
    expect(state.history[1]).toEqual({ id: 'y', title: '', url: '', logo: '', group: '', source: '', tvg_id: '', quality: 'SD' })
    expect(state.vodProgress.v.channel.logo).toBe('')
  })

  it('converte para o documento do backend e de volta', () => {
    const state = library.toggleFavorite(library.EMPTY_LIBRARY, channelToGroup(channel('a')), 5)
    const document = library.toDocument(state)
    expect(document.updated_at).toBe(5)
    expect(library.fromDocument(document)).toEqual(state)
  })

  it('favorita pelo grupo e reconhece favoritos antigos pela variante', () => {
    const group = { ...channelToGroup(channel('v1')), key: 'GRUPO' }
    let state = library.toggleFavorite(library.EMPTY_LIBRARY, group, 1)
    expect(state.favorites[0].key).toBe('GRUPO')
    expect(library.groupIsFavorite(library.favoriteKeys(state), group)).toBe(true)

    const legacy = { ...library.EMPTY_LIBRARY, favorites: [{ key: 'v1', channel: channel('v1'), addedAt: 0 }] }
    expect(library.groupIsFavorite(library.favoriteKeys(legacy), group)).toBe(true)
    state = library.toggleFavorite(legacy, group, 2)
    expect(state.favorites).toEqual([])
  })

  it('atualiza chaves antigas e URLs dos favoritos resolvidos', () => {
    const fresh = { ...channelToGroup(channel('v2', { url: 'http://novo' })), key: 'GRUPO' }
    const state = {
      ...library.EMPTY_LIBRARY,
      favorites: [
        { key: 'v1', channel: channel('v1'), addedAt: 1 },
        { key: 'GRUPO', channel: channel('v2'), addedAt: 2 },
        { key: 'outro', channel: channel('o'), addedAt: 3 },
      ],
    }
    const next = library.refreshFavorites(state, { v1: fresh, GRUPO: fresh }, 9)
    expect(next.favorites.map(entry => [entry.key, entry.channel.url])).toEqual([
      ['GRUPO', 'http://novo'],
      ['outro', 'http://x/o'],
    ])
    expect(next.updatedAt).toBe(9)
    expect(library.refreshFavorites(next, { GRUPO: fresh }, 10)).toBe(next)
  })

  it('importa exportações v2 e listas v1 sem duplicar', () => {
    const base = { ...library.EMPTY_LIBRARY, favorites: [{ key: 'A', channel: channel('a'), addedAt: 1 }] }
    const { state, imported } = library.importFavorites(base, [
      { key: 'A', channel: channel('a2'), addedAt: 0 },
      channel('b'),
      { key: 'C' },
      null,
    ], 3)
    expect(imported).toBe(2)
    expect(state.favorites.map(entry => [entry.key, entry.channel.id, entry.addedAt])).toEqual([
      ['A', 'a2', 3],
      ['b', 'b', 3],
    ])
  })

  it('mantém recentes únicos e limitados', () => {
    let state = library.EMPTY_LIBRARY
    for (let i = 0; i < library.MAX_HISTORY + 3; i += 1) state = library.pushHistory(state, channel(`c${i}`), i)
    state = library.pushHistory(state, channel('c5'), 99)
    expect(state.history).toHaveLength(library.MAX_HISTORY)
    expect(state.history[0].id).toBe('c5')
    expect(library.removeHistory(state, 'c5', 100).history.some(item => item.id === 'c5')).toBe(false)
    expect(library.clearHistory(state, 101)).toMatchObject({ history: [], updatedAt: 101 })
  })

  it('filme que caiu em várias fontes fica uma vez só nos recentes', () => {
    let state = library.pushHistory(library.EMPTY_LIBRARY, channel('vod_a'), 1)
    for (const id of ['vod_a', 'vod_b', 'vod_c']) {
      state = library.pushHistory(state, { ...channel(id), progress_key: 'vod_a' }, 2)
    }
    state = library.pushHistory(state, channel('canal'), 3)
    expect(state.history.map(item => item.id)).toEqual(['canal', 'vod_c'])
  })

  it('vídeo curto de outra fonte não apaga nem troca o ponto do filme', () => {
    const state = library.saveVodProgress(library.EMPTY_LIBRARY, channel('vod_a'), 3000, 6000, 1)
    // Aviso de "fora do ar" com 90 s: no começo, no meio e no fim.
    for (const position of [5, 45, 90]) expect(library.saveVodProgress(state, channel('vod_a'), position, 90, 2)).toBe(state)
    // Outro corte do mesmo filme continua valendo.
    expect(library.saveVodProgress(state, channel('vod_a'), 3100, 5400, 2).vodProgress.vod_a.position).toBe(3100)
  })

  it('duração salva errada não trava o progresso do filme', () => {
    // Uma lista HLS que juntava os episódios salvou 20 horas.
    const state = library.saveVodProgress(library.EMPTY_LIBRARY, channel('vod_a'), 3000, 72_000, 1)
    expect(library.saveVodProgress(state, channel('vod_a'), 3100, 6000, 2).vodProgress.vod_a).toMatchObject({ position: 3100, duration: 6000 })
  })

  it('título gravado pelo Android antigo vira o id do catálogo e continua sendo filme', () => {
    const film = (id: string) => ({ ...channel(id), source_ids: ['vod_b', 7] })
    const point = (id: string, position: number, updatedAt: number) => ({ channel: film(id), position, duration: 6000, updatedAt })
    const state = library.fromDocument({
      updated_at: 1,
      // O Hub e o Android antigo gravaram o mesmo filme, cada um do seu jeito.
      favorites: ['vod:vod_a', 'vod_a'].map(id => ({ key: id, channel: film(id), addedAt: 1 })),
      history: [film('vod:vod_a'), channel('vod:outro'), film('vod_a')],
      vod_progress: { 'vod:vod_a': point('vod:vod_a', 900, 5), vod_a: point('vod_a', 100, 2) },
    } as never)
    expect(state.favorites).toHaveLength(1)
    expect(state.history).toHaveLength(2)
    expect(state.favorites[0]).toMatchObject({ key: 'vod_a', channel: { id: 'vod_a' } })
    expect(state.history[0]).toMatchObject({ id: 'vod_a', source_ids: ['vod_b'], catalog: { kind: 'movie' } })
    expect(state.history[1]).toMatchObject({ id: 'vod:outro' })
    expect(state.history[1].catalog).toBeUndefined()
    expect(Object.keys(state.vodProgress)).toEqual(['vod_a'])
    expect(state.vodProgress.vod_a.position).toBe(900)
  })

  it('grava, poda e remove o progresso de VOD', () => {
    const movie = channel('m')
    let state = library.saveVodProgress(library.EMPTY_LIBRARY, movie, 600, 1200, 1)
    expect(library.continueWatching(state)).toEqual([{ channel: movie, position: 600, duration: 1200, updatedAt: 1 }])
    expect(library.saveVodProgress(state, movie, 600, 0, 2)).toBe(state)
    expect(library.saveVodProgress(state, movie, Number.NaN, 10, 2)).toBe(state)
    expect(library.saveVodProgress(library.EMPTY_LIBRARY, movie, 5, 1200, 2)).toBe(library.EMPTY_LIBRARY)
    state = library.saveVodProgress(state, movie, 1190, 1200, 3)
    expect(state.vodProgress.m).toMatchObject({ finished: true, position: 1190 })
    expect(library.continueWatching(state)).toEqual([])
    state = library.EMPTY_LIBRARY

    for (let i = 0; i < library.MAX_VOD_PROGRESS + 2; i += 1) {
      state = library.saveVodProgress(state, channel(`m${i}`), 100, 1000, i)
    }
    expect(Object.keys(state.vodProgress)).toHaveLength(library.MAX_VOD_PROGRESS)
    expect(state.vodProgress.m0).toBeUndefined()
    expect(library.continueWatching(state)[0].channel.id).toBe(`m${library.MAX_VOD_PROGRESS + 1}`)
  })

  it('título assistido ou tirado da lista guarda o registro e só volta se for visto de novo', () => {
    const movie = channel('m')
    let state = library.saveVodProgress(library.EMPTY_LIBRARY, movie, 600, 1200, 10)
    // Relógio atrasado: a posição nova ainda vence a que ela substitui.
    state = library.saveVodProgress(state, movie, 700, 1200, 5)
    expect(state.vodProgress.m).toMatchObject({ position: 700, updatedAt: 11 })
    state = library.saveVodProgress(state, movie, 0, 1200, 20)
    expect(state.vodProgress.m).toMatchObject({ deleted: true, updatedAt: 20 })
    expect(library.resumePoint(state, 'm')).toBeUndefined()
    expect(library.saveVodProgress(state, movie, 3, 1200, 21)).toBe(state)
    // Um aparelho atrasado não ressuscita o título.
    expect(library.mergeProgress(state, { m: { updated_at: 15, position: 90, duration: 1200 } })).toBe(state)
    state = library.saveVodProgress(state, movie, 1199, 1200, 30)
    expect(library.saveVodProgress(state, movie, 1200, 1200, 31)).toBe(state)
    expect(library.saveVodProgress(state, movie, 4, 1200, 31)).toBe(state)
    expect(library.resumePoint(library.saveVodProgress(state, movie, 60, 1200, 40), 'm')?.position).toBe(60)
  })

  it('o registro sincronizado não leva URL nem cabeçalho e volta com a URL só deste aparelho', () => {
    const episode: Channel = {
      ...channel('addon:episode:tt1:1:2'), card_name: 'Série · T1E2', url: 'https://p.example.test/usuario/senha/1.mp4',
      headers: { Authorization: 'senha' }, catalog: { kind: 'episode' }, source_ids: ['vod_b'],
      title_ref: { series_id: 'tt1', season: 1, episode: 2, addon_type: 'series' },
    }
    const state = library.saveVodProgress(library.EMPTY_LIBRARY, episode, 600, 1200, 1)
    const entry = state.vodProgress[episode.id]
    const record = library.toRecord(entry)
    expect(JSON.stringify(record)).not.toContain('senha')
    expect(record).toEqual({
      updated_at: 1, position: 600, duration: 1200, finished: false, kind: 'episode', title: 'Série · T1E2', logo: '',
      ids: ['vod_b'], series_id: 'tt1', season: 1, episode: 2, addon_type: 'series',
    })
    const elsewhere = library.fromRecord(episode.id, record)
    expect(elsewhere.channel).toMatchObject({ id: episode.id, url: '', group: 'Addons', catalog: { kind: 'episode' }, title_ref: episode.title_ref })
    expect(library.fromRecord(episode.id, { ...record, updated_at: 2 }, entry).channel.url).toBe(episode.url)
    expect(library.toRecord({ ...entry, deleted: true })).toEqual({ updated_at: 1, deleted: true })
    expect(library.fromRecord('vod_x', { updated_at: 3, deleted: true })).toMatchObject({ deleted: true, position: 0, channel: { id: 'vod_x' } })
  })

  it('a resposta do servidor corrige a marca enviada e respeita o que mudou depois', () => {
    const movie = channel('m')
    const sent = library.saveVodProgress(library.EMPTY_LIBRARY, movie, 600, 1200, 9_000)
    const record = library.toRecord(sent.vodProgress.m)
    const corrected = library.settleProgress(sent, sent.vodProgress, { m: { ...record, updated_at: 50 } })
    expect(corrected.vodProgress.m.updatedAt).toBe(50)
    expect(library.settleProgress(sent, sent.vodProgress, { m: record })).toBe(sent)
    const moved = library.saveVodProgress(sent, movie, 700, 1200, 9_100)
    expect(library.settleProgress(moved, sent.vodProgress, { m: { ...record, updated_at: 50 } })).toBe(moved)
    // Outro aparelho viu depois: o registro dele vale.
    expect(library.settleProgress(moved, sent.vodProgress, { m: { ...record, position: 900, updated_at: 9_900 } }).vodProgress.m.position).toBe(900)
  })

  it('manda só o que o servidor não tem, do mais novo para o mais antigo', () => {
    let state = library.EMPTY_LIBRARY
    for (const [id, stamp] of [['a', 1], ['b', 2], ['c', 3]] as const) state = library.saveVodProgress(state, channel(id), 60, 100, stamp)
    const known = { records: new Map([['b', library.toRecord(state.vodProgress.b)]]), refused: new Map<string, number>() }
    expect(Object.keys(library.pendingProgress(state, known, 9))).toEqual(['c', 'a'])
    expect(Object.keys(library.pendingProgress(state, known, 1))).toEqual(['c'])
    known.refused.set('c', 3)
    expect(Object.keys(library.pendingProgress(state, known, 9))).toEqual(['a'])
    // Visto de novo, o título podado volta a valer.
    state = library.saveVodProgress(state, channel('c'), 70, 100, 9)
    expect(Object.keys(library.pendingProgress(state, known, 1))).toEqual(['c'])
  })

  it('empate de marca: servidor e Hub ficam com o mesmo registro', () => {
    const state = library.saveVodProgress(library.EMPTY_LIBRARY, channel('m'), 60, 100, 10)
    const record = library.toRecord(state.vodProgress.m)
    // Maior posição vence dos dois lados: aqui o servidor, ali este aparelho.
    expect(library.mergeProgress(state, { m: { ...record, position: 80 } }).vodProgress.m.position).toBe(80)
    const lower = { ...record, position: 40 }
    expect(library.mergeProgress(state, { m: lower })).toBe(state)
    const known = { records: new Map([['m', lower]]), refused: new Map<string, number>() }
    expect(Object.keys(library.pendingProgress(state, known, 9))).toEqual(['m'])
    // Mesmo ponto: vale a descrição do servidor, e nada é reenviado.
    const renamed = library.mergeProgress(state, { m: { ...record, title: 'Lua' } })
    expect(renamed.vodProgress.m.channel.title).toBe('Lua')
    expect(library.mergeProgress(renamed, { m: { ...record, title: 'Lua' } })).toBe(renamed)
    // O servidor tirou o nome por falta de espaço: o daqui continua.
    expect(library.mergeProgress(state, { m: { updated_at: 10, position: 60, duration: 100, finished: false } })).toBe(state)
  })

  it('servidor 1.28 recebe de volta tudo o que tinha, com o que mudou aqui', () => {
    const point = (id: string, updatedAt: number, extra: object = {}) => ({ channel: { ...channel(id), url: 'https://v.example.test/' + id }, position: 60, duration: 100, updatedAt, ...extra })
    const received = {
      igual: point('igual', 5), avanca: point('avanca', 5), visto: point('visto', 5), 'vod:vod_a': point('vod:vod_a', 5),
      'mais-novo': point('mais-novo', 50), estranho: { formato: 'que este Hub não entende' },
    }
    let state = library.EMPTY_LIBRARY
    state = library.saveVodProgress(state, { ...channel('avanca'), url: '' }, 80, 100, 10)
    state = library.saveVodProgress(state, channel('visto'), 99, 100, 11)
    state = library.saveVodProgress(state, channel('vod_a'), 70, 100, 12)
    state = library.saveVodProgress(state, channel('mais-novo'), 1 + 30, 100, 13)
    state = library.saveVodProgress(state, channel('novo'), 60, 100, 14)
    state = library.saveVodProgress(state, channel('so-visto-aqui'), 99, 100, 15)
    const sent = library.toDocument(state, received).vod_progress as Record<string, { position: number; channel: Channel }>
    expect(Object.keys(sent).sort()).toEqual(['avanca', 'estranho', 'igual', 'mais-novo', 'novo', 'vod:vod_a'])
    expect(sent.igual).toBe(received.igual)
    expect(sent.estranho).toBe(received.estranho)
    // A posição é a daqui; a URL, que só ele tinha, fica.
    expect(sent.avanca).toMatchObject({ position: 80, channel: { url: 'https://v.example.test/avanca' } })
    expect(sent['vod:vod_a'].position).toBe(70)
    expect(sent['mais-novo'].position).toBe(60)
    expect(library.legacyBehind(state, received)).toBe(true)
    expect(library.legacyBehind(state, sent)).toBe(false)
    // Sem ter lido um servidor antigo, o campo vai nulo, que ele recusa.
    expect(library.toDocument(state).vod_progress).toBeNull()
  })

  it('no limite do servidor 1.28 sai só o mais antigo, e o tamanho segue a conta dele', () => {
    const received = Object.fromEntries(Array.from({ length: 1000 }, (_, i) => [`t${i}`, { channel: channel(`t${i}`), position: 60, duration: 100, updatedAt: i + 1 }]))
    const state = library.saveVodProgress(library.EMPTY_LIBRARY, channel('novo'), 60, 100, 5000)
    const sent = library.legacyProgress(state, received)
    expect(Object.keys(sent)).toHaveLength(1000)
    expect(sent.novo).toBeDefined()
    expect(sent.t0).toBeUndefined()
    // `json.dumps({"a": {"b": [1, 2]}})` tem 20 bytes; o novo só entra se couber inteiro.
    const known = { a: { b: [1, 2] } }
    const cost = Object.keys(library.legacyProgress(state, known, 20)).length
    expect(cost).toBe(1)
    expect(library.legacyProgress(state, known, 5000)).toHaveProperty('novo')
    expect(library.legacyProgress(state, known, 5000)).toHaveProperty('a')
  })

  it('toda mudança do documento passa da última marca conhecida, com o relógio atrasado', () => {
    const ahead = 1_000_000
    const group = channelToGroup(channel('a'))
    const state = { ...library.toggleFavorite(library.EMPTY_LIBRARY, group, 1), history: [channel('h')], updatedAt: ahead }
    const changes = [
      library.toggleFavorite(state, group, 5),
      library.importFavorites(state, [channel('b')], 5).state,
      library.refreshFavorites(state, { a: { ...group, key: 'GRUPO' } }, 5),
      library.pushHistory(state, channel('x'), 5),
      library.removeHistory(state, 'h', 5),
      library.clearHistory(state, 5),
    ]
    expect(changes.map(item => item.updatedAt)).toEqual(changes.map(() => ahead + 1))
    expect(library.toggleFavorite(state, group, ahead + 9).updatedAt).toBe(ahead + 9)
  })

  it('junta os favoritos do servidor com o que mudou neste aparelho', () => {
    const entry = (key: string) => ({ key, channel: channel(key), addedAt: 1 })
    const keys = (state: library.LibraryState) => state.favorites.map(item => item.key)
    const base = { ...library.EMPTY_LIBRARY, updatedAt: 5, favorites: ['novo', 'fica'].map(entry), favoritesBase: { revision: 'r1', keys: ['fica', 'tirado'] } }
    const merged = library.rebaseFavorites(base, ['de-outro', 'fica', 'tirado'].map(entry), 'r2')
    expect(keys(merged)).toEqual(['novo', 'de-outro', 'fica'])
    expect(merged.updatedAt).toBeGreaterThan(5)
    expect(merged.favoritesBase).toEqual({ revision: 'r2', keys: ['de-outro', 'fica', 'tirado'] })
    expect(library.rebaseFavorites(merged, [], 'r2')).toBe(merged)
    // Sem saber o que ele já tinha lido, nada conta como exclusão.
    expect(keys(library.rebaseFavorites({ ...base, favoritesBase: undefined }, ['tirado'].map(entry), 'r2'))).toEqual(['novo', 'fica', 'tirado'])
    // Nada mudou aqui: adota sem publicar de volta.
    const quiet = library.rebaseFavorites({ ...base, favorites: ['fica', 'tirado'].map(entry) }, ['fica'].map(entry), 'r3')
    expect(quiet).toMatchObject({ updatedAt: 5, favorites: [entry('fica')] })
    // No limite, os do servidor ficam.
    const full = Array.from({ length: library.MAX_FAVORITES }, (_, index) => entry(`s${index}`))
    expect(keys(library.rebaseFavorites(base, full, 'r4'))).toEqual(full.map(item => item.key))
  })
})
