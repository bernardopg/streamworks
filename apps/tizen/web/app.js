'use strict'
const $ = selector => document.querySelector(selector)
const root = $('#content')
const osd = $('#osd')
const main = $('main')
let server, channels = [], screen, playing, toast, request = 0, suspended = false
const stack = []
const player = TVPlayer($('video'), report, save, closePlayer)
const rows = []
const tizenApi = window.tizen
const keyCodes = { 13: 'Enter', 37: 'ArrowLeft', 38: 'ArrowUp', 39: 'ArrowRight', 40: 'ArrowDown',
  10009: 'Back', 415: 'MediaPlay', 19: 'MediaPause', 413: 'MediaStop',
  417: 'MediaFastForward', 412: 'MediaRewind', 10252: 'MediaPlayPause', 427: 'ChannelUp', 428: 'ChannelDown' }
for (let n = 0; n < 10; n++) keyCodes[48 + n] = String(n)
for (const key of window.tvKeys) {
  try {
    if (tizenApi && tizenApi.tvinputdevice) {
      const entry = tizenApi.tvinputdevice.getKey(key)
      if (entry) keyCodes[entry.code] = key
      tizenApi.tvinputdevice.registerKey(key)
    }
  } catch (_) { /* indisponível neste controle ou já registrada pelo TizenBrew */ }
}

function read(key, fallback) {
  try { return JSON.parse(localStorage.getItem('sw.tv.' + key)) || fallback }
  catch (_) { return fallback }
}
function write(key, value) {
  try { localStorage.setItem('sw.tv.' + key, JSON.stringify(value)) }
  catch (_) { report('Armazenamento indisponível.') }
}
function pref(name) { return server.base + ':' + name }
function save(item, ms) {
  const points = read(pref('progress'), [])
  const rest = points.filter(entry => entry.id !== item.id)
  if (ms > 1000) rest.unshift({ id: item.id, ms: Math.round(ms) })
  write(pref('progress'), rest.slice(0, 150))
}
function resume(item) {
  if (item.live) return 0
  const entry = read(pref('progress'), []).find(p => p.id === item.id)
  return entry ? entry.ms : 0
}
function clock(ms) {
  const sec = Math.floor(ms / 1000)
  return Math.floor(sec / 60) + ':' + String(sec % 60).padStart(2, '0')
}
function time() { $('time').textContent = new Date().toTimeString().slice(0, 5) }
time()
setInterval(time, 15000)

function node(tag, text, parent = root, className = '') {
  const el = document.createElement(tag)
  if (text) el.textContent = text
  el.className = className
  parent.appendChild(el)
  return el
}
function row(style = '') {
  const el = node('div', '', root, 'row ' + style)
  rows.push([])
  return el
}
function control(parent, label, action, style = '') {
  const el = node('button', label, parent, style)
  el.onclick = action
  rows[rows.length - 1].push(el)
  return el
}
function field(label, value, type = 'text') {
  const line = row('field')
  const wrapper = node('label', label, line)
  const input = node('input', '', wrapper)
  input.type = type
  input.value = value
  input.autocomplete = 'off'
  input.spellcheck = false
  rows[rows.length - 1].push(input)
  return input
}
function focusAt(y, x) {
  if (!rows.length) return
  const line = Math.max(0, Math.min(y, rows.length - 1))
  const col = Math.max(0, Math.min(x, rows[line].length - 1))
  screen.focus = [line, col]
  rows[line][col].focus()
}
function show(next, replace = false) {
  if (screen && !replace) stack.push(screen)
  screen = next
  draw()
}
function back() {
  if (playing) return closePlayer()
  if (stack.length) return show(stack.pop(), true)
  if (location.pathname.startsWith('/module/')) return window.history.back()
  if (tizenApi && tizenApi.application) tizenApi.application.getCurrentApplication().exit()
  else window.history.back()
}
function title(label, meta) {
  const header = node('div', '', root, 'title')
  node('h1', label, header)
  if (meta) node('span', meta, header)
}
function message(error) {
  if (/^(401|403)$/.test(error.message)) return 'Acesso recusado. Confira o token de aparelho.'
  if (error.message === '404') return 'Catálogo indisponível. Confira o endereço e a publicação do servidor.'
  if (error.message === 'contract') return 'O servidor precisa publicar um catálogo v3 válido.'
  return 'Sem resposta do servidor. Confira a rede e tente novamente.'
}
async function connect(address, token) {
  let next
  try { next = Catalog.server(address, token) }
  catch (_) { $('#status').textContent = 'Use http ou https e, para o gateway, termine com /catalog.'; return }
  const id = ++request
  $('#status').textContent = 'Carregando canais…'
  try {
    const list = await next.channels()
    if (request !== id) return
    server = next
    channels = list
    write('address', next.base)
    stack.length = 0
    show({ type: 'home' }, true)
  } catch (error) {
    if (request === id) $('#status').textContent = message(error)
  }
}
function settings() {
  title('Conectar ao StreamWorks')
  const address = field('Endereço do servidor', read('address', ''), 'url')
  address.placeholder = 'https://servidor/catalog'
  const token = field('Token do aparelho', '', 'password')
  token.maxLength = 1024
  const buttons = row()
  control(buttons, 'Conectar', () => connect(address.value, token.value.trim()))
  control(buttons, 'Diagnóstico', diagnostics)
  if (server) control(buttons, 'Desconectar', () => {
    server = null
    channels = []
    write('address', '')
    stack.length = 0
    show({ type: 'settings' }, true)
  })
  node('p', 'O token vale só durante esta sessão. Em uma rede local aberta, deixe o campo vazio.').id = 'status'
}
function diagnostics() {
  show({ type: 'debug' })
}
function debug() {
  title('Diagnóstico')
  const ua = navigator.userAgent.match(/(?:Tizen |Chrome\/)[\d.]+/g) || []
  node('p', ua.join(' · ') + '   |   AVPlay ' + (window.webapis && webapis.avplay ? 'disponível' : 'ausente') +
    '   |   MSE ' + (window.MediaSource ? 'disponível' : 'ausente') + '   |   ' + channels.length + ' canais')
  node('pre', player.state().history.slice(-8).map(e =>
    e.player + (e.relay ? ' via relay' : ' direto') + ' · ' + e.event + ' · ' + e.ms + ' ms').join('\n') ||
    'Nenhuma reprodução nesta sessão.')
  control(row(), 'Voltar', back)
}
function list(label, items, extra = {}) {
  show({ type: 'list', label, items, page: 0, ...extra })
}
function favorites() {
  const ids = new Set(read(pref('favorites'), []))
  return channels.filter(c => ids.has(c.id))
}
function home() {
  const nav = row('nav')
  control(nav, 'Ao vivo', () => list('Ao vivo', channels))
  control(nav, 'Categorias', () => show({ type: 'genres', page: 0 }))
  control(nav, 'Filmes', () => vod('movies'))
  control(nav, 'Séries', () => vod('series'))
  control(nav, 'Favoritos', () => list('Favoritos', favorites(), { favorites: true }))
  control(nav, 'Buscar', () => search(''))
  control(nav, 'Ajustes', () => show({ type: 'settings' }))
  const pinned = favorites()
  title(pinned.length ? 'Seus favoritos' : 'No ar agora', channels.length + ' canais')
  const items = pinned.length ? pinned : channels
  grid(items.slice(0, 8), item => detail(item, items))
}
function grid(items, select) {
  if (!items.length) node('p', 'Nenhum título encontrado.')
  let line
  items.forEach((item, i) => {
    if (i % 4 === 0) line = row('tiles')
    const card = control(line, '', () => select(item), 'tile')
    const mark = node('span', item.name.slice(0, 2).toUpperCase(), card, 'mark')
    if (Catalog.media(item.logo)) {
      const image = node('img', '', mark)
      image.alt = ''
      image.referrerPolicy = 'no-referrer'
      image.onload = () => mark.classList.add('loaded')
      image.onerror = () => image.remove()
      image.src = item.logo
    }
    node('strong', item.name, card)
    node('small', [item.country, item.genre].filter(Boolean).join(' · '), card)
  })
}
function search(initial) {
  show({ type: 'search', initial })
}
function normalized(text) {
  return text.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase()
}
function searchForm() {
  title('Buscar')
  const q = field('Canal, filme ou série', screen.initial)
  const line = row()
  control(line, 'Canais', () => list('Canais', channels.filter(c => normalized(c.name).includes(normalized(q.value.trim())))))
  control(line, 'Filmes', () => vod('movies', 0, q.value.trim()))
  control(line, 'Séries', () => vod('series', 0, q.value.trim()))
  q.oninput = () => { screen.initial = q.value }
}
function vod(kind, batch = 0, query = '', replace = false) {
  load(() => server.vod(kind, batch, query), result => ({
    type: 'list', label: kind === 'series' ? 'Séries' : 'Filmes',
    ...result, kind, query, batch, page: 0
  }), replace)
}
function episodes(series, season, replace = false) {
  load(() => server.episodes(series, season), result => ({
    type: 'list', label: series.name, series, ...result, page: 0
  }), replace)
}
async function load(fetchItems, view, replace) {
  show({ type: 'loading' }, replace)
  const id = request
  try {
    const result = await fetchItems()
    if (id === request) show(view(result), true)
  } catch (e) {
    if (id === request) show({ type: 'error', label: message(e), retry: () => load(fetchItems, view, true) }, true)
  }
}
function browse() {
  const s = screen
  const categories = s.type === 'genres'
  const items = categories ? Array.from(new Set(channels.map(c => c.genre))).sort().map(name => ({ name }))
    : s.favorites ? favorites() : s.items
  const total = s.total == null ? items.length : s.total
  const pages = Math.max(1, Math.ceil(items.length / 8))
  s.page = Math.min(s.page, pages - 1)
  const start = s.page * 8, offset = (s.batch || 0) * 40
  title(categories ? 'Categorias' : s.label, total ? (offset + start + 1) + '–' +
    Math.min(offset + start + 8, total) + ' de ' + total : '')
  grid(items.slice(start, start + 8), item => {
    if (categories) list(item.name, channels.filter(c => c.genre === item.name))
    else if (item.series) episodes(item)
    else detail(item, items)
  })
  const line = row('pages')
  if (s.page || s.batch) control(line, 'Anterior', () => {
    if (s.page) { s.page--; s.focus = [0, 0]; draw() }
    else vod(s.kind, s.batch - 1, s.query, true)
  })
  if (start + 8 < items.length || offset + items.length < total) control(line, 'Próxima', () => {
    if (s.page + 1 < pages) { s.page++; s.focus = [0, 0]; draw() }
    else vod(s.kind, s.batch + 1, s.query, true)
  })
  if (s.series) control(line, 'Temporada ' + s.season, () => {
    const next = (s.seasons.indexOf(s.season) + 1) % s.seasons.length
    episodes(s.series, s.seasons[next], true)
  })
  control(line, 'Voltar', back)
}
function detail(item, items) { show({ type: 'detail', item, items, choice: 0 }) }
function details() {
  const s = screen, item = s.item, source = item.sources[s.choice]
  title(item.name)
  node('p', [item.country, item.genre, source && source.format].filter(Boolean).join(' · '))
  const buttons = row()
  if (source) {
    const ms = resume(item)
    control(buttons, ms ? 'Retomar em ' + clock(ms) : 'Assistir', () => play(item, s.items, s.choice, ms))
    if (ms) control(buttons, 'Do início', () => play(item, s.items, s.choice, 0))
    if (item.sources.length > 1) control(buttons,
      (source.quality || 'Fonte') + ' · ' + (s.choice + 1) + '/' + item.sources.length,
      () => { s.choice = (s.choice + 1) % item.sources.length; draw() })
  } else node('p', 'Fonte indisponível.')
  if (item.live) {
    const ids = new Set(read(pref('favorites'), []))
    control(buttons, ids.has(item.id) ? 'Remover dos favoritos' : 'Favoritar', () => {
      if (ids.has(item.id)) ids.delete(item.id)
      else ids.add(item.id)
      write(pref('favorites'), Array.from(ids))
      draw()
    })
  }
  control(buttons, 'Voltar', back)
  node('p', 'Durante o vídeo, OK pausa ou retoma. Use ↑ para áudio e ↓ para legendas.' +
    (item.live ? ' Troque de canal com CH +/−.' : ' Use ← ou → para pular 10 segundos.'))
}
function draw() {
  request++
  root.textContent = ''
  rows.length = 0
  switch (screen.type) {
    case 'settings': settings(); break
    case 'home': home(); break
    case 'debug': debug(); break
    case 'search': searchForm(); break
    case 'detail': details(); break
    case 'loading': title('Carregando…'); control(row(), 'Voltar', back); break
    case 'error': node('p', screen.label); control(row(), 'Tentar novamente', screen.retry); break
    default: browse()
  }
  focusAt(...(screen.focus || [0, 0]))
}

function report(text) {
  clearTimeout(toast)
  osd.hidden = !text
  if (!text) return
  osd.textContent = ''
  if (playing) {
    const state = player.state()
    node('strong', playing.item.name, osd)
    node('small', playing.item.live ? 'Ao vivo · Canal +/− para trocar' :
      clock(state.position) + ' / ' + clock(state.duration) + ' · Esquerda e direita para pular 10 s', osd)
  }
  node('div', text, osd)
  if (!playing || (player.state().active && !player.state().paused)) {
    toast = setTimeout(() => { osd.hidden = true }, 4000)
  }
}
function play(item, items, choice, ms) {
  main.hidden = true
  playing = { item, items, choice }
  player.open(item, server.relay, choice, ms)
}
function closePlayer() {
  player.stop()
  playing = null
  main.hidden = false
  report('')
  draw()
}
function remote(key) {
  const state = player.state()
  const { item, items, choice } = playing
  if (key === 'Back' || key === 'MediaStop') return closePlayer()
  if (!state.active && key === 'Enter') return play(item, items, choice, resume(item))
  if (key === 'ChannelUp' || key === 'ChannelDown') {
    if (!item.live) return
    const pos = (items.indexOf(item) + (key === 'ChannelUp' ? 1 : -1) + items.length) % items.length
    player.stop()
    screen.item = items[pos]
    screen.choice = 0
    return play(items[pos], items, 0, 0)
  }
  if (key === 'Enter' || key === 'MediaPlayPause') player.pause(!state.paused)
  if (key === 'MediaPlay' || key === 'MediaPause') player.pause(key === 'MediaPause')
  if (key === 'ArrowUp') player.track('AUDIO')
  if (key === 'ArrowDown') player.track('TEXT')
  if (['ArrowLeft', 'ArrowRight', 'MediaFastForward', 'MediaRewind'].includes(key)) {
    player.seek(['ArrowLeft', 'MediaRewind'].includes(key) ? -10000 : 10000)
    report('OK pausa ou retoma · ↑ Áudio · ↓ Legendas')
  }
}
document.addEventListener('keydown', event => {
  const key = keyCodes[event.keyCode] || (event.key === 'Escape' ? 'Back' : event.key)
  if (playing) {
    event.preventDefault()
    if (!event.repeat || key.startsWith('Arrow') || key.startsWith('Channel')) remote(key)
    return
  }
  const input = event.target.tagName === 'INPUT'
  if (input && ['ArrowLeft', 'ArrowRight', 'Backspace'].includes(key)) return
  if (key === 'Back' || key === 'Backspace' || event.keyCode === 65385) {
    event.preventDefault()
    if (!event.repeat) back()
    return
  }
  if (/^\d$/.test(key) && server && !input) {
    event.preventDefault()
    return search(key)
  }
  if (!rows.length) return
  const [y, x] = screen.focus
  if (!input && (key === 'ChannelUp' || key === 'ChannelDown') && screen.type === 'list') {
    event.preventDefault()
    const label = key === 'ChannelUp' ? 'Próxima' : 'Anterior'
    const button = rows[rows.length - 1].find(el => el.textContent === label)
    if (button) button.click()
    return
  }
  if (key === 'Enter' || event.keyCode === 65376) {
    event.preventDefault()
    if (event.repeat) return
    if (input) focusAt(y + 1, 0)
    else rows[y][x].click()
    return
  }
  if (!key.startsWith('Arrow')) return
  event.preventDefault()
  focusAt(y + Number(key === 'ArrowDown') - Number(key === 'ArrowUp'),
    x + Number(key === 'ArrowRight') - Number(key === 'ArrowLeft'))
})
document.addEventListener('focusin', e => {
  rows.forEach((line, y) => {
    const x = line.indexOf(e.target)
    if (x >= 0) screen.focus = [y, x]
  })
})
document.addEventListener('visibilitychange', () => {
  if (!playing) return
  if (document.hidden) {
    suspended = true
    player.stop()
  } else if (suspended) {
    suspended = false
    play(playing.item, playing.items, playing.choice, resume(playing.item))
  }
})
window.addEventListener('pagehide', () => { if (playing) player.stop() })
show({ type: 'settings' })
