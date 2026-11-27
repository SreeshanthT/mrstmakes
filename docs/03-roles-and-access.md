# Mr. ST Makes: roles and access

Nov 9, 2026 · Live version: https://claude.ai/artifact/KLNnoVnRxefBX7juVk8Qe6

Detail page for the [system architecture plan](01-system-architecture-plan.md). Role-based access, proposed to confirm.

## Approach

One user system for all staff. Each person gets a role, and each role has permissions for what it can see and change. Django has groups and permissions built in, so this fits the stack without extra tools.

## Roles are permissions

Access is decided by Django permissions, never by a role name. Every API action needs one permission (listed per endpoint in `06-api-design.md`), checked with `user.has_perm`. A role is a Django group holding a set of permissions, so the Owner can change a role, or make a new one, in Django admin (Groups → tick permissions) without a code change. A superuser has every permission. The admin panel shows its screens and buttons by the same permissions (`/me/` returns them).

Permissions are Django's own `view_`, `add_` and `change_` for each model (nothing is ever deleted), plus these for actions that are not plain edits:

| Permission | Allows |
| --- | --- |
| `production.run_printbatch` | Start, finish and cancel a print batch |
| `production.qc_printbatch` | Record QC (good and rejected counts) |
| `core.view_costs` | Every cost figure: batch costs and `/cost/`, lot `unit_cost`, printer cost and wear fields, spool `cost_per_kg` (it can still be entered when adding a spool), stock value, price suggestion |
| `inventory.adjust_stocklot` | Adjust a lot's count |
| `sales.confirm_salesorder`, `sales.cancel_salesorder`, `sales.ship_salesorder` | The order actions |
| `fulfilment.mark_return_shipment`, `fulfilment.restock_shipment` | Returns |
| `fulfilment.upload_lithophane`, `fulfilment.approve_lithophane`, `fulfilment.reject_lithophane` | Lithophane photo and preview, the customer's approval, reject after QC |

## Default roles

Set by the roles migration and by `manage.py create_roles` (which `--reset` puts back to these defaults; `apps/core/roles.py`). The Owner group always holds every permission.

| Role (group) | Default permissions |
| --- | --- |
| Owner | Everything. The owner's own login is a superuser; the group is for a second owner login |
| Production Manager | The production module only: view products and printers; view, add and change spools; view and plan batches, `run_printbatch`, `qc_printbatch`; view stock and lots; view lithophane units and `reject_lithophane`. No orders, shipments, customers, channels, listings, settings, audit or costs |
| Packing | View products, orders, shipments, stock and lots; `ship_salesorder`, `mark_return_shipment`, `restock_shipment` |
| Support | View products, orders and shipments; create orders, `confirm_salesorder`, `cancel_salesorder`; view, add and change customers; `mark_return_shipment`; view lithophane units, `upload_lithophane`, `approve_lithophane`; view stock and lots |

## Rules

- Every login uses a token, so access can be revoked per person.
- An audit log records who did what and when, for batches, stock changes and order edits.
- Customer logins are handled by the store platform and are kept completely separate from staff logins.
- New roles are added by combining permissions, not by changing code.
- Changes to a role's permissions, or to a user's roles, made in Django admin, and group changes made by `create_roles`, are written to the audit log (`auth_group`, `auth_user`).
- The Django admin (`/admin/`, superusers) is a back office only: catalog, channels and customers can be added and edited there (each save is audited, nothing is deleted); stock, batches, orders, shipments, lithophane units, listings, settings and the logs are view-only, so it can never bypass the stock services, the status actions or the audit log.

## Open questions

- [ ] Who besides the owner will use the system in the first months?
- [ ] Do staff logins need two-step verification?
- [ ] Should Support be able to edit shipping addresses, or only view?
