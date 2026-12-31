import { Link, useLocation } from 'react-router'

import { duration, measured, METHODS, placeName } from '../lib/anomalies'
import { dayAndTime, decimal } from '../lib/format'
import type { AnomalyItem } from '../types/api'
import { Listing } from './Listing'
import { SeverityBadge } from './SeverityBadge'

const COLUMNS = [
  { name: 'Alert' },
  { name: 'Severity' },
  { name: 'Detected' },
  { name: 'Lasted' },
  { name: 'Observed', numeric: true },
  { name: 'Expected', numeric: true },
  { name: 'Score', numeric: true },
]

interface Props {
  caption: string
  alerts: AnomalyItem[]
  more?: Parameters<typeof Listing>[0]['more']
}

export function AlertList({ caption, alerts, more }: Props) {
  // The filters come along, so that they are still there on the way back.
  const { search } = useLocation()
  return (
    <Listing
      caption={caption}
      columns={COLUMNS}
      {...(more && { more })}
      rows={alerts.map((alert) => ({
        key: alert.id,
        cells: [
          <div key="alert" className="min-w-44">
            <Link to={{ pathname: `/anomalies/${String(alert.id)}`, search }} className="link">
              {METHODS[alert.category].name}
            </Link>
            <span className="block text-muted">{placeName(alert)}</span>
          </div>,
          <SeverityBadge key="severity" severity={alert.severity} />,
          dayAndTime(alert.detected_at),
          duration(alert),
          <span key="observed" title={alert.unit}>
            {measured(alert.observed, alert.unit)}
          </span>,
          <span key="expected" title={alert.unit}>
            {measured(alert.expected, alert.unit)}
          </span>,
          decimal(alert.score),
        ],
      }))}
    />
  )
}
