const streamworksMark = './icons/icon-512.png'

interface Props {
  className?: string
}

export default function BrandMark({ className = 'h-8 w-8' }: Props) {
  return (
    <img
      src={streamworksMark}
      alt=""
      aria-hidden="true"
      className={`select-none rounded-[10px] shadow-violet-sm ${className}`}
      draggable={false}
    />
  )
}
