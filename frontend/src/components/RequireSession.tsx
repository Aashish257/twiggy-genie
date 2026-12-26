import { Navigate, Outlet, useLocation } from 'react-router'
import { useSession } from '../session/session'

/** Shows the pages inside only to users who are logged in, and brings others back later. */
export default function RequireSession() {
  const { session } = useSession()
  const { pathname } = useLocation()
  if (!session) return <Navigate to="/login" replace state={{ from: pathname }} />
  return <Outlet />
}
