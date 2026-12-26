import { afterEach, expect, it, vi } from 'vitest'
import { canOpenDirect, rememberBlock } from './directMedia'

afterEach(() => vi.restoreAllMocks())

it('reusa a falha só na mesma origem e transporte por cinco minutos', () => {
  const now = vi.spyOn(Date, 'now').mockReturnValue(1000)
  rememberBlock('https://a.test/a?token=1', 'mse')
  expect(canOpenDirect('https://a.test/b', 'mse')).toBe(false)
  expect(canOpenDirect('https://a.test/b', 'native')).toBe(true)
  expect(canOpenDirect('https://a.test:444/b', 'mse')).toBe(true)
  now.mockReturnValue(301000)
  expect(canOpenDirect('https://a.test/b', 'mse')).toBe(true)
})

it('descarta a origem mais antiga ao ultrapassar 128 entradas', () => {
  for (let i = 0; i <= 128; i++) rememberBlock(`https://${i}.test/logo`, 'logo')
  expect(canOpenDirect('https://0.test/logo', 'logo')).toBe(true)
  expect(canOpenDirect('https://1.test/logo', 'logo')).toBe(false)
})

it.each(['http://a.test', 'https://[', 'https://u:p@a.test', 'blob:test'])('não abre %s diretamente', url => {
  expect(canOpenDirect(url, 'mse')).toBe(false)
})
