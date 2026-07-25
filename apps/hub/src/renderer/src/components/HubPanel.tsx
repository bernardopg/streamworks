import {
  Activity,
  ArrowUpRight,
  CheckCircle2,
  Globe2,
  MonitorPlay,
  Smartphone,
  TerminalSquare,
} from 'lucide-react'
import type { BackendStateResponse } from '@/types'
import BrandMark from './BrandMark'

export const VERSION = '1.1.12'
const ANDROID_GUIDE = 'https://gitlab.com/bernardopg/streamworks/-/blob/main/docs/platforms/android.md'

interface Props {
  backendReady: boolean
  backendState: BackendStateResponse | null
  onNavigate: (slug: string) => void
}

interface PlatformCard {
  name: string
  description: string
  environment: string
  icon: typeof MonitorPlay
  accent: string
  action: string
  run: () => void
}

function openExternal(url: string): void {
  if (window.electron) {
    void window.electron.shellOpen(url)
  } else {
    window.open(url, '_blank', 'noopener,noreferrer')
  }
}

function environmentLabel(): string {
  if (!window.electron) return 'Browser · PWA'
  const names: Record<string, string> = {
    linux: 'Linux · Wayland/X11',
    win32: 'Windows · Desktop',
    darwin: 'macOS · Desktop',
  }
  return names[window.electron.platform] ?? 'Desktop nativo'
}

export default function HubPanel({ backendReady, backendState, onNavigate }: Props) {
  const platforms: PlatformCard[] = [
    {
      name: 'TV & Desktop',
      description: 'Biblioteca, busca e player adaptativo em uma experiência nativa.',
      environment: environmentLabel(),
      icon: MonitorPlay,
      accent: 'from-violet-500/25 to-fuchsia-500/5 text-violet-200',
      action: 'Abrir biblioteca',
      run: () => onNavigate('destaque'),
    },
    {
      name: 'Web & iOS',
      description: 'A mesma interface como PWA para Safari, iPhone, iPad e browsers.',
      environment: 'Browser · PWA · LAN',
      icon: Globe2,
      accent: 'from-cyan-500/20 to-blue-500/5 text-cyan-200',
      action: window.electron ? 'Abrir no browser' : 'Usar nesta tela',
      run: () => window.electron
        ? openExternal('http://127.0.0.1:8472/app/')
        : onNavigate('destaque'),
    },
    {
      name: 'Android & TV',
      description: 'App Kotlin/Compose otimizado para toque, controle remoto e Android TV.',
      environment: 'Android · TV · Cast',
      icon: Smartphone,
      accent: 'from-emerald-500/20 to-teal-500/5 text-emerald-200',
      action: 'Guia de distribuição',
      run: () => openExternal(ANDROID_GUIDE),
    },
    {
      name: 'Operações & CLI',
      description: 'Pipeline, fontes, validação, diagnósticos e automação local.',
      environment: 'Python · Local-first',
      icon: TerminalSquare,
      accent: 'from-amber-500/20 to-orange-500/5 text-amber-100',
      action: 'Abrir operações',
      run: () => onNavigate('__operations__'),
    },
  ]

  return (
    <section className="relative flex min-h-full items-center justify-center overflow-hidden px-[var(--page-pad)] py-10 sm:py-14" aria-label="StreamWorks Hub">
      <div className="pointer-events-none absolute left-1/2 top-1/2 h-[620px] w-[620px] -translate-x-1/2 -translate-y-1/2 rounded-full bg-violet-600/[0.08] blur-3xl" />
      <div className="relative w-full max-w-5xl">
        <header className="mx-auto mb-8 max-w-2xl text-center sm:mb-10">
          <div className="mx-auto mb-5 flex h-20 w-20 items-center justify-center rounded-[26px] border border-violet-300/20 bg-white/[0.04] shadow-[0_0_60px_rgba(124,58,237,0.24)] backdrop-blur-xl">
            <BrandMark className="h-14 w-14" />
          </div>
          <div className="mb-3 flex items-center justify-center gap-2 text-[10px] font-black uppercase tracking-[0.24em] text-violet-300">
            <span>StreamWorks Hub</span>
            <span className="rounded-full border border-white/10 bg-white/[0.04] px-2 py-1 font-mono tracking-normal text-ink-400">v{VERSION}</span>
          </div>
          <h1 className="text-balance text-3xl font-black tracking-[-0.035em] text-white sm:text-5xl">
            Uma central. Todas as plataformas.
          </h1>
          <p className="mx-auto mt-4 max-w-xl text-sm leading-6 text-ink-400 sm:text-base">
            Escolha onde assistir ou operar. O catálogo, a identidade e o backend permanecem consistentes em qualquer ambiente.
          </p>
        </header>

        <div className="grid gap-3 sm:grid-cols-2 sm:gap-4">
          {platforms.map(platform => {
            const Icon = platform.icon
            return (
              <button
                key={platform.name}
                type="button"
                onClick={platform.run}
                className="group relative min-h-48 overflow-hidden rounded-3xl border border-white/10 bg-[#0d0d1a]/85 p-5 text-left shadow-[0_22px_60px_rgba(0,0,0,0.24)] backdrop-blur-xl transition duration-200 hover:-translate-y-0.5 hover:border-violet-300/30 hover:bg-[#121225] focus:outline-none focus:ring-2 focus:ring-violet-400/50 sm:p-6"
              >
                <div className={`absolute inset-0 bg-gradient-to-br opacity-80 ${platform.accent}`} />
                <div className="relative flex h-full flex-col">
                  <div className="mb-5 flex items-start justify-between">
                    <span className="flex h-11 w-11 items-center justify-center rounded-2xl border border-white/10 bg-black/25 text-current shadow-inner">
                      <Icon size={21} strokeWidth={1.8} />
                    </span>
                    <span className="rounded-full border border-white/10 bg-black/20 px-2.5 py-1 font-mono text-[10px] text-ink-300">v{VERSION}</span>
                  </div>
                  <h2 className="text-lg font-black tracking-tight text-white">{platform.name}</h2>
                  <p className="mt-2 flex-1 text-sm leading-5 text-ink-400">{platform.description}</p>
                  <div className="mt-5 flex items-end justify-between gap-3">
                    <span className="inline-flex items-center gap-1.5 text-[10px] font-bold uppercase tracking-[0.14em] text-ink-500">
                      <Activity size={12} /> {platform.environment}
                    </span>
                    <span className="inline-flex items-center gap-1 text-xs font-bold text-white transition group-hover:text-violet-200">
                      {platform.action} <ArrowUpRight size={14} />
                    </span>
                  </div>
                </div>
              </button>
            )
          })}
        </div>

        <footer className="mt-5 flex flex-wrap items-center justify-center gap-x-5 gap-y-2 text-[11px] text-ink-600">
          <span className="inline-flex items-center gap-1.5">
            <CheckCircle2 size={13} className={backendReady ? 'text-emerald-400' : 'text-amber-400'} />
            Backend {backendReady ? 'pronto' : 'iniciando'}
          </span>
          <span>{backendState?.web_app ? 'PWA disponível' : 'PWA preparando'}</span>
          <span>Local-first · sem conta obrigatória</span>
        </footer>
      </div>
    </section>
  )
}
