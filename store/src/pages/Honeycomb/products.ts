import type { HoneycombStyle } from '../../navigate'

/** What each honeycomb product is called and how it is shown (#328; the old honeycomb app's style notes). */
export interface HoneycombProduct {
  style: HoneycombStyle
  name: string
  /** one line on its card */
  summary: string
  /** under the studio's heading */
  lede: string
  /** the checkout's product name */
  productName: string
  /** wall or desk, for the hint under the preview */
  where: string
  /** "How it is made", three short points */
  how: [string, string][]
}

export const PRODUCTS: Record<HoneycombStyle, HoneycombProduct> = {
  duo: {
    style: 'duo',
    name: 'Black & white',
    summary: 'A white honeycomb that turns black only where your face needs it: shadows, outline, eyes and glasses.',
    lede: 'Upload a photo and see it as a white honeycomb drawn in black where your face needs it. Printed in two '
      + 'colours, it reads clearly on any wall.',
    productName: 'Black & white honeycomb portrait',
    where: 'Shown on a white wall.',
    how: [
      ['Two colours', 'White and black filament in one piece: the black sits on the front, so your face reads clearly.'],
      ['Hangs on two nails', 'Hidden keyholes on the back. It sits a few millimetres off the wall for a soft shadow.'],
      ['One solid piece', 'Frame and honeycomb are printed together. Every cell is connected, so it is strong and light.'],
    ],
  },
  honeycomb: {
    style: 'honeycomb',
    name: 'Honeycomb (all black)',
    summary: 'All-black honeycomb, for the wall or with an optional desk stand. It looks its best with light behind it, '
      + 'like a window.',
    lede: 'Upload a photo and watch it turn into a black honeycomb lattice. Hang it, or add the desk stand that fits '
      + 'its frame: light from behind brings your face out.',
    productName: 'Honeycomb portrait (all black)',
    where: 'Shown on a white wall.',
    how: [
      ['One solid piece', 'Frame and honeycomb are printed as a single black part. Every cell is connected, so it is strong and light.'],
      ['Wall or desk', 'Hidden keyholes on the back for two nails, or an optional desk stand that holds it leaning back a little.'],
      ['Light is the white', 'No board or glass. The light parts of your face are the light shining through.'],
    ],
  },
  line: {
    style: 'line',
    name: 'Line art on honeycomb',
    summary: 'A bold black drawing of your photo on a white honeycomb mesh, printed in two colours.',
    lede: 'Upload a photo and see it drawn in bold black lines on a white honeycomb. Printed in two colours, for the wall.',
    productName: 'Line art honeycomb portrait',
    where: 'Shown on a white wall.',
    how: [
      ['Two colours', 'Black lines on a white honeycomb mesh, printed together in one piece.'],
      ['Hangs on two nails', 'Hidden keyholes on the back. It sits a few millimetres off the wall for a soft shadow.'],
      ['Your drawing', 'Adjust how many lines, how bold and how open the mesh is before you order.'],
    ],
  },
}
