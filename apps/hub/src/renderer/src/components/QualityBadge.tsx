interface Props {
  quality: 'SD' | 'HD' | 'FHD' | '4K'
}

export default function QualityBadge({ quality }: Props) {
  const cls = {
    '4K': 'quality-4k',
    'FHD': 'quality-fhd',
    'HD': 'quality-hd',
    'SD': 'quality-sd',
  }[quality]

  return <span className={cls}>{quality}</span>
}
