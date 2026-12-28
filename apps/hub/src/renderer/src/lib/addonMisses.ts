import { fetchAddonCatalog, type AddonMiss, type AddonSearchRow } from '@/api/client'

// ADD-24: addon que passou do prazo ou falhou. O servidor diz qual foi e o que
// faltou; o Hub avisa e pede de novo só isso.

/** O servidor corta cada fileira da busca neste tamanho; a repetição segue igual. */
const SEARCH_ROW_ITEMS = 60

/** "Cinema Lento: demorou a responder · Outro: respondeu com erro". */
export function missText(misses: AddonMiss[]): string {
  return misses.map(miss => `${miss.addon_name}: ${miss.reason}`).join(' · ')
}

/** Refaz a busca `text` só nas fileiras que faltaram. */
export async function retrySearch(
  misses: AddonMiss[],
  text: string,
): Promise<{ rows: AddonSearchRow[]; misses: AddonMiss[] }> {
  const asks = misses.flatMap(miss => miss.catalogs.map(catalog => ({ miss, catalog })))
  const answers = await Promise.all(asks.map(async ({ miss, catalog }) => {
    const row = { addon: miss.addon, addon_name: miss.addon_name, ...catalog }
    const failed = { row, items: [] as AddonSearchRow['items'], miss: { ...miss, catalogs: [catalog] } as AddonMiss | undefined }
    try {
      const res = await fetchAddonCatalog(row, { search: text })
      if (res.ok) return { row, items: res.items.slice(0, SEARCH_ROW_ITEMS), miss: undefined }
      return { ...failed, miss: res.unanswered?.[0] ?? failed.miss }
    } catch {
      return failed
    }
  }))
  const left = new Map<string, AddonMiss>()
  for (const { miss } of answers) {
    if (!miss) continue
    const known = left.get(miss.addon)
    left.set(miss.addon, known ? { ...known, catalogs: [...known.catalogs, ...miss.catalogs] } : miss)
  }
  return {
    rows: answers.filter(answer => answer.items.length > 0).map(({ row, items }) => ({ ...row, items })),
    misses: [...left.values()],
  }
}
