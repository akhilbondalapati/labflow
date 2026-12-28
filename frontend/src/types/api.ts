// Names for the types generated from the API. Run `make types` after changing the API.

import type { components } from './schema'

type Schemas = components['schemas']

export type ErrorEnvelope = Schemas['ErrorResponse']
export type Health = Schemas['HealthResponse']
export type Readiness = Schemas['ReadinessResponse']
