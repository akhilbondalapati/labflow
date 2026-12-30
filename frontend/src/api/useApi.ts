import { keepPreviousData, useQuery, type UseQueryResult } from '@tanstack/react-query'

import type { paths } from '../types/schema'
import { type ApiError, getJson } from './client'

/** Endpoints without an ID in their path. */
type Path = {
  [P in keyof paths]: P extends `${string}{${string}` ? never : P
}[keyof paths]

export type Answer<P extends Path> = paths[P]['get'] extends {
  responses: { 200: { content: { 'application/json': infer Body } } }
}
  ? Body
  : never

type Query<P extends Path> = paths[P]['get'] extends { parameters: { query?: infer Q } } ? Q : never

/** The parameters an endpoint knows, or an empty object if it knows none. */
export type Params<P extends Path> = [NonNullable<Query<P>>] extends [never]
  ? Record<string, never>
  : NonNullable<Query<P>>

export function urlOf(path: string, params: object = {}): string {
  const query = new URLSearchParams()
  for (const [name, value] of Object.entries(params)) {
    if (value !== undefined && value !== null) query.set(name, String(value))
  }
  const text = query.toString()
  return text ? `${path}?${text}` : path
}

/**
 * Ask the API, and ask again every minute, because results keep arriving. While a changed
 * question is loading, the previous answer stays. Without params, nothing is asked.
 */
export function useApi<P extends Path>(
  path: P,
  params: Params<P> | null,
): UseQueryResult<Answer<P>, ApiError> {
  return useQuery<Answer<P>, ApiError>({
    queryKey: [path, params],
    queryFn: ({ signal }) => getJson<Answer<P>>(urlOf(path, params ?? {}), { signal }),
    enabled: params !== null,
    placeholderData: keepPreviousData,
    refetchInterval: 60_000,
  })
}
