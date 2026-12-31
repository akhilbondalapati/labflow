import type { RunStatus } from '../types/api'

const LOOK: Record<RunStatus, { label: string; icon: string; tone: string }> = {
  pending: { label: 'Waiting', icon: '○', tone: 'text-muted' },
  running: { label: 'Running', icon: '◐', tone: 'text-accent' },
  succeeded: { label: 'Finished', icon: '✓', tone: 'text-ok' },
  failed: { label: 'Failed', icon: '✕', tone: 'text-bad' },
}

export function JobStatus({ status }: { status: RunStatus }) {
  const { label, icon, tone } = LOOK[status]
  return (
    <span className={`font-medium whitespace-nowrap ${tone}`}>
      <span aria-hidden>{icon}</span> {label}
    </span>
  )
}
