import { useState } from 'react'
import { Drama, LayoutGrid, Rabbit, Shapes, Smartphone, Sparkles } from 'lucide-react'
import type { LucideIcon } from 'lucide-react'
import { sectionSummary } from '@/lib/cinemaSections'
import type { CinemaSection } from '@/lib/cinemaSections'

// ADD-23: as seções do Cinema, em cartões que rolam de lado. Cada cartão tem
// ao fundo uma colagem de capas da própria seção, para ela se anunciar pelo
// que tem dentro. "Tudo" vem primeiro e desfaz o filtro. Cada seção tem a sua
// cor, para o olho achar a mesma seção de novo sem ler o nome.

interface Props {
  sections: CinemaSection[]
  /** Id da seção escolhida; vazio é "Tudo". */
  value: string
  onChange: (id: string) => void
  /** Capas de cada seção (`id -> endereços`), quando já chegaram. */
  covers?: Record<string, string[]>
}

interface Look {
  icon: LucideIcon
  /** Borda do cartão escolhido e fundo do ícone, na cor da seção. */
  active: string
  chip: string
}

const LOOKS: Record<string, Look> = {
  anime: { icon: Sparkles, active: 'border-fuchsia-300', chip: 'bg-fuchsia-300' },
  dorama: { icon: Drama, active: 'border-rose-300', chip: 'bg-rose-300' },
  novela: { icon: Shapes, active: 'border-amber-300', chip: 'bg-amber-300' },
  novelinha: { icon: Smartphone, active: 'border-sky-300', chip: 'bg-sky-300' },
  desenho: { icon: Rabbit, active: 'border-emerald-300', chip: 'bg-emerald-300' },
}
const ALL: Look = { icon: LayoutGrid, active: 'border-white', chip: 'bg-white' }
/** Seção que o servidor passou a anunciar e este Hub ainda não conhece. */
const UNKNOWN: Look = { icon: Shapes, active: 'border-violet-300', chip: 'bg-violet-300' }

export default function CinemaSections({ sections, value, onChange, covers = {} }: Props) {
  if (sections.length === 0) return null
  return (
    <nav className="mx-auto max-w-[1600px] px-[var(--page-pad)] pt-2 sm:pt-5" aria-label="Seções do Cinema">
      <div className="-m-1.5 flex snap-x gap-2 sm:gap-3 overflow-x-auto p-1.5 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
        <SectionCard look={ALL} label="Tudo" detail="Filmes, séries e addons" active={value === ''} onClick={() => onChange('')} />
        {sections.map(section => (
          <SectionCard
            key={section.id}
            look={LOOKS[section.id] ?? UNKNOWN}
            label={section.label}
            detail={sectionSummary(section)}
            title={section.description}
            covers={covers[section.id]}
            active={value === section.id}
            // Tocar de novo na seção escolhida volta para "Tudo".
            onClick={() => onChange(value === section.id ? '' : section.id)}
          />
        ))}
      </div>
    </nav>
  )
}

function Cover({ src }: { src: string }) {
  const [failed, setFailed] = useState(false)
  if (failed) return <span className="h-full flex-1 bg-white/[0.03]" />
  return <img src={src} alt="" loading="lazy" decoding="async" referrerPolicy="no-referrer" onError={() => setFailed(true)} className="h-full min-w-0 flex-1 object-cover" />
}

function SectionCard({ look, label, detail, title, covers, active, onClick }: { look: Look; label: string; detail: string; title?: string; covers?: string[]; active: boolean; onClick: () => void }) {
  const Icon = look.icon
  return (
    <button
      type="button"
      onClick={onClick}
      aria-pressed={active}
      title={title}
      className={`group relative isolate flex max-sm:h-11 max-sm:w-auto max-sm:items-center max-sm:rounded-full max-sm:border max-sm:px-4 max-sm:py-0 flex-shrink-0 snap-start items-end overflow-hidden rounded-2xl border-2 bg-[#101018] p-3 text-left transition focus:outline-none focus-visible:ring-2 focus-visible:ring-white/60 sm:h-28 sm:w-60 ${active ? 'max-sm:bg-white max-sm:border-white max-sm:[&_span]:text-black ' + look.active : 'border-white/[0.08] hover:border-white/30'}`}
    >
      {covers && covers.length > 0 && (
        <span className={`max-sm:hidden absolute inset-0 -z-20 flex transition duration-300 group-hover:scale-105 ${active ? 'opacity-60' : 'opacity-40 group-hover:opacity-55'}`} aria-hidden="true">
          {covers.slice(0, 4).map(src => <Cover key={src} src={src} />)}
        </span>
      )}
      {/* O véu escurece a metade de baixo, onde fica o texto: capa clara não o apaga. */}
      <span className="max-sm:hidden absolute inset-0 -z-10 bg-gradient-to-t from-[#08080d] from-35% via-[#08080d]/85 via-60% to-[#08080d]/25" aria-hidden="true" />
      <span className="flex min-w-0 items-center gap-2.5">
        <span className={`max-sm:hidden flex h-9 w-9 flex-shrink-0 items-center justify-center rounded-xl text-black ${look.chip}`}><Icon size={18} aria-hidden="true" /></span>
        <span className="min-w-0">
          <span className="block truncate text-sm font-semibold text-white">{label}</span>
          <span className="max-sm:sr-only block truncate text-[11px] text-ink-200">{detail}</span>
        </span>
      </span>
    </button>
  )
}
