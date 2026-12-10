# Mr. ST Makes: user flows

Nov 9, 2026 · Live version (with drawn diagrams): https://claude.ai/artifact/C78LnTetAeymkTvbJvK24i

Detail page for the [system architecture plan](01-system-architecture-plan.md). It shows what each kind of user does, step by step. In phase 1 orders come from Amazon, Flipkart and WhatsApp (lithophane); the own store comes in phase 2 as our own build, starting with lithophanes (decided Nov 30, 2026).

The diagrams below use Mermaid, which GitHub and VS Code (with a Mermaid extension) render.

## Customer order

From phase 2: a website customer picks a product, pays, and follows the order by message until delivery. Stock is reserved when the order is received.

```mermaid
flowchart LR
  A["Browse products<br/>website store"] --> B["Checkout<br/>payment gateway"]
  B --> C["Order received<br/>stock reserved"]
  C --> D["Shipment created<br/>label via aggregator"]
  D --> E["Pack and ship<br/>batch label in box"]
  E --> F["Tracking updates<br/>WhatsApp or email"]
  F --> G["Delivered<br/>order closes"]
  G --> H["Review request<br/>after a few days"]
```

Failed delivery: we message the buyer. Returned to origin: inspect, then restock.

## Lithophane order

In phase 1 a custom photo order runs on WhatsApp: the photo and size come by chat, we send a preview, and nothing is printed until the customer says OK and pays. A photo upload form in the own store can come later.

```mermaid
flowchart LR
  A["Photo on WhatsApp<br/>ask consent in chat"] --> B["Check photo<br/>resolution check"]
  B --> C["Send preview<br/>back on WhatsApp"]
  C --> D{{"Customer says OK<br/>then pays"}}
  D --> E["Order in Ops core<br/>print job follows"]
  E --> F["Pack and ship<br/>label via aggregator"]
  F --> G["Tracking updates<br/>WhatsApp or email"]
  G --> H["Delivered<br/>photo then deleted"]
```

Made to order: no stock lot is involved, and each lithophane is tracked per unit.

## Store pages (#301)

The store's top bar is **Home · Your photo · Shop designs · Shop · Cart · Sign in** (**Account** once signed in):

| Path | Page |
|---|---|
| `/` | Home: what the workshop makes, **Trending** (the designs the Owner put on the home page, both kinds, `GET /store/home/`), the two made-from-your-photo products, **More from the workshop** (the Owner's cards: custom printables, lines coming soon), and how it works |
| `/photo/lithophane`, `/photo/honeycomb` | **Your photo**, one tab per product, each tab its own link (`/photo` opens lithophane; the old `/honeycomb` moves to `/photo/honeycomb`) |
| `/photo/honeycomb/duo`, `/photo/honeycomb/honeycomb`, `/photo/honeycomb/line` | (#328) The studio of each honeycomb product: Black & white, Honeycomb (all black; an optional desk stand, #340, #341), Line art. `/photo/honeycomb` lists the three |
| `/designs/lithophane`, `/designs/honeycomb` | **Shop designs**, the same tabs (`/designs` opens lithophane). `/designs/lithophane?d=<id>` opens one lithophane design; `/designs/honeycomb/<id>` one honeycomb design: pick a frame, Order (priced at once, no upload), then checkout. `/designs/honeycomb?style=duo|honeycomb|line` lists one honeycomb product's designs, with a chip per product (#329); each product's studio links there | **In stock (#361, #362):** a ready-made design printed ahead in the chosen frame (honeycomb) or size (lithophane) goes to the cart and ships from stock, with nothing more said; out of stock it is ordered as before, and the page says *Out of stock: printed to order, ships within N days* (the `design_print_days` setting).
| `/orders/<token>`, `/privacy` | Order status, privacy and terms |
| `/shop`, `/shop/<sku>` | (#338) **The shop**: our stocked products, ready to ship, with category chips; a product's page has its photos, description, specs, price (GST included) and whether it is in stock. **Add to cart** when in stock, **Save to wishlist** when signed in (#339) |
| (studio, design page) | (#340) While the frame's desk stand is in stock, **Goes well with: desk stand** under the price; ticked, the preview shows it and **Add the piece and the desk stand to the cart** replaces the single checkout |
| `/cart` | (#339) The cart: every line priced and checked again (a changed price, "only N left", a quote expired), quantities, remove, the total, then one checkout for everything (sign in first; saved addresses). Signed out, the browser keeps the lines and they move into the account at sign-in. A priced quote's page also has **Add to cart instead** next to its own checkout |
| `/account` | (#337) Signed out: sign in by an emailed code (which makes the account) or a password. Signed in: the orders (status, items, tracking), the wishlist (#339), the address book, name and phone, set or change the password, sign out |

Pages change without a reload, so Back works and every page can be shared as a link; a link to the page already open starts it afresh. When an order is under way in the tab (a lithophane, a honeycomb portrait or a ready-made honeycomb design), the home page offers **Continue**. A ready-made honeycomb design ordered and then taken off sale can still be paid from its page.

## Web lithophane order

From phase 2 the customer can order on the website instead. The WhatsApp flow above stays for customers who prefer it.

```mermaid
flowchart LR
  A["Pick a size<br/>flat panel"] --> B["Upload and crop photo<br/>consent checkbox"]
  B --> C["Live 3D preview<br/>light on and off"]
  C --> D["Instant estimate<br/>price in about a second"]
  D --> E["Final quote<br/>server slices the model"]
  E --> F["Checkout<br/>Razorpay"]
  F --> G["Paid order in Ops core<br/>unit already approved"]
  G --> H["Print, QC, ship<br/>as any lithophane unit"]
  H --> I["Delivered<br/>photo deleted after<br/>the return window"]
```

- **Instant estimate:** the browser builds the model and sends its volume, height and image detail; the server turns them into grams and minutes by fitted settings (docs/05 "Lithophane estimate", within about 8 % of a real slice) and prices them. The **final quote** comes from a real slice, usually within a minute, and holds for 7 days. If it is lower than the estimate or at most 10 % above it, it is accepted as it is; otherwise the customer accepts the new price before paying. The slice runs on the slicer worker: it builds the model from the uploaded (already cropped) photo with the customer's brightness and contrast at 0.4 mm per pixel, slices it and prices the real grams and minutes; a passing error (storage, worker) is tried once more, while a bad photo, a model the slicer refuses or times out on, or a missing setting fails at once; a failed quote keeps the reason for staff, and the Owner is alerted.
- **Checkout:** the customer gives name, mobile, email and address and agrees to the photo use; the order is created with the quote's price (GST and add-on included, no shipping fee). In offline mode the button reads "Place order", the customer lands on the order page ("Order received. We'll message you on WhatsApp to collect payment", with WhatsApp and Instagram links) and gets an "order received" email; in online mode Razorpay Checkout opens. The customer's link to the order is its random `public_token`, never the order number.
- **Payment, offline mode** (`store_payment_mode` `offline`, the default until Razorpay is set up): the order is placed unpaid; staff collect the money on WhatsApp or Instagram (UPI, bank, cash) and press **Record payment** on the order, which confirms it exactly as an online payment would. An offline order still unpaid after `store_offline_unpaid_days` (default 7) is cancelled.
- **Payment, online mode:** Razorpay's signed webhook marks the order paid and confirms it, and the customer gets a confirmation email (order number, size, amount, estimated dispatch, the order status link and the photo-deletion notice; from #363, in this email and the offline *order received* one, each line says what it is: *in stock*, or *printed to order* for a ready-made design printed to order (a piece from the customer's own photo says nothing); the order ships as one parcel, so one sentence says when: an order of own-photo pieces keeps the turnaround sentence, an all-stock order *ships soon, from stock*, any other *ships together, within N days* (the longest wait: `design_print_days`, or the turnaround in working days when a photo piece is in it); sent by the worker, retried 3 times, then the Owner is alerted); a payment that does not fit (wrong amount, paid twice, paid after the unpaid cancel, confirm refused) is kept on record and the Owner is alerted.
- **Unpaid orders:** a website order still unpaid 24 hours after it was placed is cancelled at 04:00 IST. Its photo and sliced file are kept 3 more days (a late payment can still be made into an order by staff), then the quote purge deletes them. The same happens to a website order staff cancel by hand before any unit exists, unpaid or refunded.
- The customer approved the 3D preview at checkout, so once paid the unit is created `approved`, with its own copy of the photo and preview, the size and the customer's settings: it skips the WhatsApp preview step and can go straight onto a plate. The sliced file is kept for the printer, and is deleted with the photo when the return window ends.
- A ready-made design works the same way, without the photo upload.
- **Setting up ready-made designs (admin panel, Store → Ready-made designs):** one tab per product line. Lithophane: New design (name, description), then artwork, Slice at every size, own prices, On sale. Honeycomb (#299): New design (name, description, orientation), then artwork; it is prepared and priced in every frame by itself (the page follows it); **Tune** (#368) sets its product and the studio's settings with a live 2D or 3D preview, and saving them prices it again; then own prices per frame, Re-price, On sale. On either, a design on sale can be shown on the store home page (Trending) with a position. Staff who see lithophane products and may change them, or who see honeycomb designs, get the menu item; each tab needs its own permission.
- A quote that never becomes a paid order is deleted with its photo and sliced file when it expires (7 days). Photos of paid orders follow the lithophane retention rule (deleted after the return window, docs/05).

## Customer accounts (#337)

Designing and pricing a piece stay open to everyone; **placing an order needs a store account**. At checkout a signed-out customer signs in first, right there:

1. **By code:** they type their email; the store emails a 6-digit code (10 minutes, 5 tries); typing it signs them in. The first time, this makes the account, and earlier website orders placed with that email show in it.
2. **By password:** once they set one in their account page. A forgotten password: sign in by code, then set a new one (no old password needed then).

Signed in, the checkout offers their saved addresses (the default one filled in) or a new one, which is saved for next time; the email is the account's. Their orders, with status and tracking, are on `/account`.

## Web honeycomb order (P2.10)

Customers reach it from the website's "Honeycomb wall art" card (category 06), which links to the store.

The store page `/photo/honeycomb` (the old `/honeycomb` still works and moves there) shows the three honeycomb products (#328) as cards, each with its mark, a line about it and its lowest "from" price (`options?style=`; "Coming soon" when it has no frame on offer). A visitor with a priced piece in progress gets a link back to its product. Each card opens that product's studio, `/photo/honeycomb/{duo|honeycomb|line}`, which lists only that product's frames and draws only its style:
1. The customer ticks consent and chooses a portrait. Turnstile runs, then the photo is sent straight to storage and submitted.
2. The honeycomb worker (the `honeycomb` service) cuts the person out. The page polls until the prepared photo is there.
3. The customer picks a shape, size and orientation and adjusts the picture: detail, brightness and contrast (and, for black & white, the dark areas; for line art, the lines, their weight and the mesh), zoom and position. Dragging the picture moves the face. The live preview draws the same cells the print will have (`web-shared/honeycomb/cells.ts`, kept equal to the engine by parity tests: cells, line art, and black & white's colour map); every piece is shown on a white wall; with the desk stand ticked, the preview draws it under the piece (#340). A piece priced as another product opens on that product's page. A photo prepared before line art (no ink) cannot be drawn in two colours: the page asks for it again (`manage.py upgrade_honeycomb_prepared`, run once on the honeycomb worker, gives the open quotes' old photos their ink).
4. An instant price follows each change (debounced).
5. "Get the final price" builds and slices the real parts (a minute or two). A price more than 10 % above the estimate needs the customer's yes. Any change afterwards asks for a new final price.
6. Order: the shop's checkout (the same form and payment mode as lithophanes) places the order `H<quote id>`. Once paid, on Razorpay or recorded by staff, the order is confirmed and a honeycomb unit is made with its print files ready.

A photo that cannot be prepared, or a price that cannot be worked out, shows a plain message, and the customer can try again.

- **Line art (#310):** in card 2 the customer can pick **Style: Line art**: black ink lines and frame over a white honeycomb, printed in two colours. It has its own sliders and its own "from" price; the order and checkout are the same.

## Staff: batch to shipment

A batch is one product's production run toward a target quantity. Staff plan it, assign printers to it, and every print on those printers becomes a **print run** of the batch, with its own times, filament, cost and part counts. Each run is QC'd; when enough good parts exist, the batch is closed and the complete products become stock. Picking, packing and shipping then run against that stock.

```mermaid
flowchart LR
  subgraph Production
    A["Plan batch<br/>product, target qty"] --> B["Assign printers<br/>and their spools"]
    B --> C["Print runs<br/>from the printer or by hand"]
    C --> D{{"QC per run<br/>good, rejected per part"}}
    D --> E["Close batch<br/>products to stock,<br/>leftover parts to parts stock"]
  end
  subgraph Inventory and shipping
    F["Pick and pack<br/>oldest lot first"] --> G["Create label<br/>stock is deducted"]
    G --> H["Courier pickup<br/>tracking starts"]
    H --> I["Return or RTO<br/>inspect, then restock"]
  end
  E --> F
```

### Products and parts

A product can be made of parts, each with how many go into one product. For example Dino is Head × 1, Body × 1, Tail × 1 and Leg × 4. A part also has the weight of one piece, used to share a run's cost between its parts. A product without parts is printed as a whole: it counts as one part, qty 1. Lithophanes (tracked per unit) have no parts. The Production Manager creates products and sets their parts.

### Plan, assign, print

1. **Plan.** The batch gets a product and a target quantity, and a number like `MSM-20261128-01`. No printer is chosen yet.
2. **Assign.** Before printing, a printer is assigned to the batch ("A1-01 now prints for MSM-20261128-01"), with the spool that feeds each filament number of the sliced job. A printer works for one batch at a time; a batch can have several printers at once. Assigning the printer to another batch moves it. A closed or cancelled batch has no printers, and a printer that is made inactive leaves its batch.
3. **Print runs.** Every print on an assigned printer is a run of that batch. On a connected printer the run is recorded by itself (next section). On a printer without a connection, or when the bridge is down, the run is started (on a printer assigned to the batch) and finished by hand with the same figures: end time, finished or failed, grams per spool, and how many pieces of each part came off the plate.
4. **QC per run.** People count the good and rejected pieces of each part on the run. A failed or stopped run is all rejected. QC moves no stock.
5. **Summary.** The batch shows, per part: needed (qty per product × target), printed, good, rejected, still to print, and good pieces already in parts stock. Complete products = the lowest of `good pieces ÷ qty per product` over the parts. Example, target 20: Head 22, Body 20, Tail 18, Leg 76 good gives 18 complete Dinos (Tail is short), with Tail 2 and Leg 4 still to print.
6. **Close.** When no run is printing, waiting for review or waiting for QC, the batch is closed (a lithophane batch closes with its unit QC instead). A batch can be cancelled only before anything was printed on it; after that it is closed, so what was printed is counted. Parts stock of the same product can fill a shortfall (on by default). The complete products become one stock lot. The good parts left over go to parts stock, at their own cost, for the next batch of that product. The batch is then `closed`.

The rule stays: only pieces that pass QC reach stock, products and parts alike.

Honeycomb pieces go the same way as lithophanes (#372): a batch of a honeycomb product holds `built` pieces of confirmed orders, chosen on the plan screen; its first run starts them printing, and the unit QC marks each `done` or sends it back to `built` for another plate. While a piece is on an open batch it is started and finished there, not on the piece's own page.

Lithophanes print through runs too. Their QC stays per unit: the units QC (each unit `qc_done` or `rejected`) also finishes the runs and closes the batch, and no stock lot is ever created. Rejected units count as waste. When units were printed in several runs, a failed or stopped run is all rejected, and the units judged are kept on the finished runs, newest first, so the per-printer reject rate charges those printers.

### Batches for orders (#373)

A confirmed order's made-to-order units reach the printers through batches, by themselves or by hand, as the Owner sets in Settings → Printing ("Batches for made-to-order items", `production_batch_mode`):

- **Automatic** (the default): as soon as a unit can be printed, it goes on a planned batch of its order line, one batch per line; the line's next units join that batch while nothing is printed on it, otherwise they get a new one. That happens:
  - when the order is confirmed (all its units that can be printed: on a paid website order its lithophanes are approved and its honeycomb pieces built already);
  - when a lithophane preview is approved, or a honeycomb piece is built (only that unit, so a unit staff took out stays out);
  - when the unit QC rejects a unit (the reprint goes on a new plate; the closed batch keeps its QC counts and waste).

  The system plans them (the audit log shows no user). Units of an inactive product are left for a person. If the batch is refused for another reason, the order line's audit log says why (`auto_batch: skipped`) and the units wait for a person; the order is confirmed all the same. A honeycomb piece on a planned batch can still be rebuilt until its plate starts printing.
- **Manual**: nothing is planned by itself.

Either way staff can plan by hand. On the order page each unit shows its batch or "Not in a batch". With the plan permission there is also:
- **Plan a batch for N waiting**, which opens New batch with the product chosen and those units ticked.
- **Add to a batch**, onto a planned batch of the same product with nothing printed yet, or a new one.
- **Take out**, for a unit on a planned batch. The last unit cannot be taken out: cancel the batch instead.

Cancelling an order takes its units off the planned batches that have printed nothing yet (a batch left empty is cancelled). An order with a unit on a batch that has started printing still cannot be cancelled.

New batch also lists every waiting unit of a product. Changing the setting affects only what happens next; batches already planned stay. The batch is then assigned a printer and printed as above.

### Cost and waste

- Each run is priced when it ends: filament from the spools, electricity from the time-of-day tariff, and printer wear per hour.
- The run's cost is shared between its part lines by part weight × pieces printed (by piece count when no weights are set), so every piece has a cost. A part's cost in the batch is the average over its good pieces from all runs.
- A complete product costs the sum of the parts it uses: this batch's pieces at their cost, and pieces from parts stock at the cost they came in with. Leftover parts go to parts stock at the same cost.
- **Waste** is the cost of what is never sold: rejected pieces, skipped objects and failed or stopped runs (the whole run, counted once), shown on the batch; plus parts scrapped from parts stock (with a reason), which the waste report shows on the day they are scrapped. The waste report gives it per product and part for any period, also as a share of the print cost.
- The suggested price still pays for waste: it adds the batch's waste per complete product (docs/05).

### Batches follow the printer

When an assigned printer is connected through the printer bridge (docs/02), its reports record the runs:

1. **Run start.** A new job seen preparing or printing on an assigned printer becomes a run of that batch, started at the report's time, with the assignment's spools and the tariff and wear rate in force. If a run started by hand is already printing on that printer, the job is linked to it instead (its start moves to the report), so a print is never counted twice. A job that was already running when the printer was assigned, or whose run was ended or cancelled by hand, is not recorded again; the same file printed again after it ended is a new run. If the printer reports another job while a run prints, that run is ended as stopped at its last report. A run waiting for a person (step 5) is off the printer, so the next print is recorded as usual. A start the rules refuse (a closed batch, unapproved lithophanes) records nothing and leaves a line in the audit log.
2. **Plate contents.** The bridge reads the plate's objects from the sliced file. Each object is one piece. Pieces the printer skips ("skip object") are counted as skipped.
3. **Run end.** When the job finishes, fails, or is stopped on the printer (it goes idle), the run ends with the report's figures:
   - the end time is the report time, and the hours are start to end;
   - the filament is the slicer's grams per filament number times the share printed (100 % when finished, else the last progress), taken from the matching spools.
4. **Object names to parts.** Each object name is matched to a part of the batch's product:
   - a remembered name (alias);
   - the part name itself (`Leg`);
   - a name ending in `_Leg` or `-Leg` (`DINO-01_Leg`).

   Case, surrounding spaces and file extensions (`.stl`, `.step`, `.stp`, `.3mf`, `.obj`) are ignored. Each rule is tried on the name as written first, then without copy suffixes (`_2`, `-2`, ` (2)`), so a part called `Leg-1` matches `Leg-1.stl` and `Leg_3` is a Leg. When several part names end the object name, the longest wins (`DINO-01_Back-Leg` is Back-Leg, not Leg). Parts that are no longer active, and their aliases, match nothing; a product whose parts are all inactive needs a part activated before its runs can be resolved. A product without parts takes every object. A remembered name is saved as written (without its extension). Later copies match it through its base name, unless two remembered names with the same base mean different parts (Bambu Studio's `Part_1`, `Part_2`); then each copy needs its own pick.
5. **Needs review.** The run waits for a person when:
   - a name matches no part, or a multi-part plate has no objects;
   - the figures cannot be used: no estimate, nothing used, a filament number without a spool, or a spool with too little left.

   The run's lines are built from the plate either way: one line per matched part (pieces and skipped pieces), and one line per unknown name. The run waits in `needs_review` with the unknown names listed (`printer_report.unknown_objects`), or with `pending_reason` `no_objects` when the plate is unknown (a lithophane batch then counts its units instead). The person picks the part for each unknown name once, and it is remembered for the next run, or confirms the figures with the finish form; the printer's grams, when it gave them, are kept, and lines already resolved stay when the form sends none.
6. **No assignment, no run.** A printer that is not assigned to a batch prints without being recorded.

Printers without a connection use the manual start and finish forms.

### Dashboard: orders in production (#374)

The dashboard's **Orders in production** card (for anyone who sees batches) lists the confirmed and in-production orders with a made-to-order item, oldest first (up to 20, with the total):
- each order shows its number and its customer (a link to the order, for those who see orders; Production sees the number only) and how many days since it was placed;
- next to it are its print batches, each a link with its product, how many of the order's units are on it and its status. A planned batch with no printer assigned is flagged "no printer", so it is not forgotten;
- "N not in a batch" counts the units ready for a plate that are on no open batch: never planned, or rejected and waiting for a reprint; it links to the order page, which plans them (see "Batches for orders"). "N being prepared" counts the units not ready yet: a lithophane waiting for its photo or the customer's OK, a honeycomb piece waiting for its build.

### Dashboard: sales and stock (#354)

The dashboard opens with **Sales and stock** for the last 7, 30 or 90 days (a picker; kept in the link). Tiles give today's sales, the period's revenue and orders with the change against the period before, how many stocked products are out, and for the Owner the gross margin. A column chart shows revenue per day (hover a day for its orders; "Show as a table" lists every day), bars show sales by channel and by kind, and lists name the top products, what is out of stock or was never stocked (each with **Plan a batch**), what is in stock but not selling, and what waits: online payments, offline payments to collect, orders to confirm and made-to-order units. Only orders that went ahead count as sales: not new, cancelled or returned. Each role sees the parts its permissions allow.

### Audit log (#353)

**Admin → Audit log** is the Owner's record of who changed what and when: newest first, filtered by table, row, action, user and dates (IST days). Each entry shows the changed fields before and after; long values fold and open formatted. A lot's ledger, an order and a customer link to their own history. System jobs show as "system". Nothing here can be edited.

### Customers (#352)

**Sales → Customers** lists everyone who ordered or was added by staff: phone, email, whether they have a store account (never which one, nor its codes or password), how many orders and the last one, with a search and tabs (all, with a store account, inactive). A customer opens their contact details, address and orders. Support and the Owner can edit a customer with no orders yet; a customer with orders keeps its details, since its orders were placed with them, so only **Active** changes (inactive: no new order can be placed for them), and new contact details or a new address are a new customer. The order page links to its customer.

### Ship, track and take back (#351)

A `ready` order shows **Ship** in the panel: the packed parcel's weight (g) and length, width and height (cm). Shipping books the label with the courier, takes the stocked lines out of stock and opens the shipment. A courier that does not answer leaves the order `ready`; try again. **Sales → Shipments** lists every parcel by status (label booked, picked up, in transit, delivered, RTO, lost) with a search by AWB or order number. A shipment shows its label download, tracking and lines. When a parcel comes back (refused delivery or a customer return), **Mark returned** makes the order `returned`; after inspection, **Restock** puts the good units back into the lots they shipped from (up to what shipped and is not back yet), with what the inspection found. Damaged units are left out and stay off the shelf.

### Stock and its ledger (#350)

The panel's **Inventory → Stock** lists every stocked product: on hand, reserved, available against its reorder level (low ones marked), and for the Owner the value at cost. A product opens its lots (batch, location, counts, cost each for the Owner), and a lot opens its **ledger**: every movement in order (from batch, reserved, released, shipped, returned, adjusted) with on hand after it, the order, the reason and who did it. A count that does not match the shelf is corrected with **Adjust count** (a signed number and a reason; never below what is reserved), which is kept in the ledger and the audit log. The **Parts** tab lists the leftover parts of every product, with Scrap and Adjust.

### Packing a mixed order (#341)

A website order may mix lines made for it (a lithophane, a honeycomb piece) with lines sold from stock (a shop product, the desk stand). The order page lists every line with **Packing**: *From stock* (reserved at checkout, picked from its lot) or *Made to order* (its unit). The order is **ready** once every stocked line is reserved and every made unit is done; shipping it takes the stocked lines out of stock (`ship_out`) and costs the made ones, as for any order.

## Marketplace order

Amazon and Flipkart orders enter the same Ops core, so the stock count is shared with the website.

```mermaid
flowchart LR
  A["Order placed<br/>Amazon or Flipkart"] --> B["Ops core imports<br/>API polling"]
  B --> C{{"Reserve stock<br/>oldest lot first"}}
  C --> D["Update channels<br/>stock minus buffer"]
  D --> E["Create label<br/>reserve to deduction"]
  E --> F["Pack and ship<br/>batch label in box"]
  F --> G["Tracking<br/>copied to order"]
  G --> H["Close or return<br/>RTO inspected first"]
```
