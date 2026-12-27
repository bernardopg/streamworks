import { beforeEach, describe, expect, it, vi } from 'vitest'
import { audioOptions, preferredAudio, rememberAudio, watchNativeAudio, type AudioMenu } from './audioTracks'

beforeEach(() => window.localStorage.clear())

const labels = (...tracks: Parameters<typeof audioOptions>[0]) => audioOptions(tracks).map(option => option.label)

describe('audioOptions', () => {
  it('diz a língua em português e só repete o nome da fonte quando ele acrescenta algo', () => {
    expect(labels(
      { lang: 'por', name: 'Dublado 5.1' },
      { lang: 'eng', name: 'English' },
      { lang: 'pt-BR', name: 'pt-BR' },
      { lang: 'es', name: null },
      { lang: 'por', name: 'Português com audiodescrição' },
    )).toEqual(['Português · Dublado 5.1', 'Inglês', 'Português (Brasil)', 'Espanhol', 'Português com audiodescrição'])
  })

  it('numera a faixa sem língua conhecida e não repete nomes', () => {
    expect(audioOptions([{ lang: 'und' }, { lang: 'x!', name: '  Som   original ' }, {}, { lang: 'por' }, { lang: 'pt' }])).toEqual([
      { label: 'Faixa 1', lang: '' },
      { label: 'Som original', lang: '' },
      { label: 'Faixa 3', lang: '' },
      { label: 'Português', lang: 'pt' },
      { label: 'Português (2)', lang: 'pt' },
    ])
  })
})

describe('preferredAudio', () => {
  const options = audioOptions([{ lang: 'en' }, { lang: 'por', name: 'Dublado' }, { lang: 'por', name: 'Audiodescrição' }])

  it('acha o mesmo nome, depois a mesma língua, e desiste sem nenhum dos dois', () => {
    expect(preferredAudio(options)).toBe(-1)
    rememberAudio(options[2])
    expect(preferredAudio(options)).toBe(2)
    rememberAudio({ label: 'Português · Estéreo', lang: 'pt' })
    expect(preferredAudio(options)).toBe(1)
    rememberAudio({ label: 'Faixa 7', lang: '' })
    expect(preferredAudio(options)).toBe(-1)
  })

  it('ignora armazenamento estragado ou bloqueado', () => {
    window.localStorage.setItem('iptv_audio_track', '{')
    expect(preferredAudio(options)).toBe(-1)
    const blocked = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw new Error('bloqueado') })
    expect(() => rememberAudio(options[0])).not.toThrow()
    blocked.mockRestore()
  })
})

describe('watchNativeAudio', () => {
  function video(...tracks: { label: string; language: string; enabled: boolean }[]) {
    const list = Object.assign(new EventTarget(), { length: tracks.length }, tracks)
    const element = document.createElement('video')
    Object.defineProperty(element, 'audioTracks', { value: list })
    return { element, list }
  }

  it('lista as faixas do Safari, troca e acompanha as que chegam depois', () => {
    const portuguese = { label: '', language: 'pt', enabled: true }
    const english = { label: '', language: 'en', enabled: false }
    const { element, list } = video(portuguese)
    const shown: AudioMenu[] = []
    const stop = watchNativeAudio(element, menu => shown.push(menu))
    expect(shown).toHaveLength(0)

    Object.assign(list, { 1: english, length: 2 })
    list.dispatchEvent(new Event('addtrack'))
    expect(shown[0]).toMatchObject({ current: 0, options: [{ label: 'Português' }, { label: 'Inglês' }] })
    shown[0].pick(1)
    expect([portuguese.enabled, english.enabled]).toEqual([false, true])
    expect(shown[1].current).toBe(1)

    stop()
    list.dispatchEvent(new Event('addtrack'))
    expect(shown).toHaveLength(2)
  })

  it('aplica a última escolha e não faz nada onde o navegador não expõe as faixas', () => {
    rememberAudio({ label: 'Inglês', lang: 'en' })
    const english = { label: '', language: 'en', enabled: false }
    const show = vi.fn()
    watchNativeAudio(video({ label: '', language: 'pt', enabled: true }, english).element, show)
    expect(english.enabled).toBe(true)
    expect(show).toHaveBeenLastCalledWith(expect.objectContaining({ current: 1 }))

    show.mockClear()
    watchNativeAudio(document.createElement('video'), show)()
    expect(show).not.toHaveBeenCalled()
  })
})
