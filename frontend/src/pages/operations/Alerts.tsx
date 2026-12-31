import { Link, useLocation } from 'react-router'

import { useApi } from '../../api/useApi'
import { DataCard } from '../../components/DataCard'
import { SeverityBadge } from '../../components/SeverityBadge'
import { useScope } from '../../filters/useFilters'
import { METHODS } from '../../lib/anomalies'
import { dayAndTime } from '../../lib/format'
import type { AnomalyItem } from '../../types/api'

function Alert({ alert }: { alert: AnomalyItem }) {
  const { search } = useLocation()
  return (
    <li className="py-3 first:pt-0 last:pb-0">
      <p className="flex flex-wrap items-baseline justify-between gap-x-3 text-sm">
        <Link to={{ pathname: `/anomalies/${String(alert.id)}`, search }} className="link">
          {METHODS[alert.category].name}
        </Link>
        <span className="text-xs">
          <SeverityBadge severity={alert.severity} />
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
