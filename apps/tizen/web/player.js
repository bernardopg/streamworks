// Uma sessão por vez. Um callback de prepareAsync pode chegar depois de Voltar.
window.TVPlayer = function (video, report, save, finished) {
  const av = window.webapis && window.webapis.avplay
  let generation = 0, timer, hls, native = false, paused = false, active = false
  let position = 0, duration = 0, item, routes, index, started, lastProgress, firstFrame
  let resumeAt = 0, retries = 0, sourceIndex = 0
  const history = []
  function log(event) {
    const route = routes[index]
    history.push({ event, player: native ? 'AVPlay' : 'HTML5', relay: route.relay,
      attempt: index + 1, ms: Date.now() - started })
    if (history.length > 40) history.shift()
  }
  function release() {
    ++generation
    clearInterval(timer)
    if (native) {
      try { av.stop() } catch (_) { /* ainda em preparação */ }
      try { av.close() } catch (_) { /* já fechado */ }
    }
    video.onended = video.onerror = video.ontimeupdate = null
    if (hls) hls.destroy()
    hls = null
    video.pause()
    video.removeAttribute('src')
    video.load()
    video.hidden = true
    document.getElementById('av').hidden = true
    native = active = paused = false
  }

  function open(entry, relay, choice, offset) {
    item = entry
    routes = []
    retries = 0
    sourceIndex = choice
    subtitlesOff = false
    resumeAt = position = offset || 0
    duration = 0
    const sources = item.sources.slice(choice).concat(item.sources.slice(0, choice))
    for (const source of sources) {
      const url = source.url
      const headers = source.headers || {}
      const agent = headers['User-Agent'] || headers['user-agent']
      const unsupported = Object.keys(headers).some(k => k.toLowerCase() !== 'user-agent')
      // Não envie cabeçalhos da origem na URL do relay nem como credencial da API.
      const format = /\.m3u8(?:$|[?#])/i.test(url) ? 'HLS' : source.format
      const direct = { url, agent, relay: false, format }
      const proxy = relay && { url: relay + '?url=' + encodeURIComponent(url) +
        (item.live ? '&live=1' : ''), relay: true, format }
      if (av && !unsupported) routes.push({ ...direct, av: true })
      if (!av && !unsupported && !agent) routes.push(direct)
      if (av && proxy) routes.push({ ...proxy, av: true })
      if (av && !unsupported && !agent) routes.push(direct)
      if (proxy) routes.push(proxy)
    }
    attempt(0)
  }

  function attempt(next) {
    release()
    if (next >= routes.length) {
      report('Não foi possível reproduzir. OK para tentar novamente ou Voltar.')
      return
    }
    index = next
    const route = routes[index]
    const current = generation
    native = !!route.av
    active = true
    firstFrame = 0
    started = lastProgress = Date.now()
    log('abrir')
    report(index ? 'Tentando outra opção…' : 'Abrindo…')
    function fail(reason) {
      if (current !== generation) return
      log(reason)
      if (!item.live) resumeAt = position
      // Após reprodução estável, reabrir a origem atual na borda do ao vivo.
      if (item.live && firstFrame && Date.now() - firstFrame >= 10000 && retries < 2) {
        retries++
        attempt(index)
      } else attempt(index + 1)
    }
    function ended() {
      if (current !== generation) return
      if (item.live) return fail('fim do sinal')
      save(item, 0)
      release()
      finished()
    }
    function progress(ms, total) {
      if (current !== generation || paused || !Number.isFinite(ms) || ms <= 0) return
      if (!firstFrame || ms !== position) {
        lastProgress = Date.now()
        if (!firstFrame) {
          firstFrame = lastProgress
          log('progresso')
          report(item.live ? 'Ao vivo' : 'Em reprodução')
        }
        if (lastProgress - firstFrame > 30000) retries = 0
        if (total > 0 && Number.isFinite(total)) duration = total
        position = ms
      }
    }
    timer = setInterval(() => {
      if (!paused && Date.now() - lastProgress > (route.relay ? 12000 : 8000)) fail('sem avanço')
    }, 500)
    try {
      if (native) {
        document.getElementById('av').hidden = false
        av.open(route.url)
        av.setDisplayRect(0, 0, 1920, 1080)
        av.setDisplayMethod('PLAYER_DISPLAY_MODE_LETTER_BOX')
        if (route.agent) av.setStreamingProperty('USER_AGENT', route.agent)
        av.setListener({
          onerror: () => fail('erro'),
          onstreamcompleted: ended,
          oncurrentplaytime: ms => progress(ms, duration)
        })
        av.prepareAsync(() => {
          if (current !== generation) return
          try {
            if (!item.live) duration = av.getDuration()
            av.play()
            if (resumeAt) seekTo(resumeAt)
          } catch (_) { fail('início') }
        }, () => fail('preparação'))
      } else {
        video.hidden = false
        video.onerror = () => fail('erro')
        video.onended = ended
        video.ontimeupdate = () => progress(video.currentTime * 1000, video.duration * 1000)
        const isHls = route.format === 'HLS'
        if (isHls && !video.canPlayType('application/vnd.apple.mpegurl') && window.Hls && Hls.isSupported()) {
          hls = new Hls({ maxBufferLength: 20, enableWorker: false })
          hls.on(Hls.Events.ERROR, (_, data) => { if (data.fatal) fail('HLS') })
          hls.loadSource(route.url)
          hls.attachMedia(video)
        } else video.src = route.url
        if (resumeAt) video.currentTime = resumeAt / 1000
        video.play().catch(() => fail('início'))
      }
    } catch (_) { fail('abertura') }
  }

  function seekTo(ms) {
    if (item.live || !active) return
    const target = Math.max(0, Math.min(ms, duration > 0 ? duration - 500 : ms))
    try {
      if (native) av.seekTo(Math.floor(target))
      else video.currentTime = target / 1000
      position = target
      lastProgress = Date.now()
    } catch (_) { report('Esta fonte não permite avançar.') }
  }

  function pause(value) {
    if (!active || value === paused || !firstFrame) return
    if (item.live && !value) return attempt(index)
    try {
      if (value) {
        if (!native && Number.isFinite(video.currentTime)) position = video.currentTime * 1000
        const engine = native ? av : video
        engine.pause()
      }
      else if (native) av.play()
      else video.play().catch(() => { if (active) report('Não foi possível retomar.') })
      paused = value
      lastProgress = Date.now()
      report(value ? 'Pausado' : '')
    } catch (_) { report('Comando indisponível.') }
  }

  function track(type) {
    if (!active || !firstFrame) return
    try {
      if (!native) throw Error()
      const tracks = av.getTotalTrackInfo().filter(t => t.type === type)
      if (!tracks.length) throw Error()
      const now = av.getCurrentStreamInfo().find(t => t.type === type)
      const i = now ? tracks.findIndex(t => t.index === now.index) + 1 : 0
      if (type === 'TEXT' && !subtitlesOff && i === tracks.length) {
        av.setSilentSubtitle(true)
        subtitlesOff = true
        return report('Legendas desativadas')
      }
      const selected = type === 'TEXT' && subtitlesOff ? 0 : i % tracks.length
      if (type === 'TEXT') { av.setSilentSubtitle(false); subtitlesOff = false }
      av.setSelectTrack(type, tracks[selected].index)
      report((type === 'TEXT' ? 'Legenda ' : 'Áudio ') + (selected + 1) + ' de ' + tracks.length)
    } catch (_) { report('Faixa indisponível nesta fonte.') }
  }
  let subtitlesOff = false
  return { open, pause, track, seek: delta => seekTo(position + delta),
    stop() {
      if (active && !item.live) save(item, position)
      release()
    },
    state: () => ({ active, position, duration, paused, sourceIndex, native, history: history.slice() }) }
}
