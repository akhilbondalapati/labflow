import type { ErrorEnvelope } from '../types/api'

const TIMEOUT_MS = 10_000

export class ApiError extends Error {
  /** HTTP status, or null when no response arrived. */
  readonly status: number | null
  readonly requestId: string | null

  constructor(message: string, status: number | null, requestId: string | null = null) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.requestId = requestId
  }
}

function isErrorEnvelope(body: unknown): body is ErrorEnvelope {
  return (
    typeof body === 'object' &&
    body !== null &&
    'error' in body &&
    typeof body.error === 'object' &&
    body.error !== null &&
    'message' in body.error
  )
}

/**
 * GET a JSON resource. Statuses in `accept` count as answers rather than errors, for
 * endpoints such as /ready where 503 carries a meaningful body.
 */
export async function getJson<T>(
  path: string,
  { signal, accept = [] }: { signal?: AbortSignal; accept?: number[] } = {},
): Promise<T> {
  const timeout = AbortSignal.timeout(TIMEOUT_MS)
  let response: Response
  try {
    response = await fetch(path, {
      headers: { Accept: 'application/json' },
      signal: signal ? AbortSignal.any([signal, timeout]) : timeout,
    })
  } catch (cause) {
    if (signal?.aborted) throw cause
    throw new ApiError(
      timeout.aborted ? 'The API took too long to respond.' : 'The API could not be reached.',
      null,
    )
  }

  // A proxy in front of a stopped API answers with HTML, so the body may not be JSON.
  const body: unknown = await response.json().catch(() => null)
  if (isErrorEnvelope(body)) {
    throw new ApiError(body.error.message, response.status, body.error.request_id)
  }
  if (body === null || !(response.ok || accept.includes(response.status))) {
    throw new ApiError(`The API returned an unexpected response (${String(response.status)}).`, response.status)
  }
  return body as T
}
