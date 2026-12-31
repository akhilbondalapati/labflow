import { capitalized } from '../lib/format'
import type { Severity } from '../types/api'

const LOOK: Record<Severity, { icon: string; tone: string }> = {
  low: { icon: '○', tone: 'text-muted' },
  medium: { icon: '◐', tone: 'text-warn' },
  high: { icon: '●', tone: 'text-bad' },
}

export function SeverityBadge({ severity }: { severity: Severity }) {
  const { icon, tone } = LOOK[severity]
  return (
    <span className={`font-medium whitespace-nowrap ${tone}`}>
      <span aria-hidden>{icon}</span> {capitalized(severity)}
    </span>
  )
}
