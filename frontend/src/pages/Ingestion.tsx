import { PageTitle } from '../components/PageTitle'
import { Jobs } from './ingestion/Jobs'
import { Quality } from './ingestion/Quality'
import { Upload } from './ingestion/Upload'

export function Ingestion() {
  return (
    <div className="space-y-5">
      <PageTitle title="Ingestion">
        Files become records here. Nothing is dropped silently: every row is accepted, rejected with a
        reason, or counted as a duplicate.
      </PageTitle>
      <Upload />
      <Jobs />
      <Quality />
    </div>
  )
}
