// Mirrors backend/app/schemas. Keep both sides in step.

export interface Health {
  status: 'ok'
  version: string
  environment: string
}

export interface Readiness {
  status: 'ready' | 'not_ready'
  database: { status: 'ok' | 'unavailable'; latency_ms: number | null }
}

export interface ErrorEnvelope {
  error: { code: string; message: string; request_id: string | null }
}
