import { Link } from 'react-router'

export interface Tab {
  label: string
  /** the link target, e.g. "?status=printing" */
  to: string
  active: boolean
}

/** A row of filter links; the current one is marked with aria-current. */
export function Tabs({ label, tabs }: { label: string; tabs: Tab[] }) {
  return (
    <nav className="tabs" aria-label={label}>
      {tabs.map((t) => (
        <Link key={t.label} to={t.to} aria-current={t.active ? 'page' : undefined} className={t.active ? 'active' : undefined}>
          {t.label}
        </Link>
      ))}
    </nav>
  )
}
