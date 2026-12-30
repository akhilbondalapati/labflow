import { decimal } from '../lib/format'

export interface Change {
  /** As shown, for example "+4.2%". */
  text: string
  /** Null if more is neither good nor bad. */
  good: boolean | null
  versus: string
}

/**
 * How a figure changed. Shares are compared in percentage points, because "5% more" of a
 * percentage could mean two things.
 */
export function changeOf(
  now: number | null,
  before: number | null | undefined,
  versus: string,
  { share = false, better }: { share?: boolean; better?: 'more' | 'less' } = {},
): Change | null {
  if (now === null || before === null || before === undefined || (!share && before === 0)) return null
  const difference = share ? (now - before) * 100 : ((now - before) / before) * 100
  const rounded = Math.round(difference * 10) / 10
  const unit = share ? ' points' : '%'
  const sign = rounded > 0 ? '+' : rounded < 0 ? '−' : '±'
  return {
    text: `${sign}${decimal(Math.abs(rounded))}${unit}`,
    good: better === undefined || rounded === 0 ? null : rounded > 0 === (better === 'more'),
    versus,
  }
}

export function StatTile(props: { label: string; value: string; detail?: string; change?: Change | null }) {
  const { label, value, detail, change } = props
  const tone = change?.good == null ? 'text-muted' : change.good ? 'text-ok' : 'text-bad'
  return (
    <div className="min-w-0 bg-surface p-4">
      <dt className="text-sm text-muted">{label}</dt>
      <dd className="mt-1">
        <span className="block text-2xl font-semibold">{value}</span>
        {detail && <span className="block text-sm text-muted">{detail}</span>}
        {change && (
          <span className="mt-1 block text-xs text-muted">
            <span className={`font-medium ${tone}`}>
              {change.text}
              {change.good !== null && (change.good ? ' (better)' : ' (worse)')}
            </span>{' '}
            {change.versus}
          </span>
        )}
      </dd>
    </div>
  )
}
