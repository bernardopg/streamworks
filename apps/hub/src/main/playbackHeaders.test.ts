import { describe, expect, it } from 'vitest'
import {
  PlaybackContexts, sanitizePlaybackHeaders, upstreamHeaders, rewriteHlsManifest,
  ffmpegHeaderLines, mpvHeaderArgs, mpvLiveArgs,
} from './playbackHeaders'

describe('contexto HTTP por fonte', () => {
  it('aplica somente headers permitidos e mantém defaults sem contexto', () => {
    const headers = upstreamHeaders({ 'http-user-agent': 'Source UA', referrer: 'https://site.test', Cookie: 'sid=one', Origin: 'https://site.test', Host: 'evil', Connection: 'close', Range: 'bytes=9-' })
    expect(headers).toMatchObject({ 'User-Agent': 'Source UA', Referer: 'https://site.test', Cookie: 'sid=one', Origin: 'https://site.test', Connection: 'keep-alive' })
    expect(headers).not.toHaveProperty('Host')
    expect(headers).not.toHaveProperty('Range')
    expect(upstreamHeaders(null)).not.toHaveProperty('Cookie')
    for (const input of [null, [], 'Cookie=x', { Cookie: 1 }, { Cookie: '\r\nInjected: yes' }, { Cookie: 'x\x00' }, { Cookie: 'x'.repeat(2049) }, { Cookie: '' }, { constructor: 'injected' }, JSON.parse('{"__proto__":"injected"}')]) {
      expect(sanitizePlaybackHeaders(input)).toEqual({})
    }
  })

  it('isola fontes na mesma URL e limita memória sem expor os cookies no token', () => {
    const contexts = new PlaybackContexts(2)
    expect(contexts.create({ Host: 'ignored' })).toBeUndefined()
    const a = contexts.create({ Cookie: 'sid=one' })!
    const b = contexts.create({ Cookie: 'sid=two' })!
    expect(a).not.toContain('sid')
    expect(a).not.toBe(b)
    expect(contexts.get(a)).toEqual({ Cookie: 'sid=one' })
    const copy = contexts.get(a)!
    copy.Cookie = 'mutated'
    const c = contexts.create({ Referer: 'https://third.test' })!
    expect(contexts.get(b)).toBeUndefined()
    expect(contexts.get(a)).toEqual({ Cookie: 'sid=one' })
    expect(contexts.get(c)).toEqual({ Referer: 'https://third.test' })
    expect(contexts.get('unknown')).toBeUndefined()
  })

  it('propaga o mesmo contexto a variantes, segmentos, chaves e init maps HLS', () => {
    const manifest = '#EXTM3U\n#EXT-X-KEY:METHOD=AES-128,URI="key.bin"\n#EXT-X-MAP:URI="init.mp4"\n#EXT-X-MEDIA:TYPE=AUDIO,URI="audio.m3u8"\n#EXT-X-STREAM-INF:BANDWIDTH=1000\nlow/index.m3u8\n/seg.ts\nhttps://other.test/seg.ts\n'
    const rewritten = rewriteHlsManifest(manifest, 'https://cdn.test/master.m3u8', 'opaque')
    const urls = [...rewritten.matchAll(/iptv:\/\/stream[^"\n]+/g)].map(match => new URL(match[0]))
    expect(urls).toHaveLength(6)
    expect(urls.every(url => url.searchParams.get('context') === 'opaque')).toBe(true)
    expect(urls[0].searchParams.get('url')).toBe('https://cdn.test/key.bin')
    expect(urls[3].searchParams.get('url')).toBe('https://cdn.test/low/index.m3u8')
    expect(urls[5].searchParams.get('url')).toBe('https://other.test/seg.ts')
    expect(rewriteHlsManifest('segment.ts', 'https://cdn.test/a.m3u8')).not.toContain('context=')
    expect(rewriteHlsManifest('unchanged', 'bad url')).toBe('unchanged')
  })

  it('leva o contexto aos fallbacks ffmpeg e mpv sem injeção de opções', () => {
    const headers = upstreamHeaders({ 'User-Agent': 'Source UA', Cookie: 'sid=a,b', Referer: 'https://site.test' })
    const lines = ffmpegHeaderLines(headers)
    expect(lines).toContain('User-Agent: Source UA\r\n')
    expect(lines).toContain('Cookie: sid=a,b')
    expect(lines).not.toContain('Connection:')
    expect(mpvHeaderArgs(headers)).toContain('--user-agent=Source UA')
    expect(mpvHeaderArgs(headers)).toContain('--http-header-fields-append=Cookie: sid=a,b')
  })
})

describe('mpvLiveArgs', () => {
  it('reabre só o canal ao vivo e nunca repete sem pausa', () => {
    const ts = 'http://example.test/canal.ts?token=1'
    expect(mpvLiveArgs(true, ts)).toEqual(['--loop-playlist=inf', '--stream-lavf-o-append=reconnect_streamed=1'])
    // HLS com reconnect_streamed pediria a lista sem pausa.
    expect(mpvLiveArgs(true, 'http://example.test/canal.m3u8')).toEqual(['--loop-playlist=inf'])
    expect(mpvLiveArgs(false, ts)).toEqual([])
    expect(mpvLiveArgs('true', ts)).toEqual([])
  })
})
