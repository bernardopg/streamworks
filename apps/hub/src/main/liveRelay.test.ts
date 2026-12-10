import { describe, expect, it, vi } from 'vitest'
import { createOriginHlsNegotiator, findTsSync, isHlsManifest, isReconnectableLive, reconnectingLiveBody, tsAligner, xtreamHlsCandidate } from './liveRelay'

function streamOf(...chunks: number[][]): ReadableStream<Uint8Array> {
  return new ReadableStream({
    start(controller) {
      for (const chunk of chunks) controller.enqueue(new Uint8Array(chunk))
      controller.close()
    },
  })
}

async function drain(stream: ReadableStream<Uint8Array>): Promise<number[]> {
  const out: number[] = []
  const reader = stream.getReader()
  for (;;) {
    const next = await reader.read()
    if (next.done) return out
    out.push(...next.value)
  }
}

const fast = { delayMs: () => 0 }

describe('isReconnectableLive', () => {
  it('aceita TS sem tamanho e recusa VOD, Range e texto', () => {
    expect(isReconnectableLive('video/mp2t', null, false)).toBe(true)
    expect(isReconnectableLive('application/octet-stream; charset=x', null, false)).toBe(true)
    expect(isReconnectableLive('video/mp2t', '1024', false)).toBe(false)
    expect(isReconnectableLive('video/mp2t', null, true)).toBe(false)
    expect(isReconnectableLive('video/mp4', null, false)).toBe(false)
    expect(isReconnectableLive('text/html', null, false)).toBe(false)
  })
})

describe('reconnectingLiveBody', () => {
  it('reabre a origem após EOF sem fechar a resposta do player', async () => {
    const ts = (id: number) => { const p = new Array(188).fill(id); p[0] = 0x47; return p }
    const reopen = vi.fn()
      .mockResolvedValueOnce(null) // 502 de limite de conexões
      .mockRejectedValueOnce(new Error('ECONNRESET'))
      .mockResolvedValueOnce(streamOf([...ts(3), ...ts(3), ...ts(3)], ts(4)))
      .mockResolvedValue(null)
    const body = reconnectingLiveBody(streamOf(ts(1), ts(2)).getReader(), reopen, new AbortController(), new Uint8Array(ts(0)), { maxFailures: 3, ...fast })
    expect(await drain(body)).toEqual([...ts(0), ...ts(1), ...ts(2), ...ts(3), ...ts(3), ...ts(3), ...ts(4)])
    // bytes recebidos zeram o contador: 3 falhas depois do segundo EOF
    expect(reopen).toHaveBeenCalledTimes(6)
  })

  it('trata erro de leitura como queda e encerra após falhas seguidas', async () => {
    const broken = new ReadableStream<Uint8Array>({ pull(c) { c.error(new Error('reset')) } })
    const reopen = vi.fn().mockResolvedValue(null)
    const body = reconnectingLiveBody(broken.getReader(), reopen, new AbortController(), null, { maxFailures: 2, ...fast })
    expect(await drain(body)).toEqual([])
    expect(reopen).toHaveBeenCalledTimes(2)
  })

  it('cancelar aborta o upstream e não reabre', async () => {
    const upstream = new AbortController()
    const reopen = vi.fn().mockResolvedValue(null)
    const pending = new ReadableStream<Uint8Array>({ pull: () => new Promise(() => {}) })
    const body = reconnectingLiveBody(pending.getReader(), reopen, upstream, null, fast)
    await body.cancel('troca de canal')
    expect(upstream.signal.aborted).toBe(true)
    expect(reopen).not.toHaveBeenCalled()
  })
})

const packet = (size = 188, offset = 0) => {
  const out = new Array(size).fill(0xff)
  for (let i = 0; i < offset; i++) out[i] = 0
  out[offset] = 0x47
  return out
}
const repeat = (bytes: number[], n: number) => Array.from({ length: n }, () => bytes).flat()

describe('findTsSync', () => {
  it('acha o sync em qualquer deslocamento e nos três tamanhos', () => {
    expect(findTsSync(new Uint8Array(repeat(packet(), 3)))).toEqual({ size: 188, start: 0 })
    expect(findTsSync(new Uint8Array([1, 2, ...repeat(packet(), 3)]))).toEqual({ size: 188, start: 2 })
    expect(findTsSync(new Uint8Array(repeat(packet(192, 4), 3)))).toEqual({ size: 192, start: 0 })
    expect(findTsSync(new Uint8Array(repeat(packet(204), 3)))).toEqual({ size: 204, start: 0 })
    expect(findTsSync(new Uint8Array(repeat(packet(), 2)))).toBeNull()
  })
})

describe('tsAligner', () => {
  it('repassa como veio quando não há sync em 64 KiB', () => {
    const aligner = tsAligner()
    const raw = new Uint8Array(70 * 1024).fill(1)
    expect(aligner.push(raw.subarray(0, 1000)).length).toBe(0)
    expect(aligner.push(raw.subarray(1000)).length).toBe(raw.length)
    expect(aligner.push(new Uint8Array([9])).length).toBe(1)
  })
})

describe('reconnectingLiveBody com TS', () => {
  it('descarta a cauda cortada e o lixo antes do sync da nova conexão', async () => {
    const p = packet()
    const reopen = vi.fn()
      .mockResolvedValueOnce(streamOf([7, 7, ...p.slice(0, 50)], [...p.slice(50), ...repeat(p, 3)]))
      .mockResolvedValue(null)
    const first = streamOf(repeat(p, 3), [...p, ...p.slice(0, 91)])
    const body = reconnectingLiveBody(first.getReader(), reopen, new AbortController(), null, { maxFailures: 1, ...fast })
    expect(await drain(body)).toEqual(repeat(p, 8))
  })
})

describe('createOriginHlsNegotiator', () => {
  const manifest = '#EXTM3U\n#EXT-X-TARGETDURATION:5\n#EXTINF:5,\nseg.ts\n'

  it('troca live Xtream por HLS verificado e lembra hosts sem HLS', async () => {
    let clock = 0
    const fetchHead = vi.fn()
      .mockResolvedValueOnce(manifest)
      .mockResolvedValueOnce('<html>erro</html>')
    const negotiate = createOriginHlsNegotiator(fetchHead, () => clock)
    expect(await negotiate('http://a.test/u/p/1.ts')).toBe('http://a.test/u/p/1.m3u8')
    expect(await negotiate('http://b.test/live/u/p/2.ts?x=1')).toBeNull()
    expect(await negotiate('http://b.test/live/u/p/3.ts')).toBeNull()
    expect(fetchHead).toHaveBeenCalledTimes(2)
    clock += 31 * 60 * 1000
    fetchHead.mockRejectedValueOnce(new Error('timeout'))
    expect(await negotiate('http://b.test/live/u/p/3.ts')).toBeNull()
    expect(fetchHead).toHaveBeenCalledTimes(3)
  })

  it('desiste da origem que para depois dos headers (HUB-03)', async () => {
    vi.useFakeTimers()
    try {
      // fetchHead pendurado (corpo que nunca chega) prendia a IPC stream:probe.
      const fetchHead = vi.fn().mockReturnValue(new Promise(() => {}))
      const negotiate = createOriginHlsNegotiator(fetchHead, Date.now, 3000)
      const pending = negotiate('http://c.test/u/p/9.ts')
      await vi.advanceTimersByTimeAsync(3000)
      expect(await pending).toBeNull()
      // O host fica marcado sem HLS: a próxima abertura não espera de novo.
      expect(await negotiate('http://c.test/u/p/10.ts')).toBeNull()
      expect(fetchHead).toHaveBeenCalledTimes(1)
    } finally {
      vi.useRealTimers()
    }
  })

  it('ignora o que não é live Xtream', async () => {
    const fetchHead = vi.fn()
    const negotiate = createOriginHlsNegotiator(fetchHead)
    expect(await negotiate('http://a.test/movie/u/p/1.mp4')).toBeNull()
    expect(await negotiate('http://a.test/canal.ts')).toBeNull()
    expect(await negotiate('nada')).toBeNull()
    expect(fetchHead).not.toHaveBeenCalled()
  })

  it('valida o manifesto', () => {
    expect(isHlsManifest('\uFEFF  #EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=1\nv.m3u8')).toBe(true)
    expect(isHlsManifest('#EXTM3U\n#EXTINF:-1,Canal\nhttp://x')).toBe(false)
    expect(xtreamHlsCandidate('rtmp://a/u/p/1.ts')).toBeNull()
  })
})

describe('reconnectingLiveBody sem live=1', () => {
  it('repassa segmento, chave ou init intactos e não reabre a origem', async () => {
    const body = reconnectingLiveBody(streamOf([1, 2], [3, 4]).getReader(), null, new AbortController(), new Uint8Array([0]), fast)
    expect(await drain(body)).toEqual([0, 1, 2, 3, 4])
  })

  it('live que termina sem sync TS devolve os bytes retidos', async () => {
    const reopen = vi.fn().mockResolvedValue(null)
    const body = reconnectingLiveBody(streamOf([9, 9, 9]).getReader(), reopen, new AbortController(), null, { maxFailures: 1, ...fast })
    expect(await drain(body)).toEqual([9, 9, 9])
  })
})
