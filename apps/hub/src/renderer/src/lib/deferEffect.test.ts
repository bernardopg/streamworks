import { describe, expect, it, vi } from 'vitest'
import { deferEffect } from './deferEffect'

describe('deferEffect', () => {
  it('executa a tarefa numa microtarefa, fora do corpo do efeito', async () => {
    const task = vi.fn()
    deferEffect(task)
    expect(task).not.toHaveBeenCalled()
    await Promise.resolve()
    expect(task).toHaveBeenCalledTimes(1)
  })

  it('não executa se o efeito for desfeito antes', async () => {
    const task = vi.fn()
    const cancel = deferEffect(task)
    cancel()
    await Promise.resolve()
    await Promise.resolve()
    expect(task).not.toHaveBeenCalled()
  })
})
