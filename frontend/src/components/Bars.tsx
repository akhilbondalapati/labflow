import type { ReactNode } from 'react'

import { count, percent } from '../lib/format'

interface Bar {
  key: string
  label: ReactNode
  detail?: string | undefined
  value: number
}

/** How a total is made up, the largest part first. */
export function Bars({ bars, total }: { bars: Bar[]; total: number }) {
  const most = Math.max(...bars.map((bar) => bar.value), 1)
  return (
    <ul className="space-y-3">
      {bars.map(({ key, label, detail, value }) => (
        <li key={key} className="text-sm">
          <div className="flex items-baseline justify-between gap-3">
            <span className="min-w-0 font-medium">{label}</span>
            <span className="shrink-0 tabular-nums">
              {count(value)} <span className="text-muted">({percent(value / total, 0)})</span>
            </span>
          </div>
          {detail && <p className="text-muted">{detail}</p>}
          <span aria-hidden className="mt-1 block h-2">
            <span
              className="block h-2 rounded-r bg-series-1"
              style={{ width: `${String((value / most) * 100)}%` }}
            />
          </span>
        </li>
      ))}
    </ul>
  )
}
