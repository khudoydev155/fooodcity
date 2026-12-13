# Food City Public Web Ordering App (`web/`)

Next.js (App Router) storefront for Food City end customers (`/[locale]`, `/[locale]/menu`, `/[locale]/promos`, `/[locale]/branches`, `/[locale]/about`, `/[locale]/contacts`, `/[locale]/cart`, `/[locale]/checkout`, `/[locale]/orders/[id]`).

---

## Run Against the Real Backend

The storefront has no mock API. Menu, categories, promotions, prices, quotes, orders,
payment links, and order status come from the existing Python backend. Configure a staging
backend before running the web app; API failures are surfaced instead of being replaced
with offline/demo data.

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
# Set to a valid JSON array of actual public branch records; no placeholder branch is generated.
PUBLIC_BRANCHES_JSON=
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
NEXT_PUBLIC_API_BASE=
```

Start the Next.js frontend:

```bash
cd web
npm run dev
```

Or run the production server locally after building against the running staging API:

```bash
cd web
BACKEND_INTERNAL_URL=http://127.0.0.1:8000 NEXT_PUBLIC_SITE_URL=http://localhost:3000 npm run build
BACKEND_INTERNAL_URL=http://127.0.0.1:8000 NEXT_PUBLIC_SITE_URL=http://localhost:3000 npm run start
```

---

## Design Tokens & API-Driven Themes

- Global design tokens live in `src/app/globals.css` under `:root` (brand palette, surfaces, type
  scale, spacing, radius, motion and floating shadow). Shared UI styles and responsive layouts are
  in the same file; components should use these variables instead of adding one-off colors.
- Menu items, categories, prices, and promotions are loaded from `/api/menu`,
  `/api/menu/categories`, and `/api/promotions`. Do not add product or category data to the
  web app.
- The backend currently exposes no modifier API or modifier-pricing contract. The website
  does not simulate modifiers; modifier parity must wait for a shared backend/Telegram contract.
- Product cards expose the API identifiers as `data-category-id` and `data-product-id`. To add a
  category visual treatment, target the category's stable ID in `globals.css`, for example:

  ```css
  .brand-card-interactive[data-category-id="replace-with-api-id"] {
    background-color: var(--surface-tint);
  }
  ```

  To target one product, use `data-product-id` in the same way. Keep custom treatments restrained
  and driven by the shared variables; never use localized display names as selectors.
- API product images are preferred. Local WebP food imagery is used only when the API omits
  an image; product names, prices, availability, and categories are never inferred from it.

---

## Quality Checks

```bash
cd web
npm run lint
npm run typecheck
npm test      # Vitest unit and checkout API-boundary tests
BACKEND_INTERNAL_URL=http://127.0.0.1:8000 NEXT_PUBLIC_SITE_URL=http://localhost:3000 npm run build
```

`BACKEND_INTERNAL_URL` and `NEXT_PUBLIC_SITE_URL` are mandatory for production builds and
runtime. `NEXT_PUBLIC_API_BASE` should remain empty when `/api` is proxied by Next.js. The
backend must be reachable during the build because public pages render against live API data.

## Session Security Notes

- Customer web JWTs are stored in an `HttpOnly; SameSite=Lax` cookie (`fc_web_session`) via `/api/session/*` BFF Route Handlers and are never written to `localStorage` or `sessionStorage`.
- Order tracking (`/[locale]/orders/[id]?token=...`) sets `Referrer-Policy: no-referrer` and `X-Robots-Tag: noindex, nofollow`, and token-only access never receives customer PII (`delivery_address`, `customer_phone`, `customer_name`, `note`).
