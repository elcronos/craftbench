# doc-05 — Regions and data residency

Organisations are pinned to one of three storage regions at creation:
`us-east`, `eu-west` or `ap-southeast`. Customer content — records, attachments,
webhook payloads — never leaves its region.

Operational metadata (organisation id, plan, billing state) is replicated to
`us-east` for billing regardless of the storage region.

Region cannot be changed after creation. Moving requires exporting and recreating
the organisation; support cannot migrate one in place.
