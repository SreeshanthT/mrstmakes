# Mr. ST Makes: user flows

Nov 9, 2026 · Live version (with drawn diagrams): https://claude.ai/artifact/C78LnTetAeymkTvbJvK24i

Detail page for the [system architecture plan](01-system-architecture-plan.md). It shows what each kind of user does, step by step. In phase 1 orders come from Amazon, Flipkart and WhatsApp (lithophane); the own store comes in phase 2 and is not decided yet (Shopify or our own build).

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

## Staff: batch to shipment

Staff plan and print a batch, count what passes QC, then pick, pack and ship against that stock.

```mermaid
flowchart LR
  subgraph Production
    A["Plan batch<br/>SKU, qty, printer"] --> B["Print<br/>start and end buttons"]
    B --> C{{"QC<br/>count good, rejected"}}
    C --> D["Create lot<br/>batch no. on label"]
  end
  subgraph Inventory and shipping
    E["Pick and pack<br/>oldest lot first"] --> F["Create label<br/>stock is deducted"]
    F --> G["Courier pickup<br/>tracking starts"]
    G --> H["Return or RTO<br/>inspect, then restock"]
  end
  D --> E
```

### Batches follow the printer

When the batch's printer is connected through the printer bridge (docs/02), the printer's own report moves the batch along:

1. **Start.** The Production Manager presses Start and says which spool feeds each filament number of the sliced job. A single-colour print needs just one spool.
2. **Link.** The first job the printer reports as preparing or printing becomes the batch's job, and the batch's start time moves to that report. The real start counts, not the button.
3. **End.** When that job finishes, fails, or is stopped on the printer (it goes idle), the batch is finished from the printer's figures:
   - the end time is the report time;
   - the hours are start to end (so electricity and wear follow);
   - the filament is the slicer's grams per filament number, times the share printed (100 % when finished, else the last progress), taken from the matching spools.
4. **Waiting for a person.** When the figures cannot be used, the batch stays printing and the panel shows the figures to confirm with the usual Finish form. This happens when there is no estimate, nothing was used, a filament number has no spool, or a spool has too little filament left.
5. **QC stays with people.** Only the good units counted at QC become stock. A failed print is QC'd as all rejected, and nothing reaches inventory.

Printers without a connection, or a bridge that is down, use the Finish form as before.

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
