# Food City — Pre-Production Readiness & Adversarial Audit Report

- **Date:** 2026-12-15
- **Target Repository:** `/home/khudoydev/Projects/fooodcity`
- **Scope:** Mijoz Mini App (`miniapp-react/src/customer`), Public Web Storefront (`web/`), Admin & Courier Panel (`miniapp-react/src/admin`), Telegram Bot & REST Backend (`bot/`), PostgreSQL Schema & Migrations (`supabase/`), Deployment & Ops (`deploy/`, `Dockerfile`, `docker-compose.prod.yml`, `k8s/`)
- **Overall Verdict:** **`NO-GO`**

---

## 1. Executive Readiness Verdict

### Verdict: **`NO-GO`** (Do Not Launch to Live Customers Without P0 Remediations)

Food City has solid architectural foundations—server-authoritative cart pricing (`bot/utils/pricing.py`, `bot/services/order_pricing.py`), HMAC-signed Telegram `initData` and Web JWT auth (`bot/api/security.py`), Cloudflare Turnstile hooks, and atomic order creation (`supabase/migrations/010_web_ordering.sql`). However, **production-blocking regressions, payment/loyalty race conditions, broken webhook routing, and privilege/rate-limit bypasses** will cause immediate service outages, direct financial/inventory loss, and data corruption under real customer traffic.

### Top 5 Most Dangerous Risks Right Now

| # | Severity | Risk | Primary Impact |
|---|----------|------|----------------|
| 1 | `P0` | **Production Telegram webhook URL missing `/`** ([`bot/bot.py#L59`](file:///home/khudoydev/Projects/fooodcity/bot/bot.py#L59)) | Bot updates, Web OTP login, and courier callbacks silently 404 in webhook mode |
| 2 | `P0` | **Loyalty point credit before payment + `GREATEST(0, ...)` clamp** ([`010_web_ordering.sql#L234-L256`](file:///home/khudoydev/Projects/fooodcity/supabase/migrations/010_web_ordering.sql#L234-L256), [`007_customer_order_cancellation.sql#L32-L41`](file:///home/khudoydev/Projects/fooodcity/supabase/migrations/007_customer_order_cancellation.sql#L32-L41)) | Unlimited free loyalty UZS discount farming + premature coupon burn |
| 3 | `P0` | **Non-atomic Click/Payme webhooks & order status races** ([`payment_service.py#L398-L423`](file:///home/khudoydev/Projects/fooodcity/bot/services/payment_service.py#L398-L423), [`bot/database.py#L881-L922`](file:///home/khudoydev/Projects/fooodcity/bot/database.py#L881-L922)) | Cancelled orders marked paid, cross-provider double payment, Payme `CancelTransaction` leaves order active, `delivered -> confirmed -> cancelled` exploit |
| 4 | `P0` | **Weak RBAC, spoofable `X-Real-IP`, & secret/PII hygiene** ([`router.py#L691-L695`](file:///home/khudoydev/Projects/fooodcity/bot/api/router.py#L691-L695), [`rate_limiter.py#L48-L57`](file:///home/khudoydev/Projects/fooodcity/bot/utils/rate_limiter.py#L48-L57), [`config.ts#L41-L48`](file:///home/khudoydev/Projects/fooodcity/miniapp-react/src/customer/config.ts#L41-L48)) | `staff` can overwrite Click/Payme keys; `ADMIN_PIN`/OTP rate-limits bypassed; `.env` in git history & `supabase_data.sql` PII dump untracked |
| 5 | `P1` | **Broken Storage rollback & broadcast HTML escaping** ([`image_service.py#L117-L153`](file:///home/khudoydev/Projects/fooodcity/bot/services/image_service.py#L117-L153), [`broadcast.py#L15`](file:///home/khudoydev/Projects/fooodcity/bot/utils/broadcast.py#L15)) | Failed uploads permanently 404 existing dish photos; broadcasts send literal `<b>` tags and burst through `403`s into Telegram `429` |

### System Maturity & Verified Baseline Checks

- **Backend Unit Tests (`.venv/bin/python -m unittest discover -s tests -v`):** `Ran 11 tests in 0.187s — OK`. **Caveat:** logs `PostgreSQL DATABASE_URL missing!` and runs against an in-memory `FakePostgres` mock (`tests/test_phase_b1.py`), so live PostgreSQL RPCs (`010_web_ordering.sql`, `007`, `009`), RLS policies, Click/Payme callbacks, and Supabase Storage uploads are **not** exercised.
- **Web Storefront (`web/`):** `npm test -- --run` passed (`4 files, 12 tests` with mocked API), `npm run lint` passed (`exit 0`), `npm run typecheck` passed (`exit 0`).
- **Mini App (`miniapp-react/`):** `npx tsc --noEmit` passed (`No errors found`).

---

## 2. Critical & High Findings (`P0` & `P1`)

### Module A: Telegram Bot & Backend

#### [P0-1] Production Telegram Webhook Missing Slash — Bot Dead on Launch
- **Location:** [`bot/bot.py#L59`](file:///home/khudoydev/Projects/fooodcity/bot/bot.py#L59), [`bot/bot.py#L154`](file:///home/khudoydev/Projects/fooodcity/bot/bot.py#L154), [`deploy/nginx/fooodcity.conf#L20-L27`](file:///home/khudoydev/Projects/fooodcity/deploy/nginx/fooodcity.conf#L20-L27)
- **Failure Scenario:** At startup, `on_startup` registers `webhook_url = f"{config.WEBHOOK_URL}/webhook{config.WEBHOOK_SECRET}"`, whereas aiohttp binds `webhook_path = f"/webhook/{config.WEBHOOK_SECRET}"` and Nginx only forwards `location /webhook/`. In Docker/Nginx setups, every Telegram update hits `location /` -> Next.js (`404`); directly against aiohttp it also 404s. Users receive no `/start` response, Web OTP verification fails permanently, and couriers/admins get zero Telegram bot messages or inline callbacks.
- **Concrete Fix:** Restore the slash at [`bot/bot.py#L59`](file:///home/khudoydev/Projects/fooodcity/bot/bot.py#L59) so both `on_startup` and `SimpleRequestHandler` use `f"/webhook/{config.WEBHOOK_SECRET}"`, add a startup/integration assertion verifying `webhook_url.endswith(webhook_path)`, and verify `getWebhookInfo` post-deploy.

#### [P0-2] Spoofable `X-Real-IP` Bypasses Auth/PIN/OTP Brute-Force Rate Limits
- **Location:** [`bot/utils/rate_limiter.py#L48-L57`](file:///home/khudoydev/Projects/fooodcity/bot/utils/rate_limiter.py#L48-L57)
- **Failure Scenario:** `_client_ip` unconditionally prefers `X-Real-IP` before `X-Forwarded-For` and `request.remote`. On deployments where Nginx is bypassed or another ingress/proxy does not overwrite `X-Real-IP` (e.g., Railway, Kubernetes `httproute.yaml`, or Next.js BFF forwarding headers), an attacker rotates `X-Real-IP: 1.2.3.x` per request to brute-force `/api/auth/pin`, flood `/api/web/auth/start` OTP generation, or enumerate `/api/web/quote` promo codes.
- **Concrete Fix:** Only trust forwarding headers (`X-Real-IP` / rightmost untrusted hop of `X-Forwarded-For`) when `request.remote` matches an explicit `TRUSTED_PROXIES` CIDR/IP allowlist, and move rate-limiting state to Redis when running more than one worker/replica.

#### [P0-3] Weak RBAC Lets `staff` Overwrite Payment Gateway Keys & Mass-Broadcast
- **Location:** [`bot/api/router.py#L691-L695`](file:///home/khudoydev/Projects/fooodcity/bot/api/router.py#L691-L695), [`bot/api/payments_api.py#L244-L285`](file:///home/khudoydev/Projects/fooodcity/bot/api/payments_api.py#L244-L285), [`bot/api/router.py#L1179-L1194`](file:///home/khudoydev/Projects/fooodcity/bot/api/router.py#L1179-L1194), [`bot/api/security.py#L183-L190`](file:///home/khudoydev/Projects/fooodcity/bot/api/security.py#L183-L190)
- **Failure Scenario:** `verify_admin_token` checks only `payload.get("role") != "courier"`. Any low-privilege `staff` operator can call `PUT /api/admin/click-payme-settings` to swap `click_merchant_id`/`click_secret_key` or `payme_merchant_id`/`payme_secret_key`, trigger `/api/admin/broadcast`, block/unblock users, and modify coupons/menu. Meanwhile, `ADMIN_PIN` issues an unrevocable `id: 0, role: "superadmin"` token ([`router.py#L671-L678`](file:///home/khudoydev/Projects/fooodcity/bot/api/router.py#L671-L678)), and `security_middleware` skips live revocation checks whenever `uid <= 0`.
- **Concrete Fix:** Introduce `verify_superadmin_token(request)` (`role == "superadmin"`) for payment gateway settings, broadcasts, user blocks, admin/courier management, and destructive deletions; add `pin_version`/token `jti` revocation (or disable static `ADMIN_PIN` in production in favor of Telegram-linked OTP/2FA); and record all sensitive admin mutations in an `audit_logs` table.

#### [P0-4] Secrets in Git History, Untracked PII Dump, and Hardcoded Frontend Supabase Keys
- **Location:** git commits `5ce47bb` & `5e5c153`, untracked `supabase_data.sql`, [`miniapp-react/src/customer/config.ts#L41-L48`](file:///home/khudoydev/Projects/fooodcity/miniapp-react/src/customer/config.ts#L41-L48), [`supabase/rls_policies.sql`](file:///home/khudoydev/Projects/fooodcity/supabase/rls_policies.sql), [`bot/api/router.py#L1318-L1323`](file:///home/khudoydev/Projects/fooodcity/bot/api/router.py#L1318-L1323)
- **Failure Scenario:** Historical `.env` secrets exist in git history; an untracked SQL dump (`supabase_data.sql`) containing production customer PII and `system_settings` secret columns sits outside `.gitignore`; the customer SPA falls back to a hardcoded Supabase URL and anon key when Vite env vars aren't set; permissive `SELECT USING (true)` policies allow unauthenticated anon queries against `menu_items`/`categories` (including `is_deleted`, `total_ordered`, `created_by`); and `setup_cors` falls back to `Access-Control-Allow-Origin: *` if origin env vars are unset.
- **Concrete Fix:** Rotate all production credentials (`BOT_TOKEN`, `DATABASE_URL`, `SUPABASE_SERVICE_KEY`, `ADMIN_PIN`, `WEB_JWT_SECRET`, Click/Payme keys), scrub `.env` from git history (`git filter-repo`), move `supabase_data.sql` out of the workspace and add `*.sql` dump patterns to `.gitignore`, tighten `menu_items`/`categories` RLS to `WHERE is_deleted = FALSE AND is_available = TRUE`, and fail-closed on empty CORS allowlist outside local mode.

#### [P1-1] Broadcast Escapes HTML Tags & Lacks Queue/403 Cleanup
- **Location:** [`bot/utils/broadcast.py#L12-L35`](file:///home/khudoydev/Projects/fooodcity/bot/utils/broadcast.py#L12-L35), [`bot/api/router.py#L1173-L1194`](file:///home/khudoydev/Projects/fooodcity/bot/api/router.py#L1173-L1194), [`miniapp-react/src/admin/views.tsx#L2094-L2109`](file:///home/khudoydev/Projects/fooodcity/miniapp-react/src/admin/views.tsx#L2094-L2109)
- **Failure Scenario:** Admin UI provides `<b>`, `<i>`, `<code>` buttons promising Telegram HTML support, but `send_telegram_broadcast` calls `escape(str(msg))` before `parse_mode="HTML"`, sending literal `<b>...</b>` tags to customers. Furthermore: (1) `asyncio.sleep(1)` triggers only when `sent % 25 == 0`, so hundreds of blocked (`403`) users fire in a zero-delay burst triggering Telegram `429` flood bans on transactional bot messages; (2) blocked/deactivated users are never marked `bot_blocked`; (3) `asyncio.create_task` drops work silently on restart with no progress tracking or confirmation modal.
- **Concrete Fix:** Sanitize allowed Telegram HTML tags (`<b>`, `<i>`, `<code>`, `<a>`) while escaping unsafe `<`/`&`, pace *all attempts* (`attempts % 20 == 0` -> `sleep(1.0)`), mark `bot_blocked = true` on `TelegramForbiddenError`, persist `broadcast_jobs` in PostgreSQL for progress/idempotency/resume, and require an explicit confirmation modal in Admin UI.

#### [P1-2] Mini App Accepts Unverified Arbitrary Phone Numbers Without Contact Verification
- **Location:** [`bot/api/router.py#L519-L527`](file:///home/khudoydev/Projects/fooodcity/bot/api/router.py#L519-L527)
- **Failure Scenario:** Unlike Web ordering (which requires Telegram contact-sharing OTP), Mini App `create_order_api` accepts any client-supplied `phone` string and calls `db.verify_user_phone(user_id, clean_phone)`, stamping `phone_verified_at = NOW()`. A malicious customer can place fake cash orders using another person's phone number.
- **Concrete Fix:** Only trust `tg.requestContact()` / bot `message.contact` for marking `phone_verified_at` (keeping order `customer_phone` separate from verified account phone), and limit unverified accounts' concurrent active cash orders.

---

### Module B: Payments & Data Integrity

#### [P0-5] Infinite Loyalty Point Farming & Early Coupon Burn via Unpaid Online Orders
- **Location:** [`supabase/migrations/010_web_ordering.sql#L145-L149`](file:///home/khudoydev/Projects/fooodcity/supabase/migrations/010_web_ordering.sql#L145-L149), [`L234-L256`](file:///home/khudoydev/Projects/fooodcity/supabase/migrations/010_web_ordering.sql#L234-L256), [`supabase/migrations/007_customer_order_cancellation.sql#L32-L41`](file:///home/khudoydev/Projects/fooodcity/supabase/migrations/007_customer_order_cancellation.sql#L32-L41), [`supabase/migrations/009_security_and_performance.sql#L280-L289`](file:///home/khudoydev/Projects/fooodcity/supabase/migrations/009_security_and_performance.sql#L280-L289), [`bot/api/router.py#L401-L421`](file:///home/khudoydev/Projects/fooodcity/bot/api/router.py#L401-L421)
- **Failure Scenario:**
  1. Customer places Click/Payme Order #1 (`payment_status = 'pending'`). `create_order_atomic` immediately credits `loyalty_points_earned` into `users.loyalty_points` and records `coupon_usage` / `total_spent`.
  2. Customer never pays Order #1, immediately spends those points on Cash Order #2, then cancels unpaid Order #1.
  3. `cancel_customer_order` runs `GREATEST(0, COALESCE(loyalty_points, 0) - v_order.loyalty_points_earned + v_order.loyalty_points_used)`. Since balance is `0`, subtracting earned points clamps to `0`—yielding **30% permanent free discounts** on Cash orders.
  4. Abandoned Click/Payme checkouts also burn single-use coupons permanently (`coupon_usage` already inserted), `010_web_ordering.sql#L145-L147` hardcodes `10.0`/`10` instead of `config.LOYALTY_POINTS_VALUE`, and neither `create_order_atomic` nor `validate_coupon_for_order` checks `coupons.valid_from` (while `router.py#L420-L421` swallows `coupon_usage` query exceptions).
- **Concrete Fix:**
  - Deduct `loyalty_points_used` at order creation, but **award `loyalty_points_earned`, `total_orders`, and `total_spent` ONLY inside an atomic DB transaction when `payment_status` becomes `'paid'`** (guarded by an idempotent `loyalty_awarded` flag).
  - Enforce `valid_from <= NOW()` in both `validate_coupon_for_order` and `create_order_atomic`, fail-closed on `coupon_usage` errors, parameterize `LOYALTY_POINTS_VALUE` into the SQL RPC, and add a background reaper to expire unpaid online orders and release coupons/reserved points.

#### [P0-6] Non-Atomic Payment Webhooks Race With Cancellations, Double-Pay, and Corrupt State
- **Location:** [`bot/services/payment_service.py#L343-L423`](file:///home/khudoydev/Projects/fooodcity/bot/services/payment_service.py#L343-L423), [`L556-L707`](file:///home/khudoydev/Projects/fooodcity/bot/services/payment_service.py#L556-L707), [`bot/api/payments_api.py#L153-L185`](file:///home/khudoydev/Projects/fooodcity/bot/api/payments_api.py#L153-L185), [`bot/api/web_api.py#L556-L598`](file:///home/khudoydev/Projects/fooodcity/bot/api/web_api.py#L556-L598)
- **Failure Scenario:**
  - **Cross-provider double payment:** `/api/order/{id}/payment-link?provider=...` and `/api/web/orders/{id}/payment-link?provider=...` generate Click or Payme links regardless of `order.payment_method`, with no `orders FOR UPDATE` lock across providers.
  - **Pay-after-cancel:** `process_click_complete` and `_payme_perform_transaction` read `get_order_by_id` without `FOR UPDATE` before updating `payment_transactions` and `orders`. Concurrent cancellation leaves `status = 'cancelled'` AND `payment_status = 'paid'`.
  - **Payme `CancelTransaction` defects:** `_payme_cancel_transaction` does not reject cancellation when `order.status == 'delivered'` (missing Payme error `-31007`), and after refunding (`was_paid`), it only sets `orders.payment_status = 'cancelled'`, leaving `orders.status` active in the kitchen with no admin alert or loyalty/coupon reversal.
  - **Amount truncation, 0-UZS orders & timestamps:** `int(float(data.get("amount")))` (`#L345`) truncates fractions; `generate_payment_url` (`#L103, L115`) generates `amount=0`/`a=0` links when 100% discounts make `total == 0`; Payme `CreateTransaction` (`#L608` vs `#L564`) and `PerformTransaction` (`#L652` vs `#L664`) return inconsistent timestamps; Click `prepare` (`#L254-L269`) returns `-7 UPDATE_FAILED` on concurrent unique-constraint retries.
- **Concrete Fix:** Move payment state transitions into PostgreSQL RPCs (`complete_payment_atomic`, `cancel_payment_atomic`) locking `orders FOR UPDATE`, enforce provider match + `status != 'cancelled'`, store exact millisecond timestamps, return `-31007` on Payme cancel for `delivered` orders, auto-cancel/alert on pre-delivery refunds, parse Click `amount` strictly with `Decimal`, and mark `total == 0` orders `paid` at creation without external gateway redirects.

#### [P1-3] Invalid Order Status Transitions & Unsynchronized Manual Payment Actions
- **Location:** [`bot/database.py#L881-L922`](file:///home/khudoydev/Projects/fooodcity/bot/database.py#L881-L922), [`L1151-L1178`](file:///home/khudoydev/Projects/fooodcity/bot/database.py#L1151-L1178)
- **Failure Scenario:** `update_order_status` only guards `cancelled -> non-cancelled` and `delivered -> cancelled`. Two admins (or admin + courier) can move `delivered -> confirmed` -> `cancelled` (post-delivery refund exploit), jump backwards `delivering -> new`, or overwrite a concurrent `cancel_order_admin` because `get_order_by_id` + `_update_rows` has no `FOR UPDATE` / `WHERE status = expected`. Furthermore, `confirm_payment` / `reject_payment` mutate `orders.payment_status` without checking `payment_method`/`order.status` or syncing `payment_transactions`.
- **Concrete Fix:** Enforce a strict forward-only FSM transition matrix inside PostgreSQL (`UPDATE orders SET ... WHERE id = %s AND status = %s`), block backward/post-`delivered` transitions, and align manual payment confirmation/rejection with `payment_method = 'cash'` and notifications.

---

### Module C: Mijoz Mini App & Public Web Storefront

#### [P1-4] Stale Cart State on Menu Edits, Hardcoded `DELIVERY_FEE`, and Client Math Drift
- **Location:** [`miniapp-react/src/customer/App.tsx#L392-L448`](file:///home/khudoydev/Projects/fooodcity/miniapp-react/src/customer/App.tsx#L392-L448), [`miniapp-react/src/customer/config.ts#L78`](file:///home/khudoydev/Projects/fooodcity/miniapp-react/src/customer/config.ts#L78)
- **Failure Scenario:**
  - Supabase Realtime (`menu_changes`) mutates `menuItems`, but **never reconciles `cart`**: deleted or unavailable dishes remain in cart until submit fails, and `INSERT` events lack the joined `categories` record (`category`), breaking category filters/gradients.
  - `App.tsx` hardcodes `DELIVERY_FEE = 15000`, calculates `pointsUsed = Math.min(subtotal * 0.3, userPoints * 10)` **without** capping by `subtotal - discount` or flooring to multiples of 10 (`total` displays **negative** on 100% coupon + points + pickup), and does not persist `cart` in `localStorage`.
- **Concrete Fix:** Load pricing config from backend (`/api/public/config`), mirror Web's `syncWithMenu` on Realtime updates & checkout open, persist `cart` in `localStorage`, and use `/api/quote` (or identical capped/stepped math) for Mini App totals.

#### [P1-5] Broken Click/Payme Return Deep-Linking, Double-Click Pay Button & Cancelled State UI
- **Location:** [`bot/api/payments_api.py#L178`](file:///home/khudoydev/Projects/fooodcity/bot/api/payments_api.py#L178), [`miniapp-react/src/customer/App.tsx#L381-L386`](file:///home/khudoydev/Projects/fooodcity/miniapp-react/src/customer/App.tsx#L381-L386), [`L800-L824`](file:///home/khudoydev/Projects/fooodcity/miniapp-react/src/customer/App.tsx#L800-L824), [`L1669-L1705`](file:///home/khudoydev/Projects/fooodcity/miniapp-react/src/customer/App.tsx#L1669-L1705), [`web/src/components/CheckoutPageView.tsx#L367-L375`](file:///home/khudoydev/Projects/fooodcity/web/src/components/CheckoutPageView.tsx#L367-L375)
- **Failure Scenario:**
  - Mini App `get_payment_link_endpoint` sets `return_url = f"{config.MINI_APP_URL}?order_id={order['id']}"`, yet `App.tsx` never reads `?order_id=` or `start_param` on mount.
  - On Mini App tracking: `visibilitychange` refreshes profile only (not `updateTracking`); tapping Pay when `paymentUrl` is null only fetches the link without opening it (2 taps required); and `payment_status === 'cancelled'` renders the `'pending'` pay prompt.
  - On Web checkout: `clearCart()` executes **before** external redirect (`CheckoutPageView.tsx#L367-L372`); pressing Back leaves an empty cart with no link to the unpaid order.
- **Concrete Fix:** Parse `order_id` from URL params & `start_param` on Mini App boot, open the fetched `paymentUrl` directly inside the Pay CTA handler, render explicit `cancelled`/`rejected` payment states, trigger `updateTracking` on `visibilitychange`, and keep a short-lived pending-order recovery banner on Web.

#### [P1-6] Unauthenticated Promo Enumeration & Missing Geofence / Zone Validation
- **Location:** [`bot/api/web_api.py#L304-L337`](file:///home/khudoydev/Projects/fooodcity/bot/api/web_api.py#L304-L337), [`web/src/lib/geo.ts#L18-L25`](file:///home/khudoydev/Projects/fooodcity/web/src/lib/geo.ts#L18-L25)
- **Failure Scenario:** `/api/web/quote` lets unauthenticated callers probe `coupon_code` validity/discounts freely (compounded by `P0-2` IP spoofing). Meanwhile, `checkDeliveryZone` always returns `{ allowed: true }`, and neither `/api/order` nor `/api/web/orders` validates delivery coordinates against branch delivery radii or minimum order rules.
- **Concrete Fix:** Require authenticated user (or strict Turnstile/IP throttling) before evaluating promo codes in `/api/web/quote`, and implement Haversine distance / polygon checks against `config.get_public_branches()` on both client and backend order endpoints.

#### [P1-7] Rating Bypass (Uncompleted Orders & Overwrites) + Missing Web Rating/History Flows
- **Location:** [`bot/database.py#L924-L935`](file:///home/khudoydev/Projects/fooodcity/bot/database.py#L924-L935), [`bot/api/web_api.py#L647-L668`](file:///home/khudoydev/Projects/fooodcity/bot/api/web_api.py#L647-L668), [`miniapp-react/src/customer/App.tsx#L815-L818`](file:///home/khudoydev/Projects/fooodcity/miniapp-react/src/customer/App.tsx#L815-L818), [`web/src/components/OrderTrackingView.tsx#L108-L110`](file:///home/khudoydev/Projects/fooodcity/web/src/components/OrderTrackingView.tsx#L108-L110)
- **Failure Scenario:** `update_order_rating` filters only on `{id, user_id}`, allowing ratings on `new`/`cancelled` orders and repeated rating overwrites; `/api/order/{id}/status` omits `rating`, so Mini App always re-prompts for rating. Web Storefront lacks `/api/session/orders/[id]/rate` + rating UI and `/[locale]/orders` history view, and `OrderTrackingView.tsx` replaces active order state with an error screen on transient polling failures.
- **Concrete Fix:** Restrict `update_order_rating` with `WHERE id = %s AND user_id = %s AND status = 'delivered' AND rating IS NULL`, return `rating` from `/api/order/{id}/status`, implement Web rating + order history routes, and preserve cached order data on transient poll errors.

---

### Module D: Admin Panel & Supabase Storage

#### [P1-8] Editing Any Menu Item Silently Resets `is_available = true` & `sort_order = 99`
- **Location:** [`miniapp-react/src/admin/views.tsx#L1343-L1359`](file:///home/khudoydev/Projects/fooodcity/miniapp-react/src/admin/views.tsx#L1343-L1359)
- **Failure Scenario:** `MenuFormBody` hardcodes `is_available: true, sort_order: 99` on both create and edit. Editing the price or translation of an out-of-stock or top-sorted dish immediately re-enables it for ordering and drops it to the bottom of its category. Switching to a direct `image_url` also leaves old `menu_item_images` rows active, and invalid/missing `category_id` returns 500 from `add_menu_item`.
- **Concrete Fix:** Preserve/edit `is_available` and `sort_order` cleanly in `MenuFormBody`, archive `menu_item_images` when replacing with URL mode, and handle Postgres `22P02`/FK errors as `400`/`404`.

#### [P1-9] Broken Storage Rollback Permanently Deletes Active Dish Photos + Unbounded Orphan Files
- **Location:** [`bot/services/image_service.py#L117-L153`](file:///home/khudoydev/Projects/fooodcity/bot/services/image_service.py#L117-L153), [`bot/database.py#L1012-L1023`](file:///home/khudoydev/Projects/fooodcity/bot/database.py#L1012-L1023), [`bot/api/promo_api.py#L206-L221`](file:///home/khudoydev/Projects/fooodcity/bot/api/promo_api.py#L206-L221), [`bot/config.py#L86-L87`](file:///home/khudoydev/Projects/fooodcity/bot/config.py#L86-L87), [`bot/bot.py#L126`](file:///home/khudoydev/Projects/fooodcity/bot/bot.py#L126)
- **Failure Scenario:** `ImageService` moves existing Storage files to `archive/` *before* uploading new WebP objects; on `UploadError`, it restores DB rows to `is_active = True` without restoring the Storage files—leaving broken 404 dish images. `delete_menu_item`, `delete_promotion`, `update_promotion`, and abandoned promo uploads leak orphan Storage files indefinitely. `UPLOAD_RATE_LIMIT` / `UPLOAD_LOCK_TTL_SECONDS` are unused, and 5 conflicting upload size limits exist (`5 MB` Menu UI, `9 MiB` aiohttp `client_max_size`, `10m` Nginx, `10 MiB` `image_processor`, `12 MB` `router.py`/`promo_api.py`/`promotions.tsx`).
- **Concrete Fix:** Upload new versioned WebP files *before* archiving old objects, delete/archive Storage objects on item/promo deletion, enforce per-item upload locks, and align size limits consistently (`12m` Nginx, `13 MiB` aiohttp, `12 MB` handlers, `10 MB` UI).

#### [P1-10] Used Coupons Cannot Be Deleted or Deactivated (`404` False Error)
- **Location:** [`bot/database.py#L1527-L1533`](file:///home/khudoydev/Projects/fooodcity/bot/database.py#L1527-L1533), [`bot/api/router.py#L1163-L1170`](file:///home/khudoydev/Projects/fooodcity/bot/api/router.py#L1163-L1170), [`supabase/schema.sql#L100`](file:///home/khudoydev/Projects/fooodcity/supabase/schema.sql#L100)
- **Failure Scenario:** `coupon_usage.coupon_id` has no `ON DELETE CASCADE` and there is no `PUT /api/admin/coupons/{id}` endpoint. Once any customer uses a promo code, `DELETE` fails with FK `23503`, `delete_coupon` returns `False`, and Admin receives `404 Kupon topilmadi`—preventing operators from stopping an abused or leaked promo code.
- **Concrete Fix:** Add `PUT/PATCH /api/admin/coupons/{id}` (plus UI toggle) to deactivate (`is_active = false`) or adjust limits while keeping `coupon_usage` audit history intact.

#### [P1-11] Admin Orders View & Stats/Analytics Scaling + Display Bugs
- **Location:** [`miniapp-react/src/admin/views.tsx#L171-L175`](file:///home/khudoydev/Projects/fooodcity/miniapp-react/src/admin/views.tsx#L171-L175), [`L250-L253`](file:///home/khudoydev/Projects/fooodcity/miniapp-react/src/admin/views.tsx#L250-L253), [`L623-L625`](file:///home/khudoydev/Projects/fooodcity/miniapp-react/src/admin/views.tsx#L623-L625), [`L923-L934`](file:///home/khudoydev/Projects/fooodcity/miniapp-react/src/admin/views.tsx#L923-L934), [`bot/database.py#L640-L691`](file:///home/khudoydev/Projects/fooodcity/bot/database.py#L640-L691), [`L788-L860`](file:///home/khudoydev/Projects/fooodcity/bot/database.py#L788-L860)
- **Failure Scenario:** `PAYMENT_STATUS_UI` omits `'cancelled'` (rendering Payme-cancelled as `"Kutilmoqda"`); `OrderDetailBody` uses `order.total || ...` (corrupting `0`-UZS orders and omitting `loyalty_points_used`, `customer_name`, `customer_phone`); pickup orders show courier UI; order tab badges count only the `limit=30` page slice; Excel export caps at `1000` rows; and `get_admin_stats`/`get_admin_analytics` load raw order rows into Python memory instead of SQL aggregations.
- **Concrete Fix:** Push stats/analytics aggregations into SQL (`SUM`, `COUNT`, `DATE_TRUNC` in `'Asia/Tashkent'`), add server-side status count endpoints, fix `OrderDetailBody` `?? 0` and field visibility, and paginate/stream exports.

---

## 3. Medium & Low Findings + UX/Operational Gaps (`P2` & `P3`)

### Medium (`P2`)
1. **Mini App Fixed Bottom Bar Overlap (`miniapp-react/src/customer/styles.css#L428-L482`):** `.navbar` is `70px + var(--app-safe-area-bottom)` (~104px on iPhone), while `.cart-bar` is fixed at `bottom: 85px`, causing overlap. *Fix:* `bottom: calc(82px + var(--app-safe-area-bottom))`.
2. **Mini App Missing `tg.BackButton` & Closing Confirmation (`miniapp-react/src/customer/`):** Back gestures close the entire Mini App instead of exiting modals/cart/tracking.
3. **Web Storefront SSR Error Handling & Unapplied Promo Input (`web/src/app/[locale]/`, `CheckoutPageView.tsx`):** Uncaught `fetchPublicConfig`/`fetchMenuCatalog` failures in layout/pages hit `global-error.tsx`; typing a promo code without clicking Apply silently ignores it on submit.
4. **Blocked Web User Retains Active 7-Day JWT Until Checkout (`bot/api/web_api.py#L260-L289`):** `web_user_profile_api` does not verify `is_blocked`.
5. **`MemoryStorage()` FSM Loss (`bot/bot.py#L98`):** All bot wizard/registration states vanish on process restart.
6. **Admin/Courier Operational Blind Spots:** Pickup orders display `"Kuryer yo'lda"` flow; no automated SLA alert triggers when `new` orders remain unaccepted >5–10 min.
7. **DB Connection Pool Sizing & Live Schema Drift (`bot/database.py` & `supabase_data.sql` vs `supabase/schema.sql`):** Multi-worker scaling without PgBouncer risks exhausting Postgres `max_connections`; `supabase_data.sql` contains columns (`system_settings` branches/fees, `orders.delivery_type`, `orders.loyalty_points_awarded`, `menu_items.image_blurhash`) missing from clean migrations.
8. **Mini App Incomplete RU/EN Localization (`miniapp-react/src/customer/App.tsx`):** Numerous UI strings (`"Menyu yangilandi"`, `'uz-UZ'`, tracking/payment copy) remain hardcoded in Uzbek.

### Low (`P3`)
1. **Leftover `"GUSTO"` Brand Strings:** [`web/src/app/global-error.tsx#L15`](file:///home/khudoydev/Projects/fooodcity/web/src/app/global-error.tsx#L15) (`<h1>GUSTO</h1>`) and [`miniapp-react/src/admin/views.tsx#L2096`](file:///home/khudoydev/Projects/fooodcity/miniapp-react/src/admin/views.tsx#L2096) (`GUSTO15`).
2. **Python Deprecation Warnings:** `aiohttp_cors` `NotAppKeyWarning` and `aiohttp.web_protocol` returning `HTTPException` (`#2415`).
3. **Minimal `/health` Check (`bot/bot.py#L75-L83`):** Checks DB `SELECT` only; no `/ready` vs `/live` or Telegram/Storage verification.

---

## 4. End-to-End Stress Scenarios (Walkthroughs)

### Scenario A: Coupon + Loyalty Points -> Click/Payme -> Payment Succeeds While Order Cancelled / Out-of-Stock
1. Customer applies a coupon and redeems `500` points (`5,000 UZS`) on a Click order.
2. `create_order_atomic` (`010_web_ordering.sql#L221-L256`) inserts the order (`payment_status = 'pending'`), subtracts `500` points, **immediately adds `loyalty_points_earned`**, and inserts `coupon_usage`.
3. While Click checkout is open, either admin (`cancel_order_admin`) or customer in another tab (`cancel_customer_order`) cancels the order—refunding `500` points and deleting `coupon_usage`.
4. Click fires `complete` (`error = 0`). `process_click_complete` (`payment_service.py#L398-L423`) read the order without `FOR UPDATE` before cancellation committed: both succeed, leaving `status = 'cancelled'` AND `payment_status = 'paid'` with customer funds captured and no auto-refund/alert.
5. Alternatively, if the customer spent the pre-credited `loyalty_points_earned` on a Cash order before cancelling the unpaid Click order, `GREATEST(0, ...)` wipes the negative balance—granting free discounts. Delayed Click/Payme completions also never re-verify item `is_available`.

### Scenario B: 50+ Concurrent Orders During Rush Hour / Flash Promo
1. 50 customers submit orders within 2 seconds during a `max_uses = 30` flash promo.
2. Inside `create_order_atomic`, all 50 transactions serialize on the same `order_daily_sequences` row, the same `coupons` `FOR UPDATE` row, and then lock popular `menu_items` rows (`UPDATE menu_items SET total_ordered = ...`).
3. Across multi-worker deployments, in-process `_ORDER_IDEMPOTENCY_CACHE`, `_USER_CHECKOUT_LOCKS`, `MemoryStorage()`, and rate limiters fail to coordinate across workers, while unpooled/per-worker `ConnectionPool` instances risk exhausting Supabase/Postgres connections.
4. Simultaneous 4-second polling (`App.tsx#L845`, `OrderTrackingView.tsx`) + sequential Telegram notifications compete with Telegram's ~30 msg/sec bot limit without persistent retry queuing.

### Scenario C: Admin Sends Broadcast to Thousands of Users Amid `429` & `403`
1. Admin composes formatted text with `<b>`/`<i>` buttons and posts to `/api/admin/broadcast`.
2. `admin_broadcast_api` fires an unmonitored `asyncio.create_task` and returns `200`.
3. `send_telegram_broadcast` calls `escape(str(msg))`, sending raw `<b>` tags to users.
4. When hundreds of `TelegramForbiddenError` (`403`) users appear consecutively, `sent` does not increment, so `if sent % 25 == 0: sleep(1)` never executes—hammering Telegram until `429` rate limits throttle transactional order/OTP notifications. Any restart loses progress with no DB cursor/dedup.

### Scenario D: Admin Updates or Deletes a Menu Item / Banner Image in Supabase Storage
1. Admin uploads a replacement dish image; `ImageService` moves active Storage objects to `archive/` *before* uploading the replacement. On `UploadError`, DB rows revert to `is_active = True`, while Storage files stay in `archive/`, breaking live dish images (`404`).
2. Uploads between 9–12 MB hit `413 Payload Too Large` at aiohttp (`9 MiB`) / Nginx (`10m`) despite `12 MB` handler/UI caps.
3. Deleting menu items or promotions (`delete_menu_item`, `delete_promotion`) never deletes Storage objects, accumulating orphaned files, while saving edits in `MenuFormBody` resets `is_available = true, sort_order = 99`.

---

## 5. Pre-Launch Action Plan (Prioritized Checklist)

### Before Launch (Blockers)
- [ ] **Backend:** Fix Telegram webhook URL slash in [`bot/bot.py#L59`](file:///home/khudoydev/Projects/fooodcity/bot/bot.py#L59) (`/webhook/{WEBHOOK_SECRET}`).
- [ ] **DevOps/QA + Backend:** Rotate all secrets (`BOT_TOKEN`, DB/Supabase, `ADMIN_PIN`, `WEB_JWT_SECRET`, Click/Payme), scrub `.env` from git history, remove `supabase_data.sql` & update `.gitignore`, remove hardcoded Supabase fallback keys in `config.ts`, fail-closed CORS allowlist.
- [ ] **Backend:** Defer `loyalty_points_earned`, `total_orders`, `total_spent` until `payment_status = 'paid'` (idempotent `loyalty_awarded`); enforce `valid_from` & `LOYALTY_POINTS_VALUE` in `010_web_ordering.sql`.
- [ ] **Backend:** Wrap Click/Payme payment completion & cancellation in atomic `FOR UPDATE` DB RPCs; enforce provider match, exact `Decimal` amounts, `0`-UZS handling, Payme `-31007` on `delivered`, and refund reversal/alerts.
- [ ] **Backend:** Enforce `superadmin`-only RBAC on payment keys/broadcasts/blocks; fix `X-Real-IP` spoofing with `TRUSTED_PROXIES`; enforce strict forward FSM in `update_order_status`; add backend delivery-zone & min-order validation.
- [ ] **Backend + DevOps/QA:** Fix `ImageService` upload-before-archive ordering, add per-item upload lock, and unify `12m`/`13 MiB` upload limits.

### Launch Week (Stabilization)
- [ ] **Frontend/TMA:** Sync Mini App cart with Realtime edits & `localStorage`, load `DELIVERY_FEE` & point value from server, fix negative total math, parse `?order_id=`/`start_param`, fix double-click Pay & `cancelled` UI, fix `.cart-bar` safe-area offset, wire `tg.BackButton` & `enableClosingConfirmation()`.
- [ ] **Admin + Backend:** Preserve `is_available`/`sort_order` in `MenuFormBody`, fix `OrderDetailBody` (`?? 0`, phone, points, `cancelled`, `pickup`), add `PUT /api/admin/coupons/{id}`, and add server-side status badge counts.
- [ ] **Backend + Admin:** Support sanitized HTML in broadcasts, pace per attempt, mark `bot_blocked` on `403`, persist `broadcast_jobs`, and add Admin confirmation dialog.
- [ ] **Frontend/TMA + Backend:** Add Web `/api/session/orders/[id]/rate` + rating UI + `/[locale]/orders` history, replace `"GUSTO"` in `global-error.tsx`, harden SSR fallbacks & polling error handling, gate unauthenticated `/api/web/quote` promo checks, check `is_blocked` in `/api/web/user/profile`, and stop marking free-text Mini App phones as `phone_verified_at`.
- [ ] **Backend:** Add cron/reaper for unpaid expired online orders (releasing coupons/points) and orphaned Storage cleanup.

### Post-Launch (Optimization)
- [ ] **Backend + DevOps/QA:** Move `MemoryStorage()`, idempotency cache, checkout locks, and rate limiter to Redis + PgBouncer for multi-worker horizontal scaling.
- [ ] **Backend + Frontend/TMA:** Push `get_admin_stats`/`get_admin_analytics` aggregations into PostgreSQL (`Asia/Tashkent`), optimize tracking with SSE/WebSockets or adaptive polling, and decouple `menu_items.total_ordered` updates from `create_order_atomic`.
- [ ] **DevOps/QA:** Reconcile live DB schema drift into clean migrations, run integration/concurrency tests against live PostgreSQL in CI, add Sentry alerting + SLA watchdog for unaccepted `new` orders.
