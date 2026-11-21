# Mr. ST Makes: roles and access

Nov 9, 2026 · Live version: https://claude.ai/artifact/KLNnoVnRxefBX7juVk8Qe6

Detail page for the [system architecture plan](01-system-architecture-plan.md). Role-based access, proposed to confirm.

## Approach

One user system for all staff. Each person gets a role, and each role has permissions for what it can see and change. Django has groups and permissions built in, so this fits the stack without extra tools.

## Roles

| Role | Can see and change |
| --- | --- |
| Owner | Everything, including users, costs and settings |
| Production | Batches, printers, spools, QC counts |
| Packing | Orders and shipments |
| Support | View orders only |

## Rules

- Every login uses a token, so access can be revoked per person.
- An audit log records who did what and when, for batches, stock changes and order edits.
- Customer logins are handled by the store platform and are kept completely separate from staff logins.
- New roles are added by combining permissions, not by changing code.
- The Django admin (`/admin/`, superusers) is a back office only: catalog, channels and customers can be added and edited there (each save is audited, nothing is deleted); stock, batches, orders, shipments, lithophane units, listings, settings and the logs are view-only, so it can never bypass the stock services, the status actions or the audit log.

## Open questions

- [ ] Who besides the owner will use the system in the first months?
- [ ] Do staff logins need two-step verification?
- [ ] Should Support be able to edit shipping addresses, or only view?
