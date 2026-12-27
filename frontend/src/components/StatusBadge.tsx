export type Status = 'checking' | 'operational' | 'unavailable' | 'unknown'

const appearance: Record<Status, { label: string; text: string; dot: string }> = {
  checking: { label: 'Checking', text: 'text-muted', dot: 'bg-muted' },
  operational: { label: 'Operational', text: 'text-ok', dot: 'bg-ok' },
  unavailable: { label: 'Unavailable', text: 'text-bad', dot: 'bg-bad' },
  unknown: { label: 'Unknown', text: 'text-muted', dot: 'bg-muted' },
}

export function StatusBadge({ status }: { status: Status }) {
  const { label, text, dot } = appearance[status]
  return (
    // A live region, so a change of state is announced but the changing latency is not.
    <span role="status" className={`inline-flex items-center gap-2 text-sm font-medium ${text}`}>
      <span aria-hidden className={`size-2 rounded-full ${dot}`} />
      {label}
    </span>
  )
}
