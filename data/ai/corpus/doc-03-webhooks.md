# doc-03 — Webhooks

Every webhook request carries an `X-Signature` header: an HMAC-SHA256 of the raw
request body, keyed with the endpoint's signing secret. Verify it against the raw
bytes — re-serialising the JSON changes the signature.

## Retries

A delivery is considered failed if the endpoint does not return a 2xx within 10
seconds. Failed deliveries are retried **4 times** with exponential backoff
(1 min, 5 min, 25 min, 2 h), giving **5 delivery attempts** in total. Every
attempt is written to the delivery log with its response status.

After the final attempt the endpoint is marked degraded, and after 24 consecutive
failed deliveries it is disabled and the org admins are notified.

## Rotating the signing secret

Rotating issues a new secret immediately and keeps the previous one valid for a
48-hour overlap window, so deployments can roll without dropping events. Requests
signed with a secret that is neither current nor within the overlap window are
rejected with `401`.
