# DBZ – Delivered by Zay — Backend API

FastAPI + PostgreSQL backend for the DBZ logistics platform. JWT auth with
server-enforced roles, shipment/tracking with **payment-gated activation**,
Paystack payments with server-side verification and signed webhooks, and a
full admin API for the dashboard.

## Stack

Python 3.13 · FastAPI · SQLAlchemy 2.0 · Alembic · Pydantic v2 ·
python-jose (JWT HS256) · bcrypt · psycopg 3 (PostgreSQL) · Paystack ·
Docker Compose

## Quick start (local, no Docker)

```bash
cd backend
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt

cp .env.example .env                                # fill in real values
alembic upgrade head                                # create/migrate the schema
python scripts/create_admin.py admin@example.com 'YourStrongPassword'

uvicorn app.main:app --host 0.0.0.0 --port 8000     # docs: http://localhost:8000/api/docs
```

> Development without PostgreSQL: leave `DATABASE_URL` as the SQLite fallback
> (`sqlite:///./d3z_dev.db`) — tables are auto-created on startup.

## Quick start (Docker Compose)

```bash
cd backend
cp .env.example .env        # set SECRET_KEY, JWT_SECRET_KEY, POSTGRES_PASSWORD…

docker compose up -d --build
# migrations run automatically on boot; then create the first admin:
docker compose exec backend python scripts/create_admin.py admin@example.com 'YourStrongPassword'
```

| Service   | Inside network     | Host port |
|-----------|--------------------|-----------|
| backend   | `backend:8000`     | **8000**  |
| postgres  | `db:5432`          | **5700**  |

- Data persists in the named volume `dbz_pgdata` (restarts never wipe it).
- The backend **waits for database health** (`pg_isready`) before starting.
- Inside Docker the backend connects via the service hostname `db` — never
  localhost. Do NOT expose port 5432 publicly in production.

## Environment variables (all server-side — never in the frontend)

See `.env.example`. The critical ones:

| Variable | Purpose |
|---|---|
| `DATABASE_URL` | `postgresql+psycopg://…` (Supabase pooler or Docker `db`) |
| `SECRET_KEY`, `JWT_SECRET_KEY` | long random strings — rotate per environment |
| `CORS_ORIGINS` | comma-separated frontend origins |
| `FRONTEND_URL` | Paystack checkout redirect base |
| `PAYSTACK_SECRET_KEY` | **server only** — sk_test_… first, live only after testing |
| `PAYMENTS_ENABLED` | `true` only after the test flow is verified |
| `SMTP_*` | optional email; dev mode logs instead of sending |

## Payment-gated tracking (business workflow)

1. Customer books (public POST `/api/bookings`, chooses tracking mode:
   `in_transit` or `courier`).
2. Admin approves the booking and issues an invoice
   (POST `/api/payments` with a **server-side amount**). A payment-gated
   shipment (`paid=false`) is created automatically for the booking.
3. Until the payment is verified, public tracking and admin tracking updates
   return **402 Payment Required** — there is no active tracking process.
4. Payment verified via Paystack API verification (`GET /api/payments/verify/{ref}`)
   or a signed webhook — amount **and** currency are checked against the
   stored invoice. On success the shipment unlocks, the first milestone is
   seeded, and tracking becomes active.
5. Status changes append tracking history with the **previous status**,
   actor, timestamp, location/note — and an audit-log entry.

**Cancellation rules:** customers may self-cancel only before the shipment
leaves DBZ custody (Booking Received / Payment Pending / Payment Confirmed /
Processing / On Hold) and only while unpaid. Paid shipments are cancelled by
the admin (refund handled by support). Delivered/Cancelled shipments cannot
be cancelled.

## API overview (all under `/api`, docs at `/api/docs`)

### Public
| Method & path | Purpose |
|---|---|
| `GET /health` · `GET /info` | service health + metadata |
| `POST /auth/register` | customer registration (role **never** accepted from body) |
| `POST /auth/login` | JWT access token |
| `POST /auth/forgot-password` · `POST /auth/reset-password` | reset flow |
| `GET /shipments/track/{tracking_number}` | public tracking — **402 until paid** |
| `POST /bookings` | submit booking (sender/receiver/package + tracking mode) |
| `POST /quotes` | request a rate (no prices are ever invented) |
| `POST /payments/webhook` | Paystack webhook — HMAC SHA512, idempotent |

### Customer (Bearer token)
`GET /auth/me` · `PATCH /auth/me` · `GET /shipments/mine` · `GET /shipments/{id}` ·
`POST /shipments/{id}/cancel` · `GET /bookings/mine` · `GET /quotes/mine` ·
`GET /payments/mine` · `POST /payments/initialize` (payment id only) ·
`GET /payments/verify/{reference}` · `GET /notifications/mine` ·
`POST /notifications/{id}/read`

### Admin (`require_admin` — enforced server-side)
| Method & path | Purpose |
|---|---|
| `GET /admin/stats` | dashboard statistics (real counts + collected amount) |
| `GET /admin/shipments?q=&status=&page=&limit=` | shipments w/ search + filter + pagination |
| `POST /admin/shipments` | create shipment (trusted data, unique tracking number) |
| `POST /admin/shipments/{id}/tracking` | status change + history + audit (402 unpaid) |
| `GET /admin/bookings` · `POST /admin/bookings/{id}/status` | booking review |
| `GET /admin/quotes` · `POST /admin/quotes/{id}/respond` | quotation management |
| `GET /admin/customers?q=&page=&limit=` | registered customers + shipment counts |
| `POST /admin/notifications` | broadcast |
| `GET /payments` · `POST /payments` | list invoices · create invoice (server-side amount) |

Legacy equivalents (`GET /bookings`, `GET /quotes`, `POST /bookings/{id}/status`,
`POST /quotes/{id}/respond`, `POST /shipments/{id}/tracking`) remain available
and admin-protected.

## Security notes

- Passwords: bcrypt (never plain text, never reversible).
- JWT HS256, expiring access tokens; roles enforced by `require_admin` on the
  backend — frontend route hiding is cosmetic only.
- Registration cannot create admins; use `scripts/create_admin.py`.
- Rate limiting: 120 requests/min/IP across the API.
- Paystack: amounts originate only from server-side invoices (kobo = ×100),
  verification checks status + amount + currency, webhook requires a valid
  HMAC SHA512 signature and is duplicate-safe. The checkout page is **never**
  treated as proof of payment.
- Security-relevant admin actions land in `audit_logs`
  (actor, action, entity, previous → new status).
- Safe error responses; no stack traces leaked. Test credentials in tests only
  (`sk_test_pytest_local` is a fake local key, never real money).

## Tests

```bash
cd backend
python -m pytest tests/ -v
```

**36 tests — all passing** (`test_auth.py`, `test_admin.py`,
`test_bookings_tracking.py`, `test_payments.py`). They cover: registration
role safety, password hashing, RBAC (403s), booking → invoice → auto-created
gated shipment, 402 gating, signed-webhook unlock, previous-status history,
cancellation rules, duplicate tracking numbers, search/filter/pagination,
stats, aliases, audit trail, Paystack initialize/verify/webhook idempotency,
and amount-mismatch rejection. Tests run on a throwaway SQLite database —
never on your dev data.

## Deployment

- **Render (current):** `render.yaml` at the repo root provisions the API;
  set the env vars above in the dashboard; DB = Supabase PostgreSQL pooler.
- **Docker:** `docker compose up -d --build` (behind your reverse proxy/TLS).
- On any host: run `alembic upgrade head` before first boot; set
  `ENV=production` to disable dev auto-create-tables.
- Paystack webhook URL: `https://<your-api-host>/api/payments/webhook`.
