import type { ProgressRecord } from '@/api/client'

// ADD-11: a ordem que decide o conflito, a mesma de `_order` em
// `src/watch_progress.py`. Os casos dos dois lados estão em
// `tests/fixtures/progress-order.json`. O JavaScript compara texto em UTF-16;
// o servidor faz igual.

type Value = number | string

/** O que muda o que a pessoa vê ao retomar; o resto só descreve o título. */
function essential(record: ProgressRecord): Value[] {
  return [
    record.updated_at,
    Number(record.deleted === true),
    Number(record.finished === true),
    record.position ?? 0,
    record.duration ?? 0,
  ]
}

function descriptive(record: ProgressRecord): Value[] {
  return [
    record.season ?? -1, record.episode ?? -1, record.tmdb ?? -1,
    record.kind ?? '', record.series_id ?? '', record.addon_type ?? '', record.imdb ?? '',
    (record.ids ?? []).join('\n'), record.title ?? '', record.series_title ?? '', record.logo ?? '',
  ]
}

function compare(a: Value[], b: Value[]): number {
  for (const [index, left] of a.entries()) {
    if (left < b[index]) return -1
    if (left > b[index]) return 1
  }
  return 0
}

/** Negativo se `b` vence, positivo se `a` vence, 0 se são o mesmo registro. */
export function compareProgress(a: ProgressRecord, b: ProgressRecord): number {
  return compareProgressPoint(a, b) || compare(descriptive(a), descriptive(b))
}

/** Só marca, exclusão, conclusão e posição. */
export function compareProgressPoint(a: ProgressRecord, b: ProgressRecord): number {
  return compare(essential(a), essential(b))
}
