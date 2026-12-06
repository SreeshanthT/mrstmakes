import { useState } from 'react'
import { useAccount } from '../../api/account'
import { addToCart, cartApi, type LocalLine, type StandOffer } from '../../api/cart'
import { errorMessage } from '../../api/client'
import { formatPrice } from '../../format'
import Link from '../../Link'

/** "Add to cart" (#339): into the account's cart, or this browser's when signed out; then a link to the cart.
 * Several lines go in together (a honeycomb piece and its desk stand, #340). */
export default function AddToCart({ lines, label = 'Add to cart', secondary = false, added = false, onAdded }: {
  lines: LocalLine[]
  label?: string
  secondary?: boolean
  /** already added (kept by the page, so it is not added twice) */
  added?: boolean
  onAdded?: () => void
}) {
  const me = useAccount()
  const [state, setState] = useState<'idle' | 'busy' | 'added'>('idle')
  const [error, setError] = useState<unknown>(null)
  const [partly, setPartly] = useState(0)
  async function add() {
    setState('busy')
    setError(null)
    let done = 0
    try {
      for (const line of lines.slice(partly)) {
        await addToCart(line, Boolean(me))
        done += 1
      }
      setState('added')
      onAdded?.()
    } catch (err) {
      setPartly(partly + done)  // the lines already in are not added again on a retry
      setError(err)
      setState('idle')
    }
  }
  return (
    <div className="add-to-cart">
      {state === 'added' || added ? (
        <p role="status">Added to your cart. <Link href="/cart">Go to the cart</Link></p>
      ) : (
        <button type="button" className={secondary ? 'btn btn-secondary' : 'btn btn-primary'}
          disabled={state === 'busy'} onClick={() => void add()}>{label}</button>
      )}
      {error !== null && (
        <p className="problem" role="alert">
          {partly > 0 && lines.length > 1 ? `The first ${partly === 1 ? 'item is' : `${partly} items are`} in your cart; the rest could not be added: ` : ''}
          {errorMessage(error)}
        </p>
      )}
    </div>
  )
}

/** "Goes well with: desk stand" (#340): ticking it adds the stand to the order (through the cart). */
export function StandCard({ offer, checked, onChange }: { offer: StandOffer; checked: boolean; onChange: (on: boolean) => void }) {
  return (
    <div className="stand-card" role="group" aria-label="Goes well with">
      {offer.image_url && <img src={offer.image_url} alt="" />}
      <div>
        <p className="eyebrow">Goes well with</p>
        <label>
          <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} />{' '}
          Add the desk stand: <strong>{formatPrice(offer.price)}</strong>
        </label>
        <p className="muted">{offer.name}. Stands the piece on a desk or shelf, where light from behind brings it out.</p>
      </div>
    </div>
  )
}

/** "Save for later" (#339): into the signed-in customer's wishlist. */
export function WishButton({ item }: { item: { product: string } | { honeycomb_design: number } }) {
  const me = useAccount()
  const [done, setDone] = useState(false)
  const [error, setError] = useState<unknown>(null)
  if (!me) return null
  return (
    <div className="wish">
      {done ? <p role="status">Saved to your wishlist (in <Link href="/account">your account</Link>).</p> : (
        <button type="button" className="link-button" onClick={() => {
          setError(null)
          cartApi.wish(item).then(() => setDone(true)).catch(setError)
        }}>♡ Save to wishlist</button>
      )}
      {error !== null && <p className="problem" role="alert">{errorMessage(error)}</p>}
    </div>
  )
}
