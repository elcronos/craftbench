# doc-02 — API rate limits

Limits are applied per organisation, not per API key.

| Plan       | Sustained | Burst |
|------------|-----------|-------|
| Free       | 10 rps    | 30    |
| Growth     | 100 rps   | 300   |
| Enterprise | 1000 rps  | 3000  |

Exceeding the limit returns `429 Too Many Requests` with a `Retry-After` header.
Clients should back off exponentially with jitter. Burst capacity refills at the
sustained rate.

Read and write endpoints share one budget. The `/v1/batch` endpoint counts each
item in the payload as a separate request against the budget.
