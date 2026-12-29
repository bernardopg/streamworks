import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { expect, it } from 'vitest'
import type { ProgressRecord } from '@/api/client'
import { compareProgress } from './progressOrder'

// Os mesmos casos de `test_tie_break_is_the_one_the_hub_uses`, no servidor.
const cases = JSON.parse(readFileSync(resolve(__dirname, '../../../../../../tests/fixtures/progress-order.json'), 'utf8')) as
  { case: string; winner: ProgressRecord; loser: ProgressRecord }[]

it.each(cases)('$case', ({ winner, loser }) => {
  expect(compareProgress(winner, loser)).toBeGreaterThan(0)
  expect(compareProgress(loser, winner)).toBeLessThan(0)
  expect(compareProgress(winner, { ...winner })).toBe(0)
})
