import { useEffect, useRef, type ReactNode } from 'react'
import { useLocation } from 'react-router'
import { GROUPS } from '../layout/menu'

/** A titled card, used for forms that open above a list. Its heading takes focus when it opens. */
export function Panel({ title, children }: { title: string; children: ReactNode }) {
  const heading = useRef<HTMLHeadingElement>(null)
  useEffect(() => {
    heading.current?.focus()
    heading.current?.scrollIntoView?.({ block: 'nearest' })
  }, [])
  return (
    <section className="panel" aria-label={title}>
      <h2 ref={heading} tabIndex={-1}>
        {title}
      </h2>
      {children}
    </section>
  )
}

/** The menu group a path belongs to (the longest matching item), e.g. /lithophane-sizes -> Lithophane. */
function groupOf(path: string): string | undefined {
  let best: { title: string; length: number } | undefined
  for (const g of GROUPS) {
    for (const item of g.items) {
      const hit = item.to === '/' ? path === '/' : path === item.to || path.startsWith(`${item.to}/`)
      if (hit && (!best || item.to.length > best.length)) best = { title: g.title, length: item.to.length }
    }
  }
  return best?.title
}

/** Page title with actions on the right, and the page's menu group above it as a small eyebrow. */
export function PageHeader({ title, eyebrow, children }: { title: string; eyebrow?: string; children?: ReactNode }) {
  const { pathname } = useLocation()
  const group = eyebrow ?? groupOf(pathname)
  return (
    <div className="page-header">
      <div className="page-title">
        {group && group !== title && <p className="eyebrow">{group}</p>}
        <h1>{title}</h1>
      </div>
      {children && <div className="page-actions">{children}</div>}
    </div>
  )
}
