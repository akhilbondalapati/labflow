import { QueryClient } from '@tanstack/react-query'

import { ApiError } from './client'

/** A refused question stays refused. Only an outage is worth a second attempt. */
function retry(failures: number, error: Error): boolean {
  const refused = error instanceof ApiError && error.status !== null && error.status < 500
  return failures < 1 && !refused
}

export function createQueryClient(): QueryClient {
  return new QueryClient({ defaultOptions: { queries: { retry, staleTime: 30_000 } } })
}
