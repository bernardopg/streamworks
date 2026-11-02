import { act, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { fetchGuide } from '@/api/client'
import { formatClock, guideFor, requestGuide, resetGuideCache, useGuide, GUIDE_RETRY_MS, GUIDE_TTL_MS } from './guide'

vi.mock('@/api/client', () => ({ fetchGuide: vi.fn() }))

const now = () => Date.now() / 1000

function Probe({ id }: { id?: string }) {
  const entry = useGuide(id)
  return <div>{entry?.now?.title ?? entry?.next?.title ?? 'sem guia'}</div>
}

beforeEach(() => {
  resetGuideCache()
  vi.mocked(fetchGuide).mockReset()
})

afterEach(() => vi.useRealTimers())

describe('guide', () => {
  it('agrupa pedidos do mesmo frame em uma chamada e reaproveita o cache', async () => {
    vi.mocked(fetchGuide).mockResolvedValue({
      ok: true,
      ready: true,
      guide: { a: { now: { title: 'Jornal', start: now() - 60, stop: now() + 600 } } },
    })
    render(<><Probe id="a" /><Probe id="b" /><Probe /></>)
    expect(await screen.findByText('Jornal')).toBeInTheDocument()
    expect(fetchGuide).toHaveBeenCalledTimes(1)
    expect(vi.mocked(fetchGuide).mock.calls[0][0].sort()).toEqual(['a', 'b'])
    requestGuide(['a', 'b', ''])
    await new Promise(resolve => setTimeout(resolve, 50))
    expect(fetchGuide).toHaveBeenCalledTimes(1)
    expect(guideFor('b')).toBeNull()
    expect(guideFor(undefined)).toBeNull()
  })

  it('promove o próximo programa quando o atual termina', async () => {
    vi.mocked(fetchGuide).mockResolvedValue({
      ok: true,
      ready: true,
      guide: {
        acabou: { now: { title: 'Antes', start: now() - 600, stop: now() - 1 }, next: { title: 'Agora', start: now() - 1, stop: now() + 60 } },
        depois: { now: { title: 'Antes', start: now() - 600, stop: now() - 1 }, next: { title: 'Depois', start: now() + 60, stop: now() + 600 } },
      },
    })
    requestGuide(['acabou', 'depois'])
    await waitFor(() => expect(guideFor('acabou')).not.toBeNull())
    expect(guideFor('acabou')).toEqual({ now: expect.objectContaining({ title: 'Agora' }) })
    expect(guideFor('depois')).toEqual({ next: expect.objectContaining({ title: 'Depois' }) })
  })

  it('repete mais cedo enquanto o guia indexa ou falha, e divide lotes grandes', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    vi.mocked(fetchGuide)
      .mockResolvedValueOnce({ ok: true, ready: false, guide: {} })
      .mockRejectedValueOnce(new Error('offline'))
      .mockResolvedValue({ ok: true, ready: true, guide: {} })
    requestGuide(['x'])
    await act(async () => { await vi.advanceTimersByTimeAsync(40) })
    expect(fetchGuide).toHaveBeenCalledTimes(1)
    await act(async () => { await vi.advanceTimersByTimeAsync(GUIDE_RETRY_MS + 10) })
    requestGuide(['x'])
    await act(async () => { await vi.advanceTimersByTimeAsync(40) })
    expect(fetchGuide).toHaveBeenCalledTimes(2)
    await act(async () => { await vi.advanceTimersByTimeAsync(GUIDE_RETRY_MS + 10) })
    requestGuide(Array.from({ length: 250 }, (_, index) => `id${index}`).concat('x'))
    await act(async () => { await vi.advanceTimersByTimeAsync(100) })
    expect(fetchGuide).toHaveBeenCalledTimes(4)
    expect(vi.mocked(fetchGuide).mock.calls[2][0]).toHaveLength(200)
    expect(GUIDE_TTL_MS).toBeGreaterThan(GUIDE_RETRY_MS)
  })

  it('formata horário em pt-BR', () => {
    expect(formatClock(0)).toMatch(/^\d{2}:\d{2}$/)
  })
})
