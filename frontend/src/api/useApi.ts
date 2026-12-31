import {
  type InfiniteData,
  keepPreviousData,
  useInfiniteQuery,
  useQuery,
  type UseQueryResult,
} from '@tanstack/react-query'

import type { paths } from '../types/schema'
import { type ApiError, getJson } from './client'

type AnyPath = keyof paths
/** Endpoints with and without an ID in their path. */
type ItemPath = Extract<AnyPath, `${string}{${string}`>
type Path = Exclude<AnyPath, ItemPath>

export type Answer<P extends AnyPath> = paths[P]['get'] extends {
  responses: { 200: { content: { 'application/json': infer Body } } }
}
  ? Body
  : never

type Query<P extends AnyPath> = paths[P]['get'] extends { parameters: { query?: infer Q } } ? Q : never

/** The parameters an endpoint knows, or an empty object if it knows none. */
export type Params<P extends AnyPath> = [NonNullable<Query<P>>] extends [never]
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

const itemUrl = (path: string, id: string) => path.replace(/\{\w+\}/, encodeURIComponent(id))

const MINUTE = 60_000
/** How long to wait before asking again, which can depend on the last answer. */
type Every<T> = (data: T | undefined) => number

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
    refetchInterval: MINUTE,
  })
}

/** Ask for one thing by its ID. Another ID is another thing, so its predecessor is not shown. */
export function useItem<P extends ItemPath>(
  path: P,
  id: string,
  every: Every<Answer<P>> = () => MINUTE,
): UseQueryResult<Answer<P>, ApiError> {
  return useQuery<Answer<P>, ApiError>({
    queryKey: [path, id],
    queryFn: ({ signal }) => getJson<Answer<P>>(itemUrl(path, id), { signal }),
    refetchInterval: ({ state }) => every(state.data),
  })
}

interface Page {
  items: unknown[]
  next_after: number | null
}
type PagedPath = { [P in AnyPath]: Answer<P> extends Page ? P : never }[AnyPath]
/** The first page, with the items of all pages that were loaded. */
type Pages<P extends PagedPath> = Answer<P>

/** Ask for a list that comes in pages. `loadMore` adds the next one. */
export function usePages<P extends PagedPath>(
  path: P,
  params: Omit<Params<P>, 'after'>,
  { id = '', every = () => MINUTE }: { id?: string; every?: Every<Pages<P>> } = {},
) {
  const join = ({ pages }: InfiniteData<Page>) => {
    const [first] = pages
    return { ...first, items: pages.flatMap((page) => page.items) } as unknown as Pages<P>
  }
  const query = useInfiniteQuery({
    queryKey: [path, id, params],
    queryFn: ({ signal, pageParam }) =>
      getJson<Page>(urlOf(itemUrl(path, id), { ...params, after: pageParam }), { signal }),
    initialPageParam: null as number | null,
    getNextPageParam: (last) => last.next_after,
    select: join,
    placeholderData: keepPreviousData,
    refetchInterval: ({ state }) => every(state.data && join(state.data)),
  })
  return {
    query,
    more: {
      available: query.hasNextPage,
      loading: query.isFetchingNextPage,
      load: () => void query.fetchNextPage(),
    },
  }
}
