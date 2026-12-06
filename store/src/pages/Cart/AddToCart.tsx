import { useState } from 'react'
import { useAccount } from '../../api/account'
import { addToCart, cartApi, type LocalLine } from '../../api/cart'
import { errorMessage } from '../../api/client'
import Link from '../../Link'

/** "Add to cart" (#339): into the account's cart, or this browser's when signed out; then a link to the cart. */
export default function AddToCart({ line, label = 'Add to cart', secondary = false }: {
  line: LocalLine
  label?: string
  secondary?: boolean
}) {
  const me = useAccount()
  const [state, setState] = useState<'idle' | 'busy' | 'added'>('idle')
  const [error, setError] = useState<unknown>(null)
  async function add() {
    setState('busy')
    setError(null)
    try {
      await addToCart(line, Boolean(me))
      setState('added')
    } catch (err) {
      setError(err)
      setState('idle')
    }
  }
  return (
    <div className="add-to-cart">
      {state === 'added' ? (
        <p role="status">Added to your cart. <Link href="/cart">Go to the cart</Link></p>
      ) : (
        <button type="button" className={secondary ? 'btn btn-secondary' : 'btn btn-primary'}
          disabled={state === 'busy'} onClick={() => void add()}>{label}</button>
      )}
      {error !== null && <p className="problem" role="alert">{errorMessage(error)}</p>}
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
