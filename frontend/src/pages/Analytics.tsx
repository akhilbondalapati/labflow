import { Instruments } from './analytics/Instruments'
import { OverTime } from './analytics/OverTime'
import { Turnaround } from './analytics/Turnaround'
import { Week } from './analytics/Week'

export function Analytics() {
  return (
    <>
      <OverTime />
      <Turnaround />
      <Week />
      <Instruments />
    </>
  )
}
