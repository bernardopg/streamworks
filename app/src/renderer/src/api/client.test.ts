import { beforeEach, describe, expect, it, vi } from 'vitest'
import {
  apiPlay,
  fetchChannels,
  fetchKodiStatus,
  getConfig,
  proxyUrl,
  saveConfig,
} from './client'

function okJson(payload: unknown) {
  return {
    ok: true,
    json: vi.fn().mockResolvedValue(payload),
  }
}

describe('api client', () => {
  const fetchMock = vi.fn()

  beforeEach(() => {
    fetchMock.mockReset()
    vi.stubGlobal('fetch', fetchMock)
    window.electron = undefined
  })

  it('monta querystring e envia token de controle quando disponível', async () => {
    window.electron = { controlToken: 'secret-token' } as Window['electron']
    fetchMock.mockResolvedValue(okJson({ ok: true, total: 0, offset: 20, limit: 40, channels: [] }))

    await fetchChannels({ category: 'esportes', q: 'ESPN Brasil', limit: 40, offset: 20 })

    expect(fetchMock).toHaveBeenCalledWith(
      'http://127.0.0.1:8472/api/channels?category=esportes&q=ESPN+Brasil&limit=40&offset=20',
      { headers: { 'X-IPTV-Control-Token': 'secret-token' } },
    )
  })

  it('posta payloads JSON nos endpoints de ação e config', async () => {
    fetchMock.mockResolvedValue(okJson({ ok: true, bytes: 12 }))

    await apiPlay('http://stream.test/live.m3u8', 'Canal Teste')
    await saveConfig('filters', 'linha1\n')

    expect(fetchMock).toHaveBeenNthCalledWith(
      1,
      'http://127.0.0.1:8472/api/play',
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ url: 'http://stream.test/live.m3u8', title: 'Canal Teste' }),
      },
    )
    expect(fetchMock).toHaveBeenNthCalledWith(
      2,
      'http://127.0.0.1:8472/api/config/save',
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name: 'filters', content: 'linha1\n' }),
      },
    )
  })

  it('propaga erro HTTP de chamadas GET', async () => {
    fetchMock.mockResolvedValue({ ok: false, status: 503, json: vi.fn() })

    await expect(fetchKodiStatus()).rejects.toThrow('HTTP 503')
  })

  it('lê configs whitelisted pelo nome e monta URL iptv:// escapada', async () => {
    fetchMock.mockResolvedValue(okJson({ ok: true, name: 'sources', format: 'text', content: 'a|b' }))

    await expect(getConfig('sources')).resolves.toMatchObject({ ok: true, name: 'sources' })
    expect(fetchMock).toHaveBeenCalledWith('http://127.0.0.1:8472/api/config/sources', { headers: {} })
    expect(proxyUrl('http://x.test/a b.m3u8?token=1&v=2')).toBe(
      'iptv://stream?url=http%3A%2F%2Fx.test%2Fa%20b.m3u8%3Ftoken%3D1%26v%3D2',
    )
  })
})
