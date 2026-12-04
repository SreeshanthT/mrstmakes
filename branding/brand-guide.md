# Mr. ST Makes: brand guide

**Tagline:** Print. Play. Decor.
**What we make:** 3D-printed toys, desk-decor toys and gadgets (Kerala, India).
**Look:** strictly black and white, premium, flat (borders instead of shadows).

## Colour palette

| Token | Light | Dark | Use |
| --- | --- | --- | --- |
| surface-100 | #FFFFFF | #000000 | Page background |
| surface-200 | #F4F4F4 | #111111 | Alternate sections, cards |
| surface-300 | #E8E8E8 | #1C1C1C | Hover, input fills |
| line | #CCCCCC | #333333 | 1px borders, dividers (not text) |
| ink-100 | #000000 | #FFFFFF | Headings, logo, primary text |
| ink-200 | #333333 | #CCCCCC | Body text |
| muted | #555555 | #A0A0A0 | Tagline, captions |
| disabled | #A0A0A0 | #555555 | Disabled controls only, never text |
| surface-inverse | #000000 | #FFFFFF | Footer, hero band, primary button |
| ink-inverse | #FFFFFF | #000000 | Text on surface-inverse |
| error | #B00020 | #FF6B6B | Form errors only |
| success | #1B6E3A | #5CCF8A | Form success only |

Text pairs (ink-100, ink-200, muted on surface-100) all pass 4.5:1 contrast in both themes.

## Typography

- Serif (wordmark, headlines, product names): Playfair Display, 600-700. Google Fonts.
- Sans (body, buttons, labels): Inter, 400-600. Google Fonts.
- Sizes: display 64/68, h1 44/50, h2 30/38, h3 22/30, body 16/26, small 14/22.
- Buttons and nav: 13px, 600, uppercase, 2px letter-spacing.
- Eyebrow/tagline style: 11px, uppercase, 4px letter-spacing.

## Components

- Primary button: background surface-inverse, text ink-inverse, radius 4px.
- Secondary button: 1px ink-100 border, transparent fill.
- Cards: surface-200, 1px line border, radius 4px, 24px padding.
- Focus ring: 2px, offset 2px, colour focus.
- Section spacing: 64px desktop, 48px mobile.

## Premium UI (admin panel and store)

Still black and white, made warmer and deeper: `premium.css` (imported after `colors.css`).

- Surfaces: paper `#FFFFFF` for cards and inputs on a warm canvas `#F7F6F3`; `#F1EFEA` for raised neutral areas (the honeycomb wall, table heads). Borders `#E7E4DE`. Ink `#111111`, secondary text `#6B6964`.
- Depth: rounded cards (10/14/20 px) with a very soft shadow; a stronger shadow only for drawers and pop-overs.
- Status colours only in badges and alerts: ok `#1B6E3A`, warning `#8A5A00`, error `#B00020`, info `#2F4A6B`, each on its own light tint.
- Admin: a black sidebar with the white logo and the menu grouped by tool (Overview, Sales, Production, Inventory, Printers, Lithophane, Honeycomb portrait, Reports, Admin); on a phone it slides in as a drawer.
- Fonts stay Playfair Display (titles, wordmark) and Inter (everything else).

## Logo

Layered serif wordmark MR. ST MAKES with a generic 3D-printer toolhead on a rail printing the last S, tagline beneath. Black logo on white, white logo on black. Keep clear space equal to the height of the letter M. Do not recolour, outline or stretch. Use the "ST" monogram for very small sizes.

## Files in this folder

- `mr-st-makes-logo-*`: main logo (SVG, PNG on solid background, transparent PNG)
- `mr-st-makes-avatar-*`: profile pictures (oneline, fullname, ST monogram; black and white)
- `mr-st-makes-youtube-banner-*`, `mr-st-makes-facebook-cover-*`: channel and page covers
- `colors.css`, `colors.json`: tokens for the website

## To do

- Register mrstmakes.com, claim @mrstmakes on Instagram, YouTube, Etsy.
- Run IP India trademark search (Class 28, 20, 9) before filing.
