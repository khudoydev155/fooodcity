# Food City Public Web Ordering App (`web/`)

Next.js (App Router) storefront for Food City end customers (`/[locale]`, `/[locale]/menu`, `/[locale]/cart`, `/[locale]/checkout`, `/[locale]/orders/[id]`).

---

## Option A: Local Visual Preview With Dev Mock (`npm run dev:mock`)

Starts an isolated, in-memory **development-only mock API** (`http://127.0.0.1:8010`) paired with `next dev` (`http://localhost:3000`). Zero real Supabase, Telegram, or Click/Payme credentials are used; contacts and promo codes (`DEMO10`) are dummy placeholders.

```bash
cd web
npm install
npm run dev:mock
```

Open:
- UZ (default): http://localhost:3000/uz
- RU: http://localhost:3000/ru
- EN: http://localhost:3000/en
- Menu: http://localhost:3000/uz/menu
- Cart: http://localhost:3000/uz/cart
- Checkout: http://localhost:3000/uz/checkout

Press `Ctrl+C` (or `kill` the `start-dev-mock.mjs` process) to stop both `dev-mock/server.mjs` and `next dev`.

---

## Option B: Run Against Staging Supabase & Test Telegram Bot

> **Important Database Prerequisite:** Before running against a staging database, apply migrations in order on your **staging** Supabase project (never production):
> 1. `supabase/migrations/009_security_and_performance.sql` (defines `generate_daily_order_id`, RLS policies, and hardened 15-arg `create_order_atomic`)
> 2. `supabase/migrations/010_web_ordering.sql` (adds `tracking_token`, `order_source`, `customer_name`, `customer_phone`, `web_auth_nonces`, and replaces `create_order_atomic` cleanly with the 18-arg overload)

### 1. Configure Root `.env` for Staging Backend (`bot/`)

Do **not** reuse production tokens or real Click/Payme merchant keys. At repo root (`.env`):

```dotenv
# Test Telegram Bot (from @BotFather, separate from production)
BOT_TOKEN=<staging_test_bot_token>
BOT_USERNAME=<staging_bot_username_without_at>

# Staging Supabase Project
SUPABASE_URL=https://<staging-project-ref>.supabase.co
SUPABASE_SERVICE_KEY=<staging_service_role_key>
SUPABASE_ANON_KEY=<staging_anon_key>

# Local Polling Mode + Port
LOCAL_POLLING=true
PORT=8000
WEBHOOK_SECRET=<random-32plus-char-webhook-secret>
ADMIN_PIN=<strong-6plus-char-pin-not-111111-123456-000000>

# Web Customer Auth & Return URLs
WEB_APP_URL=http://localhost:3000
WEB_JWT_SECRET=<random-at-least-32-byte-secret>
WEB_JWT_TTL_SECONDS=604800
WEB_NONCE_TTL_SECONDS=300
ALLOWED_CORS_ORIGINS=["http://localhost:3000","http://127.0.0.1:3000"]

# Optional Turnstile CAPTCHA (leave disabled unless testing Turnstile widget)
TURNSTILE_REQUIRED=false
TURNSTILE_SITE_KEY=
TURNSTILE_SECRET_KEY=

# Sandbox Payment Credentials (test keys only)
PAYME_TEST_MODE=true
CLICK_SERVICE_ID=<staging_click_service_id>
CLICK_MERCHANT_ID=<staging_click_merchant_id>
CLICK_SECRET_KEY=<staging_click_secret_key>
CLICK_MERCHANT_USER_ID=<staging_click_merchant_user_id>
PAYME_MERCHANT_ID=<staging_payme_merchant_id>
PAYME_SECRET_KEY=<staging_payme_secret_key>

# Public Storefront Metadata (source of truth for /api/public/config)
PUBLIC_SITE_NAME=Food City
PUBLIC_DELIVERY_MODE=fixed
DELIVERY_FEE=15000
PUBLIC_OPENING_HOURS=09:00-23:00
PUBLIC_PHONES=["+998 90 000 00 00"]
PUBLIC_TELEGRAM_BOT_HANDLE=@<staging_bot_username_without_at>
```

Start the staging Python backend (listens on port `8000`):

```bash
cd /path/to/fooodcity
.venv/bin/python -m bot.bot
```

Wait until logs confirm `Local API server started; Telegram bot is polling for updates.` (verify `curl http://127.0.0.1:8000/api/public/config`).

### 2. Configure `web/.env.local` & Start `web/`

```bash
cd web
cp .env.example .env.local
```

Set inside `web/.env.local`:

```dotenv
NEXT_PUBLIC_SITE_URL=http://localhost:3000
BACKEND_INTERNAL_URL=http://127.0.0.1:8000
NEXT_PUBLIC_API_BASE=http://127.0.0.1:8000
```

Start the Next.js frontend:

```bash
cd web
npm run dev
```

Or run the production server locally after building against the running staging API:

```bash
cd web
BACKEND_INTERNAL_URL=http://127.0.0.1:8000 npm run build
BACKEND_INTERNAL_URL=http://127.0.0.1:8000 npm run start
```

---

## Quality Checks

```bash
cd web
npm run lint
npm run typecheck
npm test      # Vitest unit & mocked checkout flow tests
npm run build # Next.js production build (dev-mock/ is excluded)
```

## Session Security Notes

- Customer web JWTs are stored in an `HttpOnly; SameSite=Lax` cookie (`fc_web_session`) via `/api/session/*` BFF Route Handlers and are never written to `localStorage` or `sessionStorage`.
- Order tracking (`/[locale]/orders/[id]?token=...`) sets `Referrer-Policy: no-referrer` and `X-Robots-Tag: noindex, nofollow`, and token-only access never receives customer PII (`delivery_address`, `customer_phone`, `customer_name`, `note`).
