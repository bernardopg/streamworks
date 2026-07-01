import { vi, describe, it, expect, beforeEach, afterEach } from 'vitest'
import { detectKind, detectKindFromContentType, probeFailureMessage } from '@/components/VideoPlayer'

// Mock do contexto do app
vi.mock('@/context/AppContext', () => ({
  useAppContext: () => ({
    favorites: [],
    isFavorite: vi.fn(() => false),
    toggleFavorite: vi.fn(),
    history: [],
    pushHistory: vi.fn(),
    removeHistory: vi.fn(),
    clearHistory: vi.fn(),
    nowPlaying: null,
    mpvAvailable: true,
  }),
}))

// Mock do cliente API
vi.mock('@/api/client', () => ({
  proxyUrl: (url: string) => `iptv://stream?url=${encodeURIComponent(url)}`,
  fetchChannels: vi.fn(),
}))

// Mock dos players (carregados via dynamic import)
vi.mock('hls.js', () => ({
  default: vi.fn().mockImplementation(() => ({
    isSupported: () => true,
    on: vi.fn(),
    loadSource: vi.fn(),
    attachMedia: vi.fn(),
    destroy: vi.fn(),
  })),
}))

vi.mock('mpegts.js', () => ({
  default: vi.fn().mockImplementation(() => ({
    isSupported: () => true,
    createPlayer: vi.fn().mockReturnValue({
      attachMediaElement: vi.fn(),
      on: vi.fn(),
      load: vi.fn(),
      destroy: vi.fn(),
    }),
    Events: { ERROR: 'error' },
  })),
}))

// Mock dashjs — espelha o shape realmente usado em VideoPlayer.tsx:
// dashjs.MediaPlayer().create() e dashjs.MediaPlayer.events.*
vi.mock('dashjs', () => {
  const dashEvents = {
    STREAM_INITIALIZED: 'streamInitialized',
    PLAYBACK_METADATA_LOADED: 'playbackMetadataLoaded',
    ERROR: 'error',
    PLAYBACK_ERROR: 'playbackError',
  }
  const MediaPlayer = Object.assign(
    vi.fn().mockReturnValue({
      create: vi.fn().mockReturnValue({
        initialize: vi.fn(),
        updateSettings: vi.fn(),
        on: vi.fn(),
        destroy: vi.fn(),
      }),
    }),
    { events: dashEvents },
  )
  return { MediaPlayer }
})

describe('VideoPlayer - detecção de kind e fallback', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  afterEach(() => {
    vi.resetModules()
  })

  describe('detectKind / detectKindFromContentType', () => {
    it('detecta HLS por extensão .m3u8', () => {
      expect(detectKind('http://ex.com/stream.m3u8')).toBe('hls')
    })

    it('detecta HLS por extensão .m3u', () => {
      expect(detectKind('http://ex.com/stream.m3u')).toBe('hls')
    })

    it('detecta MPEG-TS por extensão .ts', () => {
      expect(detectKind('http://ex.com/stream.ts')).toBe('mpegts')
    })

    it('detecta progressive por extensão .mp4', () => {
      expect(detectKind('http://ex.com/video.mp4')).toBe('progressive')
    })

    it('detecta DASH por extensão .mpd', () => {
      expect(detectKind('http://ex.com/stream.mpd')).toBe('dash')
    })

    it('detecta external para rtmp://', () => {
      expect(detectKind('rtmp://server/app/stream')).toBe('external')
    })

    it('detecta external para rtsp://', () => {
      expect(detectKind('rtsp://server/stream')).toBe('external')
    })

    it('Content-Type application/vnd.apple.mpegurl sobrepõe extensão → HLS', () => {
      expect(detectKindFromContentType('application/vnd.apple.mpegurl')).toBe('hls')
    })

    it('Content-Type video/mp2t sobrepõe extensão → MPEG-TS', () => {
      expect(detectKindFromContentType('video/mp2t')).toBe('mpegts')
    })

    it('Content-Type video/mp4 sobrepõe extensão → progressive', () => {
      expect(detectKindFromContentType('video/mp4')).toBe('progressive')
    })

    it('Content-Type application/dash+xml sobrepõe extensão → DASH', () => {
      expect(detectKindFromContentType('application/dash+xml')).toBe('dash')
    })

    it('Content-Type desconhecido retorna null (usa extensão como fallback)', () => {
      expect(detectKindFromContentType('application/octet-stream')).toBeNull()
    })
  })

  describe('probeFailureMessage - mensagens por status HTTP', () => {
    it('401 → autenticação necessária', () => {
      const msg = probeFailureMessage({ status: 401, ok: false }, 'hls')
      expect(msg).toContain('401')
      expect(msg).toContain('autenticação')
    })

    it('403 → acesso negado / IP bloqueado', () => {
      const msg = probeFailureMessage({ status: 403, ok: false }, 'hls')
      expect(msg).toContain('403')
      expect(msg).toContain('bloque')
    })

    it('404 → link não encontrado', () => {
      const msg = probeFailureMessage({ status: 404, ok: false }, 'hls')
      expect(msg).toContain('404')
      expect(msg).toContain('não encontrado')
    })

    it('406 → token de sessão expirado', () => {
      const msg = probeFailureMessage({ status: 406, ok: false }, 'hls')
      expect(msg).toContain('406')
      expect(msg).toContain('sessão')
    })

    it('410 → link permanentemente removido', () => {
      const msg = probeFailureMessage({ status: 410, ok: false }, 'hls')
      expect(msg).toContain('410')
      expect(msg).toContain('removido')
    })

    it('500+ → erro de servidor', () => {
      const msg = probeFailureMessage({ status: 500, ok: false }, 'hls')
      expect(msg).toContain('500')
      expect(msg).toContain('servidor')
    })

    it('503 → servidor indisponível', () => {
      const msg = probeFailureMessage({ status: 503, ok: false }, 'hls')
      expect(msg).toContain('503')
      expect(msg).toMatch(/servidor/i)
    })

    it('erro de timeout → mensagem específica', () => {
      const msg = probeFailureMessage({ ok: false, error: 'Timeout', errorCode: 'timeout' }, 'hls')
      expect(msg).toContain('Timeout')
      expect(msg).toContain('não respondeu')
    })

    it('erro de conexão recusada → mensagem específica', () => {
      const msg = probeFailureMessage({ ok: false, error: 'Connection refused', errorCode: 'refused' }, 'mpegts')
      expect(msg).toContain('recusada')
    })

    it('erro de DNS → mensagem específica', () => {
      const msg = probeFailureMessage({ ok: false, error: 'ENOTFOUND', errorCode: 'dns' }, 'hls')
      expect(msg).toContain('DNS')
      expect(msg).toContain('não encontrado')
    })

    it('erro de TLS → mensagem específica', () => {
      const msg = probeFailureMessage({ ok: false, error: 'certificate', errorCode: 'tls' }, 'hls')
      expect(msg).toContain('TLS')
    })
  })
})