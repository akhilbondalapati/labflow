import type { ReactNode } from 'react'

export interface Measure {
  key: string
  label: ReactNode
  value: number
  /** The lowest and highest run, or the ends of an interval. */
  low?: number
  high?: number
  /** Paler, for what is only compared with. */
  secondary?: boolean
  /** A word next to the value, for example that it misses a target. */
  remark?: string | null
}

interface Props {
  measures: Measure[]
  format: (value: number) => string
  target?: { value: number; label: string }
  /** What the line from low to high means. */
  spreadLabel?: string
}

/** One bar per measurement on a common scale from zero, with its spread and a target. */
export function Measures({ measures, format, target, spreadLabel = 'Slowest to fastest run' }: Props) {
  const most = Math.max(...measures.map((m) => m.high ?? m.value), target?.value ?? 0) || 1
  const at = (value: number) => `${String((value / most) * 100)}%`
  const spread = measures.some((m) => m.low !== undefined)
  return (
    <>
      {(target || spread) && (
        <ul className="mb-3 flex flex-wrap gap-x-4 gap-y-1 text-sm text-muted">
          {spread && (
            <li className="flex items-center gap-1.5">
              <span aria-hidden className="w-4 border-t-2 border-ink" />
              {spreadLabel}
            </li>
          )}
          {target && (
            <li className="flex items-center gap-1.5">
              <span aria-hidden className="h-3.5 border-l-2 border-dashed border-muted" />
              {target.label}
            </li>
          )}
        </ul>
      )}
      <ul className="space-y-3">
        {measures.map(({ key, label, value, low, high, secondary, remark }) => (
          <li key={key} className="text-sm">
            <div className="flex items-baseline justify-between gap-3">
              <span className={`min-w-0 ${secondary ? '' : 'font-medium'}`}>{label}</span>
              <span className="shrink-0 text-right tabular-nums">
                {remark && <span className="mr-2 text-bad">{remark}</span>}
                <span className="font-medium">{format(value)}</span>
                {low !== undefined && high !== undefined && (
                  <span className="text-muted">
                    {' '}
                    ({format(low)} to {format(high)})
                  </span>
                )}
              </span>
            </div>
            <span aria-hidden className="relative mt-1 block h-3">
              <span
                className={`absolute inset-y-0.5 left-0 rounded-r bg-series-1 ${secondary ? 'opacity-40' : ''}`}
                style={{ width: at(value) }}
              />
              {low !== undefined && high !== undefined && (
                <span
                  className="absolute top-1/2 -mt-px min-w-0.5 border-t-2 border-ink"
                  style={{ left: at(low), width: at(high - low) }}
                />
              )}
              {target && (
                <span
                  className="absolute -inset-y-0.5 -ml-px border-l-2 border-dashed border-muted"
                  style={{ left: at(target.value) }}
                />
              )}
            </span>
          </li>
        ))}
      </ul>
    </>
  )
}
