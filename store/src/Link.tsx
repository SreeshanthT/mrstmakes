import type { AnchorHTMLAttributes, MouseEvent } from 'react'
import { goTo } from './navigate'

/** A link inside the store: a page change without a reload (Back still works). A new-tab click is left alone. */
export default function Link({ href, onClick, ...rest }: AnchorHTMLAttributes<HTMLAnchorElement> & { href: string }) {
  function click(e: MouseEvent<HTMLAnchorElement>) {
    onClick?.(e)
    if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return
    e.preventDefault()
    goTo(href)
  }
  return <a href={href} onClick={click} {...rest} />
}
