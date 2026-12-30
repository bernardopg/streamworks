import type { ConfigItem, ConfigItemKind, SourceType } from '@/api/client'

export interface FieldSpec {
  key: string
  label: string
  placeholder: string
  help: string
  mono?: boolean
  multiline?: boolean
  required?: boolean
  choices?: string[]
}

export interface StateSpec {
  label: string
  tone: 'good' | 'warn' | 'bad' | 'muted'
  help: string
}

export interface KindSpec {
  title: string
  singular: string
  /** Título do card de criação. */
  newTitle: string
  intro: string
  /** Quando a mudança passa a valer, em uma frase. */
  applies: string
  primary: string
  fields: FieldSpec[]
  states: Record<string, StateSpec>
  defaultState: string
}

const toggleStates: KindSpec['states'] = {
  active: { label: 'Ativo', tone: 'good', help: 'Em uso.' },
  disabled: { label: 'Desligado', tone: 'muted', help: 'Guardado, mas sem efeito.' },
}

function specList(seed: boolean): KindSpec {
  return {
    title: seed ? 'Descoberta' : 'EPGs',
    singular: seed ? 'seed' : 'guia',
    newTitle: seed ? 'Nova seed' : 'Novo guia',
    intro: seed ? 'Pontos de partida para descobrir listas.' : 'Guias XMLTV em ordem de prioridade.',
    applies: seed ? 'Vale na próxima descoberta.' : 'Vale na próxima atualização do guia.',
    primary: 'name', defaultState: 'active',
    states: { ...toggleStates, quarantine: { label: 'Quarentena', tone: 'warn', help: 'Suspenso com motivo registrado.' } },
    fields: [
      { key: 'name', label: 'Nome', placeholder: seed ? 'indice-br' : 'guia-br', help: 'Identificador único, sem espaços.', required: true },
      { key: 'url', label: 'URL', placeholder: 'https://exemplo.test/lista', help: 'Endereço HTTP ou HTTPS.', required: true, mono: true },
      { key: 'group', label: 'Grupo', placeholder: 'br', help: 'Grupo da lista.' },
      { key: 'notes', label: 'Descrição', placeholder: 'Observações', help: 'Texto sem o separador |.' },
      ...(seed ? [
        { key: 'mode', label: 'Modo', placeholder: 'Padrão (fetch)', choices: ['fetch', 'crawl'], help: 'Baixar a lista ou percorrer links.' },
        { key: 'mirror', label: 'Espelho', placeholder: 'https://exemplo.test/reserva', help: 'URL alternativa opcional.' },
      ] : []),
    ],
  }
}

const seeds = specList(true)

const sourceStates: KindSpec['states'] = {
  active: { label: 'Ativa', tone: 'good', help: 'Baixada na agenda desta lista.' },
  quarantine: { label: 'Quarentena', tone: 'warn', help: 'Fora do download por baixa taxa de sucesso. Os canais bons continuam no cofre.' },
  disabled: { label: 'Desligada', tone: 'muted', help: 'Fora do download por decisão sua.' },
}

export const SOURCE_TYPES: Record<SourceType, { label: string; help: string }> = {
  stream: { label: 'Canais', help: 'Só canais ao vivo no último merge.' },
  mixed: { label: 'Misto', help: 'Canais e menos de 90% de filmes e séries.' },
  vod: { label: 'Cinema', help: 'Pelo menos 90% de filmes e séries.' },
  unknown: { label: 'Sem medição', help: 'Ainda sem download completo medido nos últimos dias.' },
}

export const KIND_SPECS: Record<ConfigItemKind, KindSpec> = {
  vod_sources: {
    ...seeds,
    title: 'Fontes do Cinema', singular: 'fonte', newTitle: 'Nova fonte do Cinema',
    intro: 'Listas de filmes e séries que só o job semanal baixa. Os canais delas entram no run diário pela última coleta.',
    applies: 'Vale na próxima coleta semanal.',
    states: sourceStates,
    fields: seeds.fields.map(field => field.key === 'name' ? { ...field, placeholder: 'br-cinema' }
      : field.key === 'group' ? { ...field, placeholder: 'country/br/vod' } : field),
  },
  epgs: specList(false),
  discovery_seeds: seeds,
  logo_aliases: {
    title: 'Aliases de logo', singular: 'alias', newTitle: 'Novo alias',
    intro: 'Imagens por país e canal, em ordem de preferência.',
    applies: 'Vale na próxima coleta de logos.', primary: 'slug', defaultState: 'active',
    states: toggleStates,
    fields: [
      { key: 'country', label: 'País', placeholder: 'br', help: 'Código do país.', required: true },
      { key: 'slug', label: 'Slug', placeholder: 'canal', help: 'Identificador exato do canal.', required: true },
      { key: 'url', label: 'URL do logo', placeholder: 'https://exemplo.test/logo.png', help: 'URL pública da imagem.', required: true, mono: true },
    ],
  },
  sources: {
    title: 'Fontes',
    singular: 'fonte',
    newTitle: 'Nova fonte',
    intro: 'Listas M3U que o pipeline baixa a cada run.',
    applies: 'Vale no próximo run do pipeline e no próximo comando do Telegram, sem reiniciar nada.',
    primary: 'name',
    defaultState: 'active',
    fields: [
      { key: 'name', label: 'Nome', placeholder: 'br-minha-lista', help: 'Identificador único: letras, números, ponto, hífen e sublinhado.', mono: true, required: true },
      { key: 'url', label: 'URL da lista', placeholder: 'https://raw.githubusercontent.com/usuario/repo/main/lista.m3u', help: 'Endereço direto do arquivo .m3u (no GitHub, a URL raw).', mono: true, required: true },
      { key: 'group', label: 'Grupo', placeholder: 'country/br/community', help: 'country/<país>/<família> ou global/<família>. Define em quais playlists a fonte entra.', mono: true },
      { key: 'notes', label: 'Descrição', placeholder: 'De onde vem e o que traz', help: 'Texto livre para você lembrar o que é esta fonte.', multiline: true },
    ],
    states: sourceStates,
  },
  blocked_hosts: {
    title: 'Hosts bloqueados',
    singular: 'host',
    newTitle: 'Novo host',
    intro: 'Domínios cujos streams são descartados antes da validação.',
    applies: 'Vale no próximo run do pipeline. O bloqueio também cobre os subdomínios.',
    primary: 'host',
    defaultState: 'blocked',
    fields: [
      { key: 'host', label: 'Host', placeholder: 'cdn.exemplo.com', help: 'Só o domínio ou o IP, sem http:// nem caminho.', mono: true, required: true },
      { key: 'note', label: 'Motivo', placeholder: '120 streams, nenhum respondeu em 3 runs', help: 'Por que este host foi bloqueado.', multiline: true },
    ],
    states: {
      blocked: { label: 'Bloqueado', tone: 'bad', help: 'Streams deste host são descartados.' },
      ignored: { label: 'Liberado', tone: 'muted', help: 'A linha fica guardada, mas o host volta a ser testado.' },
    },
  },
  filters: {
    title: 'Filtros',
    singular: 'filtro',
    newTitle: 'Novo filtro',
    intro: 'Expressões regulares que removem lixo, placeholders e entradas de teste.',
    applies: 'Vale no próximo run do pipeline.',
    primary: 'pattern',
    defaultState: 'active',
    fields: [
      { key: 'pattern', label: 'Expressão regular', placeholder: 'test\\s*stream', help: 'Comparada sem diferenciar maiúsculas com o nome, o grupo e a URL de cada entrada.', mono: true, required: true },
    ],
    states: {
      active: { label: 'Ativo', tone: 'good', help: 'Aplicado em todo run.' },
      disabled: { label: 'Desligado', tone: 'muted', help: 'Guardado, mas sem efeito.' },
    },
  },
}

export type SortKey = 'file' | 'name' | 'rate' | 'date'

export function itemLabel(kind: ConfigItemKind, item: ConfigItem): string {
  const value = item[KIND_SPECS[kind].primary as keyof ConfigItem]
  return typeof value === 'string' && value ? value : item.id
}

/** Data mais recente conhecida do item: mudança pela UI ou a citada na nota. */
export function itemDate(item: ConfigItem): string {
  return (item.updated_at || item.state_date || '').slice(0, 10)
}

export function formatDate(value: string): string {
  const [year, month, day] = value.slice(0, 10).split('-')
  return year && month && day ? `${day}/${month}/${year}` : ''
}

function fold(value: string): string {
  return value.normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase()
}

export function filterItems(items: ConfigItem[], query: string, state: string, type = ''): ConfigItem[] {
  const tokens = fold(query).split(/\s+/).filter(Boolean)
  return items.filter(item => {
    if (state && item.state !== state) return false
    if (type && item.type !== type) return false
    if (!tokens.length) return true
    const hay = fold([item.id, item.country, item.slug, item.mode, item.mirror, item.url, item.group, item.notes, item.note, item.reason, item.pattern].filter(Boolean).join(' '))
    return tokens.every(token => hay.includes(token))
  })
}

export function sortItems(kind: ConfigItemKind, items: ConfigItem[], sort: SortKey): ConfigItem[] {
  if (sort === 'file') return items
  const sorted = [...items]
  if (sort === 'name') {
    sorted.sort((a, b) => itemLabel(kind, a).localeCompare(itemLabel(kind, b), 'pt-BR'))
  } else if (sort === 'rate') {
    // Sem resultado no último run vai para o fim, não para o topo.
    sorted.sort((a, b) => (b.stats?.success_rate ?? -1) - (a.stats?.success_rate ?? -1))
  } else {
    sorted.sort((a, b) => itemDate(b).localeCompare(itemDate(a)))
  }
  return sorted
}

/** Página do GitHub (`/blob/`) em vez do arquivo cru; compara o host exato. */
function isGithubBlobPage(url: string): boolean {
  try {
    const parsed = new URL(url)
    return ['github.com', 'www.github.com'].includes(parsed.hostname.toLowerCase()) && parsed.pathname.includes('/blob/')
  } catch {
    return false
  }
}

/** O que o servidor põe no lugar da credencial de um endereço. */
export const MASK = '***'
export const MASK_HELP = `${MASK} esconde a credencial gravada. Deixe o endereço como está para mantê-la ou escreva-o completo.`

/** Endereço com a máscara só vale igual ao recebido: o servidor não tem como completar outro. */
export function maskErrors(fields: Record<string, string>, original: Record<string, string>): Record<string, string> {
  return Object.fromEntries(Object.entries(fields)
    .filter(([key, value]) => value.includes('://') && value.includes(MASK) && value.trim() !== (original[key] ?? '').trim())
    .map(([key]) => [key, `Escreva o endereço completo no lugar de ${MASK}.`]))
}

/** Mesmas regras do backend, para o erro aparecer no campo antes de salvar. */
export function validateFields(kind: ConfigItemKind, fields: Record<string, string>): Record<string, string> {
  const errors: Record<string, string> = {}
  if (kind === 'logo_aliases') {
    for (const key of ['country', 'slug']) {
      if (!fields[key]?.trim() || /[|\r\n]/.test(fields[key])) errors[key] = 'Informe um valor sem separadores.'
    }
    if (fields.country?.trim().startsWith('#')) errors.country = 'Não pode começar com #.'
    if (!/^https?:\/\/[^\s|]+$/i.test(fields.url?.trim() ?? '')) errors.url = 'Informe a URL da imagem.'
  } else if (kind === 'sources' || kind === 'vod_sources' || kind === 'epgs' || kind === 'discovery_seeds') {
    if (fields.mirror && !/^https?:\/\/[^\s|]+$/i.test(fields.mirror.trim())) errors.mirror = 'Informe a URL do espelho.'
    const name = (fields.name ?? '').trim()
    const url = (fields.url ?? '').trim()
    const group = (fields.group ?? '').trim()
    if (!/^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$/.test(name)) errors.name = 'Use letras, números, ponto, hífen e sublinhado, sem espaço.'
    if (!/^https?:\/\/[^\s|]+$/i.test(url)) errors.url = 'Precisa começar com http:// ou https:// e não ter espaço.'
    else if (isGithubBlobPage(url)) errors.url = 'Use a URL raw do GitHub, não a página /blob/.'
    if (group && !/^[A-Za-z0-9_./-]+$/.test(group)) errors.group = 'Use o formato country/br/community.'
    if ((fields.notes ?? '').includes('|')) errors.notes = 'Não use o caractere |.'
  } else if (kind === 'blocked_hosts') {
    const host = (fields.host ?? '').trim().replace(/^https?:\/\//i, '').split(/[/:]/)[0]
    if (!/^[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)+$/.test(host)) {
      errors.host = 'Informe só o domínio ou o IP.'
    }
  } else {
    const pattern = (fields.pattern ?? '').trim()
    if (!pattern) errors.pattern = 'A expressão não pode ficar vazia.'
    else if (pattern.startsWith('#')) errors.pattern = "Não pode começar com '#'."
    else {
      try {
        new RegExp(pattern, 'i')
      } catch (e) {
        errors.pattern = `Expressão inválida: ${e instanceof Error ? e.message : String(e)}`
      }
    }
  }
  return errors
}

export const applyLabel = { immediate: 'Vale já', next_run: 'No próximo run', restart: 'Ao reiniciar' }
