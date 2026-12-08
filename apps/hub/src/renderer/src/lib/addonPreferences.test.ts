import { afterEach, describe, expect, it, vi } from 'vitest'
import { AUDIO_KEY, addonProgressKey, audioPreference, bingeGroupFor, rememberBingeGroup, setAudioPreference } from './addonPreferences'

describe('addonPreferences', () => {
  afterEach(() => localStorage.clear())

  it('guarda a preferência de áudio e ignora valor estranho', () => {
    expect(audioPreference()).toBe('')
    setAudioPreference('dub')
    expect(audioPreference()).toBe('dub')
    localStorage.setItem(AUDIO_KEY, 'xx')
    expect(audioPreference()).toBe('')
  })

  it('lembra o bingeGroup por série, com limite', () => {
    expect(bingeGroupFor('tt1')).toBe('')
    rememberBingeGroup('tt1', 'rel-a', 1)
    rememberBingeGroup('tt1', 'rel-b', 2)
    rememberBingeGroup('', 'x', 3)
    rememberBingeGroup('tt2', '', 3)
    expect(bingeGroupFor('tt1')).toBe('rel-b')
    expect(bingeGroupFor('tt2')).toBe('')
    for (let index = 0; index < 120; index += 1) rememberBingeGroup(`s${index}`, 'g', 10 + index)
    expect(bingeGroupFor('tt1')).toBe('')
    expect(bingeGroupFor('s119')).toBe('g')
    expect(Object.keys(JSON.parse(localStorage.getItem('iptv_addon_binge_v1') ?? '{}'))).toHaveLength(100)
  })

  it('sobrevive a armazenamento corrompido ou bloqueado', () => {
    localStorage.setItem('iptv_addon_binge_v1', '[1,2]')
    expect(bingeGroupFor('tt1')).toBe('')
    localStorage.setItem('iptv_addon_binge_v1', '{quebrado')
    expect(bingeGroupFor('tt1')).toBe('')
    const get = vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => { throw new Error('bloqueado') })
    const set = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw new Error('bloqueado') })
    expect(audioPreference()).toBe('')
    setAudioPreference('leg')
    rememberBingeGroup('tt1', 'g')
    get.mockRestore()
    set.mockRestore()
  })

  it('monta a chave de progresso estável', () => {
    expect(addonProgressKey('movie', 'tt1')).toBe('addon:movie:tt1')
  })
})
