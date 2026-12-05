import type { ReactNode } from 'react'
import { PageHeader } from '../ui/Panel'
import { useUser } from './AuthContext'
import { can, canUseProduction, type Perm } from './permissions'

/** A screen inside the panel that needs one more permission than the panel itself. */
export default function RequirePerm({
  perm,
  or,
  production = false,
  children,
}: {
  perm: Perm
  /** another permission that opens the screen too (a page with one tab per permission) */
  or?: Perm
  /** the screen also reads products and printers, so it needs the production screens as a whole */
  production?: boolean
  children: ReactNode
}) {
  const user = useUser()
  if ((can(user, perm) || (!!or && can(user, or))) && (!production || canUseProduction(user))) return <>{children}</>
  return (
    <section>
      <PageHeader title="No access" />
      <p>Your role cannot open this screen. Ask the Owner if you need it.</p>
    </section>
  )
}
