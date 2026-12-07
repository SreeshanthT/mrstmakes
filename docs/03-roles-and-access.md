# Mr. ST Makes: roles and access

Nov 9, 2026 · Live version: https://claude.ai/artifact/KLNnoVnRxefBX7juVk8Qe6

Detail page for the [system architecture plan](01-system-architecture-plan.md). Role-based access, proposed to confirm.

## Approach

One user system for all staff. Each person gets a role, and each role has permissions for what it can see and change. Django has groups and permissions built in, so this fits the stack without extra tools.

## Roles are permissions

Access is decided by Django permissions, never by a role name. Every API action needs one permission (listed per endpoint in `06-api-design.md`), checked with `user.has_perm`. A role is a Django group holding a set of permissions, so the Owner can change a role, or make a new one, in Django admin (Groups → tick permissions) without a code change. A superuser has every permission. The admin panel shows its screens and buttons by the same permissions (`/me/` returns them). It opens for the production roles (batches, products and printers) and for the order roles (`sales.view_salesorder`); a user with only the order screens lands on Orders.

Permissions are Django's own `view_`, `add_` and `change_` for each model (nothing is ever deleted), plus these for actions that are not plain edits:

| Permission | Allows |
| --- | --- |
| `production.run_printbatch` | Start, finish and cancel a print batch; assign printers; start, finish, resolve and cancel print runs |
| `production.qc_printbatch` | Record QC (good and rejected counts, per run from P1.8) and close a batch |
| `inventory.adjust_partstocklot` | Scrap or adjust parts stock (P1.8) |
| `core.view_costs` | Every cost figure: batch costs and `/cost/`, run costs and run line `cost` / `unit_cost`, parts stock `unit_cost`, the waste report, lot `unit_cost`, order item `unit_cost`, printer cost and wear fields, spool `cost_per_kg` (it can still be entered when adding a spool), component `unit_cost` (P2.14), stock value, price suggestion |
| `inventory.adjust_stocklot` | Adjust a lot's count |
| `sales.confirm_salesorder`, `sales.cancel_salesorder`, `sales.ship_salesorder` | The order actions |
| `fulfilment.mark_return_shipment`, `fulfilment.restock_shipment` | Returns |
| `fulfilment.upload_lithophane`, `fulfilment.approve_lithophane`, `fulfilment.reject_lithophane` | Lithophane photo and preview, the customer's approval, reject after QC |

## Default roles

Set by the roles migration and by `manage.py create_roles` (which `--reset` puts back to these defaults; `apps/core/roles.py`). The Owner group always holds every permission.

| Role (group) | Default permissions |
| --- | --- |
| Owner | Everything, including the store price and the shop listing of a product (`catalog.price_product`, #338). The owner's own login is a superuser; the group is for a second owner login. The store home page's workshop cards (`store.*_storeshowcase`, P2.12) are the Owner's only by default |
| Production Manager | The production module only: view, add and change products and their parts (P1.8); view lithophane sizes (P2.2; the Owner adds and changes them); view printers; view, add and change spools; view and plan batches, `run_printbatch`, `qc_printbatch`; view stock and lots, and parts stock (P1.8); view lithophane units and `reject_lithophane`; view, add and change slicer profiles (P2.9); view, add and change honeycomb frame sizes (P2.10); view and change honeycomb units (status, rebuild; P2.10); view, add and change ready-made honeycomb designs (P2.12); view components, without their cost (P2.14; the Owner adds them and sets the cost). No orders, shipments, customers, channels, listings, settings, audit or costs |
| Packing | View products, orders, shipments, stock and lots, honeycomb frame sizes and honeycomb units; `ship_salesorder`, `mark_return_shipment`, `restock_shipment` |
| Support | View products, orders and shipments; view channels (for the order form); create orders, `confirm_salesorder`, `cancel_salesorder`, `record_payment_salesorder` (record a payment taken outside the app); view, add and change customers; `mark_return_shipment`; view lithophane units, `upload_lithophane`, `approve_lithophane`; view stock and lots |

## Managing users

The Owner adds and changes staff logins in the admin panel (Users), through `/users/` (docs/06). These need `auth.view_user`, `auth.add_user` and `auth.change_user`, which only the Owner role has by default. The rules, from `apps/core/users.py`:

- Each user has one role (group). Changing it replaces the user's groups.
- Superuser status is never given or removed through the panel, and only a superuser can change a superuser's login.
- Nobody can change their own role or deactivate themselves, and the last active superuser cannot be deactivated.
- Passwords must pass Django's checks: at least 10 characters, not only digits, not a common password, not too close to the username. They are never shown or written to the audit log.
- Deactivating a login, or setting a new password for someone else, signs that person out at once (their tokens are deleted).
- Users made in the panel are not `is_staff`, so they cannot open Django admin, which is for superusers only.
- Every change writes an audit row (`auth_user`).

## Rules

- Every login uses a token, so access can be revoked per person.
- An audit log records who did what and when, for batches, stock changes and order edits.
- Store customers (phase 2) are not staff and have no role. Since #337 they have **store accounts** (sign-in by an emailed code or a password, needed to order); an account is never a panel login, its cookie is read only by the account views and the order endpoint, and those views never read a staff token (docs/06, "Customer accounts"). An account sees only its own details, addresses and orders. Besides signed webhooks, the public store endpoints are the only exception to role checks: each sets an explicit public permission class, with per-IP throttling and a Cloudflare Turnstile check on quote and order creation (docs/06, "Public store API"). These endpoints never return other customers' data.
- New roles are added by combining permissions, not by changing code.
- Changes to a role's permissions, or to a user's roles, made in Django admin, and group changes made by `create_roles`, are written to the audit log (`auth_group`, `auth_user`).
- The Django admin (`/admin/`, superusers) is a back office only: catalog, channels and customers can be added and edited there (each save is audited, nothing is deleted); stock, batches, orders, shipments, lithophane units, listings, settings and the logs are view-only, so it can never bypass the stock services, the status actions or the audit log.

## Open questions

- [ ] Who besides the owner will use the system in the first months?
- [ ] Do staff logins need two-step verification?
- [ ] Should Support be able to edit shipping addresses, or only view?
