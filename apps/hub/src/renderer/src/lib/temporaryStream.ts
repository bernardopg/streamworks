import { fetchAddonStreams } from '@/api/client'
import type { TemporaryStream } from '@/types'

// ADD-09: o link de um portal Stalker vence. O que identifica o stream é de
// quem ele é e qual da lista; a URL é só a da vez.

/** Pede ao servidor o link de agora do mesmo stream. Falha se ele não vier. */
export async function renewTemporaryUrl(stream: TemporaryStream, signal: AbortSignal): Promise<string> {
  const { streams } = await fetchAddonStreams(stream.type, stream.id, signal, stream.alt)
  // A ordem entre addons muda com a preferência de áudio; dentro dos iguais, não.
  const same = streams.filter(item => item.addon === stream.addon && item.name === stream.name && item.title === stream.title)
  const found = same[stream.position]
  if (!found?.playable || !found.url) throw new Error('o addon não entregou um link novo')
  return found.url
}
