import type { Channel, ChannelGroup, ChannelVariant } from '@/types'

/** Envolve um Channel avulso (favorito/histórico) em um ChannelGroup de 1 variante,
 * para que linhas virtuais reusem o mesmo ChannelCard das categorias agrupadas. */
export function channelToGroup(channel: Channel): ChannelGroup {
  const variant: ChannelVariant = {
    ...channel,
    label: `${channel.quality} · ${channel.source || 'fonte'}`,
  }
  return {
    key: channel.id,
    display_name: channel.title,
    brand: channel.title,
    logo: channel.logo,
    logo_candidates: channel.logo_candidates,
    group: channel.group,
    quality: channel.quality,
    qualities: [channel.quality],
    variant_count: 1,
    categories: channel.categories,
    primary: variant,
    variants: [variant],
  }
}
