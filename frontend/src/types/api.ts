// Names for the types generated from the API. Run `make types` after changing the API.

import type { components } from './schema'

type Schemas = components['schemas']

export type AnomalyItem = Schemas['AnomalyItem']
export type ErrorEnvelope = Schemas['ErrorResponse']
export type FilterOptions = Schemas['FilterOptions']
export type Forecasts = Schemas['Forecasts']
export type Health = Schemas['HealthResponse']
export type InstrumentItem = Schemas['InstrumentItem']
export type InstrumentUtilization = Schemas['InstrumentUtilization']
export type Overview = Schemas['Overview']
export type Readiness = Schemas['ReadinessResponse']
export type Severity = Schemas['Severity']
export type Throughput = Schemas['Throughput']
export type TurnaroundTimes = Schemas['TurnaroundTimes']
