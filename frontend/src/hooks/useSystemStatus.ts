import { useQuery } from '@tanstack/react-query'

import { getJson } from '../api/client'
import type { Health, Readiness } from '../types/api'

// Failed checks are not retried: the next poll is the retry, and a status page should
// show an outage at once.
const polling = { refetchInterval: 10_000, retry: false } as const

export function useSystemStatus() {
  const health = useQuery({
    queryKey: ['health'],
    queryFn: ({ signal }) => getJson<Health>('/health', { signal }),
    ...polling,
  })
  const readiness = useQuery({
    queryKey: ['ready'],
    queryFn: ({ signal }) => getJson<Readiness>('/ready', { signal, accept: [503] }),
    ...polling,
  })
  return { health, readiness }
}
