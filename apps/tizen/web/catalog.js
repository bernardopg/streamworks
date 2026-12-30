// Motor M76 da Q80AA. A única credencial fica em memória e só vai para a API.
window.Catalog = (() => {
  function server(address, token) {
    const url = new URL(address.trim())
    if (!/^https?:$/.test(url.protocol) || url.username || url.password ||
        url.search || url.hash || !/^\/(catalog\/?)?$/.test(url.pathname)) {
      throw Error('address')
    }
    const gateway = url.pathname.startsWith('/catalog')
    const base = url.origin + (gateway ? '/catalog' : '')
    async function get(path) {
      const controller = new AbortController()
      const timeout = setTimeout(() => controller.abort(), 15000)
      try {
        const response = await fetch(base + '/api/' + path, {
          signal: controller.signal, credentials: 'omit', redirect: 'error', cache: 'no-store',
          headers: token ? { Authorization: 'Bearer ' + token } : {}
        })
        if (!response.ok) throw Error(String(response.status))
        return await response.json()
      } finally { clearTimeout(timeout) }
    }

    async function channels() {
      const manifest = await get('catalog-v3/manifest')
      if (manifest.contract !== 'streamworks_catalog_v3' || !Array.isArray(manifest.parts) ||
          manifest.parts.length > 16) throw Error('contract')
      const names = new Map(manifest.tabs.map(tab => [tab.slug, tab.title]))
      const list = []
      // Duas partes em voo. O manifesto só substitui a lista após a última parte.
      const pending = manifest.parts.slice()
      async function worker() {
        while (pending.length) {
          const part = pending.shift()
          if (!/^[a-f0-9]{64}$/.test(part.sha256)) throw Error('contract')
          const bucket = await get('catalog-v3/parts/' + part.sha256)
          if (bucket.bucket !== part.bucket || bucket.cards.length !== part.cards) throw Error('contract')
          for (const card of bucket.cards) {
            if (card.adult) continue
            const groups = new Map()
            for (const v of card.variants) {
              if (!manifest.working.includes(v.health) || !media(v.url)) continue
              const country = v.country || ''
              if (!groups.has(country)) groups.set(country, [])
              groups.get(country).push(v)
            }
            for (const [country, sources] of groups) {
              sources.sort((a, b) => Number(b.health === 'ok') - Number(a.health === 'ok'))
              list.push({ id: JSON.stringify([card.key, country]), name: card.name, country,
                genre: names.get(card.genre) || card.genre || 'Outros', live: true,
                logo: card.logo, sources })
            }
          }
        }
      }
      await Promise.all([worker(), worker()])
      return list.sort((a, b) => a.name.localeCompare(b.name, 'pt-BR') || a.country.localeCompare(b.country))
    }

    async function vod(kind, page, query) {
      const response = await get('vod/' + kind + '?limit=40&offset=' + page * 40 + '&q=' + encodeURIComponent(query))
      return { items: response.items.map(item => vodItem(item, kind)), total: response.total }
    }

    async function episodes(series, season) {
      const suffix = season == null ? '' : '?season=' + Number(season)
      const result = await get('vod/series/' + encodeURIComponent(series.id) + '/episodes' + suffix)
      return { items: result.items.map(item => vodItem(item, 'episode')),
        season: result.season, seasons: result.seasons.map(s => s.season) }
    }
    return { base, relay: gateway ? '' : base + '/hls-proxy', channels, vod, episodes }
  }

  function vodItem(item, kind) {
    return { id: item.id, name: (kind === 'episode' ? 'Ep. ' + item.episode + ' · ' : '') + item.title,
      genre: item.genre || item.year, country: item.country, logo: item.logo,
      series: kind === 'series', sources: media(item.url) ? [item] : [] }
  }

  function media(url) {
    try {
      const value = new URL(url)
      return /^https?:$/.test(value.protocol) && !value.username && !value.password
    } catch (_) { return false }
  }
  return { server, media }
})()
