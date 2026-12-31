// Names for the types generated from the API. Run `make types` after changing the API.

import type { components } from './schema'

type Schemas = components['schemas']

export type AnomalyDetail = Schemas['AnomalyDetail']
export type AnomalyItem = Schemas['AnomalyItem']
export type Benchmarks = Schemas['Benchmarks']
export type Category = Schemas['Category']
export type ErrorEnvelope = Schemas['ErrorResponse']
export type FilterOptions = Schemas['FilterOptions']
export type ForecastEvaluation = Schemas['ForecastEvaluation']
export type Forecasts = Schemas['Forecasts']
export type Health = Schemas['HealthResponse']
export type IngestionJob = Schemas['IngestionJob']
export type InstrumentItem = Schemas['InstrumentItem']
export type InstrumentUtilization = Schemas['InstrumentUtilization']
export type Overview = Schemas['Overview']
export type Readiness = Schemas['ReadinessResponse']
export type RunStatus = Schemas['RunStatus']
export type Severity = Schemas['Severity']
export type Throughput = Schemas['Throughput']
export type TurnaroundTimes = Schemas['TurnaroundTimes']
