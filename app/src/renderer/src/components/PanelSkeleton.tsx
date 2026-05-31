/** Skeletons reutilizáveis para os painéis de sistema enquanto carregam. */

export function CardGridSkeleton({ cards = 8 }: { cards?: number }) {
  return (
    <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-4" aria-hidden="true">
      {Array.from({ length: cards }).map((_, i) => (
        <div key={i} className="skeleton h-[88px] rounded-2xl" />
      ))}
    </div>
  )
}

export function BlockSkeleton({ height = 'h-40' }: { height?: string }) {
  return <div className={`skeleton w-full rounded-2xl ${height}`} aria-hidden="true" />
}

export function RowsSkeleton({ rows = 6 }: { rows?: number }) {
  return (
    <div className="space-y-2" aria-hidden="true">
      {Array.from({ length: rows }).map((_, i) => (
        <div key={i} className="skeleton h-9 w-full rounded-lg" />
      ))}
    </div>
  )
}
