# doc-01 — Data retention

Product event logs are retained for **90 days** on every plan. They are used for
usage analytics and are never exposed through the public API.

Webhook delivery logs are retained per plan:

| Plan       | Webhook delivery log retention |
|------------|--------------------------------|
| Free       | 7 days                         |
| Growth     | 30 days                        |
| Enterprise | 90 days                        |

Once a delivery log passes its retention window it is **permanently deleted** —
it is not archived, anonymised, or moved to cold storage, and it cannot be
recovered by support. Deletion runs nightly, so a record may persist up to one
extra calendar day past its window.

Audit logs (admin actions, permission changes) are retained for 12 months on
Enterprise and 90 days elsewhere, independently of the webhook settings above.
