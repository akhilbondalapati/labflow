import { Link } from 'react-router'

import { PageTitle } from '../components/PageTitle'

export function NotFound() {
  return (
    <>
      <PageTitle title="Page not found">There is nothing at this address.</PageTitle>
      <Link to="/" className="button mt-4">
        Go to operations
      </Link>
    </>
  )
}
