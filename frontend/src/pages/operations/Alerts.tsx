import { useApi } from '../../api/useApi'
import { DataCard } from '../../components/DataCard'
import { useScope } from '../../filters/useFilters'
import { capitalized, dayAndTime } from '../../lib/format'
import type { AnomalyItem, Severity } from '../../types/api'

const SEVERITY: Record<Severity, { icon: string; tone: string }> = {
  low: { icon: '○', tone: 'text-muted' },
  medium: { icon: '◐', tone: 'text-warn' },
  high: { icon: '●', tone: 'text-bad' },
}

function Alert({ alert }: { alert: AnomalyItem }) {
  const { icon, tone } = SEVERITY[alert.severity]
  return (
    <li className="py-3 first:pt-0 last:pb-0">
      <p className="flex flex-wrap items-baseline justify-between gap-x-3 text-sm">
        <span className="font-medium">{capitalized(alert.category.replaceAll('_', ' '))}</span>
        <span className={`text-xs font-medium ${tone}`}>
          <span aria-hidden>{icon}</span> {capitalized(alert.severity)}
        </span>
      </p>
      <p className="mt-0.5 text-sm">{alert.summary}</p>
      <p className="mt-0.5 text-xs text-muted">Since {dayAndTime(alert.detected_at)}</p>
    </li>
  )
}

export function Alerts({ className }: { className?: string }) {
  const { place } = useScope()
  const { test_category: category, ...where } = place
  const query = useApi('/api/v1/anomalies', { active: true, limit: 50, ...where })
  const checked = query.data?.detector?.checked_until
  return (
    <DataCard
      title="Active alerts"
      note={
        <>
          {checked ? `Checked until ${dayAndTime(checked)}, whatever period is chosen.` : null}
          {category && ' Alerts are not split by test category.'}
        </>
      }
      query={query}
      className={className}
      empty={(data) =>
        !data.detector
          ? 'Nothing was checked yet. Run make detect.'
          : data.items.length === 0 && 'No active alerts here'
      }
    >
      {(data) => (
        // Focusable, because a keyboard could not scroll it otherwise.
        <div tabIndex={0} role="region" aria-label="List of active alerts" className="max-h-72 overflow-y-auto pr-1">
          <ul className="divide-y divide-line">
            {data.items.map((alert) => (
              <Alert key={alert.id} alert={alert} />
            ))}
          </ul>
          {data.next_after !== null && (
            <p className="pt-3 text-sm text-muted">Only the latest {data.items.length} are shown.</p>
          )}
        </div>
      )}
    </DataCard>
  )
}
