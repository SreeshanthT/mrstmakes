/** Privacy and terms for lithophane orders (docs/05 retention; DPDP Act 2023). Plain words, no legalese. */
export default function Privacy() {
  return (
    <article className="prose" aria-label="Privacy and terms">
      <h1>Privacy and terms</h1>

      <h2>Your photo</h2>
      <p>
        We use your photo only to make your lithophane. It is stored privately: only our staff can open it, and
        only while your order needs it.
      </p>
      <ul>
        <li>A quote you do not order is deleted, with every file made from it, 7 days after you made it.</li>
        <li>An order not paid within about a day is cancelled, and its photo is deleted 3 days later.</li>
        <li>A paid order that is cancelled before we make it has its photo deleted straight away.</li>
        <li>
          For an order we deliver, the photo, its preview and the 3D model made from it are deleted once the
          return window after delivery has passed (a few days). If a parcel cannot be delivered, they are deleted
          the same time after it comes back.
        </li>
      </ul>
      <p>We never use your photo for anything else, never show it to anyone else, and never sell it.</p>

      <h2>Your details</h2>
      <p>
        Your name, phone, email and address are used to make and deliver your order and to tell you about it. The
        courier gets what it needs to deliver.
      </p>

      <h2>Payment</h2>
      <p>
        Payments are handled by Razorpay. Your card, UPI or bank details go to Razorpay, never to us. The price
        you see is the price you pay, with shipping within India included.
      </p>

      <h2>Your order</h2>
      <p>
        Each lithophane is made to order from your photo. If it arrives damaged, or not as shown in the preview,
        tell us within the return window after delivery and we will sort it out with you.
      </p>

      <h2>Questions</h2>
      <p>Reply to your order email, or message us on WhatsApp.</p>

      <a className="btn btn-secondary" href="/">Back to the shop</a>
    </article>
  )
}
