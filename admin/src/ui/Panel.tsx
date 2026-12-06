import { useEffect, useRef, type ReactNode } from 'react'
import { useLocation } from 'react-router'
import { placeOf } from '../layout/menu'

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

/** Page title with actions on the right, and the page's menu group above it as a small eyebrow. */
export function PageHeader({ title, eyebrow, children }: { title: string; eyebrow?: string; children?: ReactNode }) {
  const { pathname } = useLocation()
  const group = eyebrow ?? placeOf(pathname)?.group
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
