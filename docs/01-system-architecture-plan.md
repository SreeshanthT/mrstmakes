# Mr. ST Makes: system architecture plan

Nov 8, 2026 (updated Nov 9, 2026) · Live version: https://claude.ai/artifact/NHVhzyGjcE9GFQcHK8NBi4

## Goal and recommendation

Build one small custom "Ops core" for print batches and stock, and buy everything else (payments, shipping, marketplace connectors). The phase-2 store is our own build too (see below). No ready-made tool tracks print batches, filament and lithophane orders, so that part is ours; the rest is commodity and already solved.

- **Build:** Ops core in Django (your stack): print batches, filament spools, stock lots, orders view, lithophane request pipeline, one dashboard, stock sync to every channel.
- **Build in phase 2:** our own store, lithophanes first: photo upload, live 3D preview, a price from a real slice, and payment (decided Nov 30, 2026; see "Store: two options").
- **Buy or rent:** payment gateway (Razorpay), shipping aggregator, automation tool (n8n or Zapier), WhatsApp Business.
- **Add later:** AI chatbot first, call assistant last.
- **Check before selling kids' toys:** India's toy safety order needs a BIS licence and ISI mark (see Compliance). It can change what we launch first.

## Architecture overview

```mermaid
flowchart TD
  W["Own store (phase 2)<br/>lithophane preview and checkout"] <--> OPS
  OPS <--> WK["Worker (Celery)<br/>slicer: OrcaSlicer CLI"]
  OPS <--> PAY["Razorpay<br/>payments"]
  A["Amazon India<br/>Selling Partner API"] <--> OPS
  F["Flipkart<br/>Seller API"] <--> OPS
  subgraph OPS["Ops core (built by us): the single source of truth"]
    direction LR
    I["Inventory<br/>spools, batches, stock lots"]
    O["Orders<br/>all channels, one queue"]
    S["Shipments<br/>labels, status, returns"]
    L["Lithophane<br/>photo requests and approvals"]
    D["Dashboard<br/>stock, sales, reorder alerts"]
  end
  OPS <--> SA["Shipping aggregator<br/>Shiprocket or Shipway"]
  OPS <--> AU["Automation<br/>n8n workflows and alerts"]
  OPS <--> BOT["AI chatbot<br/>website and WhatsApp"]
  SA --> C["Couriers<br/>tracking link to customer"]
```

Sales channels and tools only talk to the Ops core, so stock and orders are never held in two places.

## Data model

Everything hangs off one chain: filament spool, print batch, stock lot, order, shipment. Each box we ship can be traced back to its batch number.

| Entity | Key fields | Why it exists |
| --- | --- | --- |
| Product and SKU | name, category, variant (colour, size), price, STL file, weight, print time | One catalogue feeds every channel |
| Filament spool | brand, material, colour, grams left, cost | Cost per unit and reorder alerts |
| Print batch | batch no. (e.g. MSM-20261128-01), SKU, target qty, complete products, the printers assigned, and its print runs (printer, start and end, spools used, part counts, QC result) | Traceability and real unit cost |
| Stock lot | batch, SKU, qty on hand, qty reserved, location | Available stock = on hand minus reserved |
| Channel listing | channel, SKU, channel ID (ASIN etc.), price, qty pushed | Stock sync per channel |
| Order | channel, order ID, customer, items, payment, status | One orders list across website and marketplaces |
| Shipment | order, carrier, AWB, label, status events, RTO flag | Tracking and returns |
| Custom request (lithophane) | photo, size, preview, customer approval, status | Made-to-order flow, not stock |
| Customer | name, phone, address, consent for photo storage | Support and repeat orders |

## Batch and inventory flow

Stock only exists after a batch passes QC, and a sale reserves stock before it ships.

1. **Plan batch:** pick SKU and target quantity; the system issues the batch number. Then assign printers to it, with their spools; each print on them is a run of the batch.
2. **Print:** log start, end and grams used per spool.
3. **QC:** count good and rejected units. Only good units become stock.
4. **Create lot:** stock lot is added, and the batch number goes on the box label.
5. **Sell:** an order reserves units (oldest lot first), so available stock drops at once on every channel.
6. **Pack and ship:** reservation turns into a deduction when the label is created.
7. **Return or RTO:** the unit goes back to stock only after a quick inspection.
8. **Reorder signal:** when available stock falls below a set level, the dashboard suggests "print N more".

Lithophane and other made-to-order items skip steps 1 to 4: the order itself creates a print job.

## Production, tracking and printers

Production and inventory are two parts of the same system. Production covers planning a batch, printing and QC; only units that pass QC move into inventory. Printing and rejected items therefore never mix with sellable stock, and filament and printer time are costed in production, which gives a real cost per unit.

**Tracking level (decided):**

- **Lithophane and other custom orders:** tracked per unit. Each gets its own ID and a status from photo approval through to delivery.
- **Everything else:** tracked per batch. A batch records the batch number and how many were made, passed and sold. If a batch has a problem, the orders show who received units from it.

**Print status, manual first (decided):** two buttons, "print started" and "print finished", plus the QC count typed in by hand. The QC count stays manual even if status is automated later. From P1.8 connected printers record their own print runs (start, end, filament, the parts on the plate), and a batch of one product can be printed in many runs on several printers (`04-user-flows.md`); QC stays with people.

**Several printers (designed in from the start):** each printer is its own record with a name, model, serial number and status (free, busy or in maintenance). Every print run links to the printer that made it, and a batch can use several printers (batches before P1.8 had one printer, carried in the number as `P` + its id). The dashboard then shows which printer is free, and the reject rate per printer shows if one machine makes worse prints. Today there is one Bambu Lab A1; more are expected.

**Print time and electricity cost (decided):** with a start and end time on every print run, the system gets the print duration. Duration times the printer's average wattage gives units of electricity used, and times the tariff's rate for those hours gives rupees. The run's cost is shared over the pieces it printed, and a product's cost is the sum of its pieces, which gives a real cost per unit.

- Each printer record holds an average wattage. The electricity rate is a time-of-day tariff in settings (from P1.8): slots such as KSEB's normal, peak and off-peak hours, each with its rate, and a date from which it applies, so a print is charged by the hours it ran in each slot and a rate change never rewrites old prints.
- This is an estimate, because power draw changes between heating and printing. For a firmer figure, measure one or two prints with a plug-in energy meter and use that average.

**Cost per unit and selling price (decided):** the system adds filament cost and electricity cost to get the print cost per unit, and you set a profit percentage on top to get a suggested selling price. Print cost alone under-prices a product, so the full cost should also count:

- Printer wear and replacement parts.
- Rejected prints, which are paid for but never sold.
- Packing material and shipping.
- Marketplace commission, which differs on Amazon and Flipkart, so price may need to vary by channel.
- GST.
- Your own time.

Each of these becomes a setting or a per-product field, so the suggested price stays easy to adjust. Printer wear is charged per print hour like electricity: each printer holds its price, spare-parts budget, resale value and expected life in hours, and `(price + parts - resale) / life hours` times the run's print time goes into the run cost.

**Future scope: automatic print status.** The A1 can report status over the network (MQTT), which would record print start and end by itself. It needs the printer's IP address, access code and serial number. Bambu Lab restricted print-control commands in newer firmware, but we only read status. Check Bambu Lab's current documentation before building this, since firmware rules change. Other brands were not checked.

## Order, shipping and tracking

Use a shipping aggregator instead of signing with couriers one by one. It gives one panel for labels, pickups, tracking and failed-delivery follow-ups across many couriers. [Shiprocket](https://www.shiprocket.in/knowledgebase/importing-orders-from-sales-channels/) pulls orders from connected channels (Shopify, Amazon and others) automatically every 30 minutes, and [Shipway](https://capp.shipway.com) advertises similar multichannel order handling with automatic follow-ups on undelivered orders.

1. Customer orders on the website (or a marketplace).
2. Ops core receives the order, reserves stock and creates the shipment through the aggregator.
3. Label prints, we pack with the batch label, courier picks up.
4. Tracking updates arrive and are copied to the order status and sent to the customer by WhatsApp or email.
5. Delivered: order closes. Failed delivery: follow up with the buyer. Returned to origin: inspect, then restock.

To verify before choosing an aggregator: price per kg slab, COD fees and when COD money is paid out, weight-dispute handling, and pickup from your pin code. Run 3 to 5 test shipments on two aggregators and compare.

## Marketplaces: Amazon, Flipkart and the website

The Ops core is the single source of truth for stock; every channel only receives numbers from it. Small print runs oversell easily, so push available stock minus a small buffer to marketplaces.

| Channel | How it connects | Notes |
| --- | --- | --- |
| Own website | Store (phase 2: Shopify or our own build) sending orders to the Ops core | Phase 2 channel; you control price and customer data |
| Amazon India | Selling Partner API (orders, inventory, feeds), or a multichannel tool | Orders-list calls are tightly rate limited ([about 1 call per minute](https://developers.apideck.com/apis/ecommerce/amazon-seller-central/connection)), so plan for polling and queues |
| Flipkart | Flipkart Seller API, or a multichannel tool | Treated as its own integration; budget separate effort |
| Multichannel tools | [Unicommerce](https://support.unicommerce.com/index.php/knowledge-base/integration-with-amazon-india-api/) can pull catalogue and orders and push inventory for Amazon India; [Base.com](https://base.com/en-IN/blog/?p=20512) describes a similar setup for Shopify, Amazon and Flipkart | Pay-per-month alternative to writing connectors yourself |

Suggested order: marketplaces are the first channels (phase 1) and the own store comes in phase 2. Amazon and Flipkart both have API limits, so to start either rent a multichannel tool or enter marketplace orders into the Ops core by hand, and write the connectors later based on order volume. Both marketplaces probably require GST registration; confirm the current rules.

## Automation, AI chatbot and call assistant

Automation runs on one workflow tool (n8n self-hosted is the cheapest to keep; Zapier or Make are easier to start). It only moves events between the Ops core, the store, the shipping aggregator and WhatsApp.

| Trigger | Automatic action |
| --- | --- |
| New order | Reserve stock, create shipment, send order confirmation |
| Label created or picked up | Send tracking link to customer |
| Failed delivery | Message buyer, alert you |
| Stock below reorder level | Add "print N more" task to the dashboard |
| Batch fails QC | Hold stock lot, notify you |
| Lithophane photo received | Check resolution, send preview request, wait for approval |
| Delivered | Ask for review after a few days |

**AI chatbot (phase 2):** website and WhatsApp bot built on the Claude API. It answers product, pricing and shipping questions, shows live order status from the Ops core, collects lithophane photos, and hands over to you for anything it cannot settle (refunds, complaints).

**Call assistant (phase 4):** add only when call volume justifies it. Needs a telephony provider with Indian numbers, Malayalam and English speech support, and the same order lookup the chatbot uses.

## Compliance for India

The biggest risk is toy safety law: under the Toys (Quality Control) Order, 2020, [toys for children aged 14 or younger must meet the listed Indian Standards and carry the ISI mark](https://www.services.bis.gov.in/php/BIS_2.0/BISBlog/toys-quality-control-order/). A Lok Sabha reply says that [no person may manufacture, sell or store for sale such toys without the ISI mark, and violations are punishable by fine or imprisonment](https://eparlib.nic.in/bitstream/123456789/2972272/1/AU2896.pdf). BIS certification involves lab testing and a factory inspection ([summary](https://www.ascgroup.in/bis-certification-for-toys/)).

What this means for us:

- The brain-development toys category (our main one) probably falls under this order. Get a clear answer from BIS or a BIS consultant before the first sale, including cost and time for a small home unit.
- Desk decor, gadgets and lithophanes are not children's toys, but their wording and marketing must not present them as toys for children.
- Do not sell kids' toys "for now, quietly" on marketplaces: they check, and the penalty is real.

**What a BIS licence involves (researched, not settled):**

- The official order says listed toys must meet the Indian Standard and carry the Standard Mark under a BIS licence; goods made only for export are outside it.
- Cost figures on consultant websites disagree widely: one says about 25,000 rupees to over 2.5 lakh; another says application and annual licence fees are about 1,000 rupees each, but the licence is per premises and per standard and needs an in-house test lab costing 5 to 15 lakh; a third says 6 to 20 lakh in year one for electric toys. Consultants sell this service, so do not rely on these numbers.
- Testing for non-electric toys is quoted at 3 to 4 weeks on one site. Total time for the whole process was not confirmed.

**Questions to put to BIS directly:**

- Can a small home 3D-printing unit get a licence?
- Is an own test lab compulsory?
- Which standard applies to 3D-printed toys?

Until that is answered, the safe start is desk decor, gadgets and lithophanes.

Other items to confirm with a CA or advisor (this is not legal advice):

- GST registration and invoicing, which marketplaces normally require.
- Packaged-goods labelling (Legal Metrology): name, quantity, price, maker address.
- Trademark filing in the classes already identified (28, 20, 9).
- Customer photos for lithophanes are personal data: keep them private, ask for consent, delete after the order, and check duties under India's Digital Personal Data Protection Act, 2023. Web quotes that are never paid are deleted with every file made from the photo when they expire (7 days), by a nightly job; paid ones follow the order's photo rule (docs/05).

## Roadmap

```mermaid
flowchart LR
  G{{"Gate: BIS answer before any kids toy is sold"}} --> P1
  P1["1. Core and sell<br/>Ops core, Amazon and Flipkart,<br/>lithophane orders by WhatsApp,<br/>shipping aggregator"] --> P2["2. Own store<br/>own build, lithophanes first:<br/>3D preview, sliced price,<br/>Razorpay"]
  P2 --> P3["3. Automate<br/>n8n workflows<br/>AI chatbot with live order status<br/>on WhatsApp and store"]
  P3 --> P4["4. Call assistant<br/>Only when call volume justifies it"]
```

Each phase is usable on its own, so selling can start after phase 1. Phases are equal in the picture, not to scale; no dates are set yet.

## Related documents

This plan stays at high level. Detail lives in separate documents:

- [Tech stack](02-tech-stack.md): modular monolith in Django, with the supporting tools.
- [Roles and access](03-roles-and-access.md): staff roles, permissions and audit log.
- [User flows](04-user-flows.md): step-by-step diagrams for customer, lithophane, staff and marketplace orders.
- [Database design](05-database-design.md): tables, stock ledger, cost snapshot and constraints for PostgreSQL.
- [API design](06-api-design.md): endpoints, key actions, webhooks and backend code layout. The first backend skeleton is in `backend/`.

## Open decisions

- [x] Store platform: **our own build** (decided Nov 30, 2026). Lithophanes come first: the customer uploads a photo, sees a live 3D preview, gets a price from a real slice and pays with Razorpay. Shopify has no preview-and-approve step for this. Reasons are below.
- [ ] BIS route for kids' toys: apply for the licence, or launch with decor, gadgets and lithophanes first? Ask BIS before deciding (questions are listed under Compliance).
- [ ] Is a GSTIN already registered, and is the business a proprietorship or a company? Amazon and Flipkart will probably need it in phase 1, so confirm the current rules.
- [ ] Where do we ship from, and when do we expect the second printer?
- [ ] Lithophane offer: sizes, price, turnaround, and how the customer pays for a WhatsApp order (for example a UPI payment link; not checked yet). Preview approval happens on WhatsApp in phase 1.
- [ ] Hosting for the Ops core: AWS (you already use it) or a simple VPS. The phase-2 store adds a slicer worker that needs up to about 3 GB of RAM per slice (slicer/README.md).
- [ ] WhatsApp Business: the app first, or the official API from the start?
- [ ] Monthly budget for tools in phase 1.

## Store: two options (decided Nov 30, 2026: B, own build)

**Decision:** option B. The store starts with lithophanes, where an own build is clearly better:

- the live 3D preview (with a "light on" view) replaces the WhatsApp preview step;
- the price comes from a real slice of the customer's model (print hours and filament), priced with the same cost rules as the batches;
- a paid order lands in the Ops core with its lithophane unit already approved.

Flat panels only in the first version. Sizes and ready-made designs are data that staff manage in the admin panel. A general product list and cart for the other categories come later in phase 2. Details: [tech stack](02-tech-stack.md), [user flows](04-user-flows.md), [API design](06-api-design.md).

| Option | Good | Costs |
| --- | --- | --- |
| A: Shopify first, own store later | Fast start; payments and GST invoices are included; can notify the Ops core of each order | Monthly rent and per-sale payment fees (India prices not checked); design limits; photo upload works (an upload field on the product page, or an app, with the photo arriving as an order property), but we found no built-in preview-and-approve step, so approval needs email, WhatsApp or the Ops core; app monthly fees not checked |
| B: own store from the start | Orders land directly in the Ops core; stock stays in one place; lithophane upload, preview and approval are easier to build | We build payments through a gateway (never store card details), GST invoices, refunds, order emails and shipping charges; first sales come later |

Switching from A to B later is small work because the Ops core stays separate and the store only sends orders and receives stock numbers. Changes at that point: the order webhook, moving products and photos, and customer accounts. Customer passwords cannot be moved, so customers set new ones (Shopify's current rules not checked).
