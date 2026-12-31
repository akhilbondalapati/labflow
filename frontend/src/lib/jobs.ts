import type { IngestionJob, RunStatus } from '../types/api'

export function isActive({ status }: { status: RunStatus }): boolean {
  return status === 'pending' || status === 'running'
}

/** Follow a job closely while it runs. Otherwise notice new ones soon enough. */
export function pollJobs(jobs: { status: RunStatus }[]): number {
  return jobs.some(isActive) ? 1_000 : 10_000
}

const PATIENCE_MS = 15_000

/** A job that nobody works on. Usually the worker is not running. */
export function isStuck(jobs: IngestionJob[], now: number): boolean {
  return (
    !jobs.some((job) => job.status === 'running') &&
    jobs.some((job) => job.status === 'pending' && now - Date.parse(job.created_at) > PATIENCE_MS)
  )
}
