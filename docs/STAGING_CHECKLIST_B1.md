# Phase B1 Manual Staging Verification Checklist

Run this checklist against a **staging** database and staging backend instance before enabling Phase C web checkout. Replace shell variables (`$BASE_URL`, `$DB_URL`, etc.) with staging values only.

---

## 0. Environment Preconditions

```bash
export BASE_URL="https://staging-api.example.com"
export WEB_JWT_SECRET="<at-least-32-byte-random-secret>"
export ADMIN_PIN="<staging-admin-pin>"
export ITEM_ID="<uuid-of-an-available-menu-item>"
export COUPON_CODE="<active-staging-coupon-code>"
```

Check fail-closed behavior with a short/missing secret (local or disposable staging env):

```bash
# With WEB_JWT_SECRET unset or shorter than 32 bytes, web auth endpoints must return HTTP 503
curl -i -sS -X POST "$BASE_URL/api/web/auth/start" \
  -H "Content-Type: application/json" \
  -d '{"phone":"+998901234567","customer_name":"Test","lang":"uz"}'
```

---

## 1. Pre-Migration & Migration `010_web_ordering.sql` SQL Checks

> **Important:** `010_web_ordering.sql` calls `generate_daily_order_id(TEXT)`, which is defined in `supabase/migrations/009_security_and_performance.sql` (not in `008`). Verify `009` is already deployed before applying `010`.

```sql
-- 1A. Confirm pre-010 functions exist (009 must be applied first)
SELECT proname, oid::regprocedure AS signature
FROM pg_proc
WHERE pronamespace = 'public'::regnamespace
  AND proname IN ('generate_daily_order_id', 'create_order_atomic', 'cancel_order_admin', 'cancel_customer_order')
ORDER BY proname, signature;
```

Apply `supabase/migrations/010_web_ordering.sql`, then run:

```sql
-- 1B. Confirm ONLY ONE overload of create_order_atomic exists (18 parameters, no 15-arg duplicate)
SELECT
  oid::regprocedure AS signature,
  pronargs,
  proargdefaults IS NOT NULL AS has_defaults
FROM pg_proc
WHERE pronamespace = 'public'::regnamespace
  AND proname = 'create_order_atomic';
-- Expected: exactly 1 row, pronargs = 18.

-- 1C. Confirm additive columns, indexes, constraint, and RLS on web_auth_nonces
SELECT column_name, data_type, is_nullable
FROM information_schema.columns
WHERE table_schema = 'public'
  AND table_name = 'orders'
  AND column_name IN ('tracking_token', 'order_source', 'customer_name', 'customer_phone')
ORDER BY column_name;

SELECT relrowsecurity
FROM pg_class
WHERE relnamespace = 'public'::regnamespace AND relname = 'web_auth_nonces';
-- Expected: relrowsecurity = true

SELECT policyname, roles, cmd
FROM pg_policies
WHERE schemaname = 'public' AND tablename = 'web_auth_nonces';
-- Expected: web_auth_nonces_service_role for {service_role}, ALL.
```

---

## 2. Public Storefront Config Check

```bash
curl -sS "$BASE_URL/api/public/config" | jq .
```

Confirm:
- Contacts, branches, delivery fee, `loyalty`, `payment_methods`, and `auth` match `.env` / backend settings.
- Zero Click/Payme merchant secrets or Supabase keys appear in the JSON output.

---

## 3. Nonce Single-Use & Expiry (`POST /api/web/auth/start` + `GET /api/web/auth/status`)

### 3A. Start verification and poll `pending`

```bash
AUTH_START=$(curl -sS -X POST "$BASE_URL/api/web/auth/start" \
  -H "Content-Type: application/json" \
  -d '{"phone":"+998901234567","customer_name":"Staging User","lang":"uz"}')
echo "$AUTH_START" | jq .

export NONCE=$(echo "$AUTH_START" | jq -r '.nonce')
export POLL_SECRET=$(echo "$AUTH_START" | jq -r '.poll_secret')
export BOT_URL=$(echo "$AUTH_START" | jq -r '.bot_url')

curl -sS "$BASE_URL/api/web/auth/status?nonce=$NONCE" \
  -H "X-Poll-Secret: $POLL_SECRET" | jq .
# Expected: {"status": "pending"}
```

### 3B. Complete verification in Telegram staging bot & exchange for JWT

Open `$BOT_URL` in Telegram with staging test account (`+998901234567`), share contact, then poll once:

```bash
AUTH_DONE=$(curl -sS "$BASE_URL/api/web/auth/status?nonce=$NONCE" \
  -H "X-Poll-Secret: $POLL_SECRET")
echo "$AUTH_DONE" | jq .
export WEB_JWT=$(echo "$AUTH_DONE" | jq -r '.token')
# Expected: status = "verified", non-empty JWT token.
```

### 3C. Confirm single-use consumption (replay must fail)

```bash
# Re-polling the already consumed nonce must fail (HTTP 410)
curl -i -sS "$BASE_URL/api/web/auth/status?nonce=$NONCE" \
  -H "X-Poll-Secret: $POLL_SECRET"

# Sending the same /start web_<NONCE> again in Telegram bot must reject as already used.
```

```sql
-- Check consumed_at & status in DB
SELECT nonce_hash, status, used_by_user_id, consumed_at, expires_at
FROM web_auth_nonces
ORDER BY created_at DESC
LIMIT 5;
```

### 3D. Confirm expiry check

Start a second nonce (`$NONCE_EXP` / `$POLL_EXP`), expire it in SQL, and verify status returns expired (`410`):

```sql
UPDATE web_auth_nonces
SET expires_at = NOW() - INTERVAL '1 minute'
WHERE status = 'pending'
  AND created_at = (SELECT MAX(created_at) FROM web_auth_nonces);
```

```bash
curl -i -sS "$BASE_URL/api/web/auth/status?nonce=$NONCE_EXP" \
  -H "X-Poll-Secret: $POLL_EXP"
# Expected: HTTP 410 {"status":"expired", ...}
```

### 3E. Confirm cross-scope rejection

```bash
# Web customer JWT must NOT grant access to admin endpoints (expected HTTP 401)
curl -i -sS "$BASE_URL/api/admin/stats" \
  -H "Authorization: Bearer $WEB_JWT"
```

---

## 4. Mini App Order Regression Check (15-arg RPC & `telegram` source)

Using a valid Telegram WebApp `initData` string (`$TG_INIT_DATA`):

```bash
TG_ORDER=$(curl -sS -X POST "$BASE_URL/api/orders" \
  -H "Content-Type: application/json" \
  -H "X-TG-Init-Data: $TG_INIT_DATA" \
  -H "Idempotency-Key: staging-tg-$(date +%s)" \
  -d "{
    \"items\":[{\"id\":\"$ITEM_ID\",\"qty\":1}],
    \"fulfillment_mode\":\"delivery\",
    \"delivery_address\":\"Toshkent, Chilonzor 5-kvartal, 12-uy\",
    \"payment_method\":\"cash\",
    \"language\":\"uz\"
  }")
echo "$TG_ORDER" | jq .
export TG_ORDER_ID=$(echo "$TG_ORDER" | jq -r '.order_id // .order.id')
```

```sql
SELECT id, user_id, order_source, tracking_token, payment_method, subtotal, delivery_fee, total
FROM orders
WHERE id = '<TG_ORDER_ID>';
-- Expected: order_source = 'telegram', tracking_token IS NOT NULL.
```

---

## 5. Loyalty 30% Cap & Coupon Quote Check (`POST /api/web/quote`)

Ensure test user has sufficient `loyalty_points` (e.g. `10000` points = `100,000` UZS value) in staging DB, and pick a subtotal where `floor(subtotal * 0.30) < user_points * 10`.

```bash
curl -sS -X POST "$BASE_URL/api/web/quote" \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer $WEB_JWT" \
  -d "{
    \"items\":[{\"id\":\"$ITEM_ID\",\"qty\":2}],
    \"fulfillment_mode\":\"delivery\",
    \"coupon_code\":\"$COUPON_CODE\",
    \"use_points\":true,
    \"requested_points\":999999
  }" | jq .
```

Confirm:
- `points_used_uzs <= floor(subtotal * 0.30)` and `points_used_uzs % 10 == 0`.
- `points_earned == floor(subtotal / 1000)`.
- `total == max(0, subtotal - coupon_discount - points_used_uzs) + delivery_fee`.

Verify DB RPC guard rejects forged over-cap points directly (`> 30%`):

```sql
-- Must return {"success": false, "error": "Ball chegirmasi 30% dan oshmasligi kerak"}
SELECT create_order_atomic(
  'AUTO:' || TO_CHAR(NOW() AT TIME ZONE 'Asia/Tashkent', 'YYMMDD'),
  <TEST_TELEGRAM_USER_ID>,
  '[{"id":"00000000-0000-0000-0000-000000000000","qty":1,"price":50000}]'::jsonb,
  50000, 15000, 0, 50000,
  'Test address', '{}'::jsonb, '', NULL,
  20000, -- > 30% of 50,000 (max 15,000)
  50, 'uz', 'cash', 'web', 'Test', '+998901234567'
);
```

---

## 6. Web Order Creation, Idempotency & Coupon Single-Use

### 6A. Create web order with coupon & loyalty points

```bash
IDEM="staging-web-$(date +%s)"
WEB_ORDER=$(curl -sS -X POST "$BASE_URL/api/web/orders" \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer $WEB_JWT" \
  -H "Idempotency-Key: $IDEM" \
  -d "{
    \"items\":[{\"id\":\"$ITEM_ID\",\"qty\":2}],
    \"fulfillment_mode\":\"delivery\",
    \"delivery_address\":\"Toshkent, Amir Temur shoh ko'chasi 15\",
    \"coupon_code\":\"$COUPON_CODE\",
    \"use_points\":true,
    \"payment_method\":\"cash\",
    \"customer_name\":\"Staging Web Customer\",
    \"note\":\"Staging test order\",
    \"language\":\"uz\"
  }")
echo "$WEB_ORDER" | jq .

export WEB_ORDER_ID=$(echo "$WEB_ORDER" | jq -r '.order.id')
export TRACKING_TOKEN=$(echo "$WEB_ORDER" | jq -r '.order.tracking_token')

# Idempotency replay with same key must return the exact same order without double-charging
curl -sS -X POST "$BASE_URL/api/web/orders" \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer $WEB_JWT" \
  -H "Idempotency-Key: $IDEM" \
  -d "{
    \"items\":[{\"id\":\"$ITEM_ID\",\"qty\":2}],
    \"fulfillment_mode\":\"delivery\",
    \"delivery_address\":\"Toshkent, Amir Temur shoh ko'chasi 15\",
    \"coupon_code\":\"$COUPON_CODE\",
    \"use_points\":true,
    \"payment_method\":\"cash\",
    \"language\":\"uz\"
  }" | jq '.order.id'
```

### 6B. Attempt second order with the SAME coupon (must fail)

```bash
curl -i -sS -X POST "$BASE_URL/api/web/orders" \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer $WEB_JWT" \
  -H "Idempotency-Key: staging-web-dup-$(date +%s)" \
  -d "{
    \"items\":[{\"id\":\"$ITEM_ID\",\"qty\":2}],
    \"fulfillment_mode\":\"pickup\",
    \"coupon_code\":\"$COUPON_CODE\",
    \"payment_method\":\"cash\",
    \"language\":\"uz\"
  }"
# Expected: HTTP 400 (coupon already used)
```

```sql
SELECT id, order_source, tracking_token, customer_name, customer_phone, coupon_code, loyalty_points_used, loyalty_points_earned, total
FROM orders
WHERE id = '<WEB_ORDER_ID>';

SELECT * FROM coupon_usage WHERE order_id = '<WEB_ORDER_ID>';
SELECT code, used_count, max_uses FROM coupons WHERE code = UPPER('<COUPON_CODE>');
SELECT user_id, order_id, points, reason FROM loyalty_transactions WHERE order_id = '<WEB_ORDER_ID>' ORDER BY created_at;
```

---

## 7. Tracking Token Check (Zero PII Leakage)

```bash
# Unauthenticated tracking-token lookup (MUST omit PII fields)
curl -sS "$BASE_URL/api/web/orders/$WEB_ORDER_ID/status?token=$TRACKING_TOKEN" | jq .
```

Confirm response includes `id`, `status`, `fulfillment_mode`, `items`, `subtotal`, `delivery_fee`, `discount`, `total`, `payment_method`, `payment_status`, `order_source`, and **DOES NOT CONTAIN** `delivery_address`, `location`, `customer_name`, `customer_phone`, or `note`.

```bash
# Wrong tracking token must be rejected (HTTP 403)
curl -i -sS "$BASE_URL/api/web/orders/$WEB_ORDER_ID/status?token=00000000-0000-0000-0000-000000000000"

# Authenticated owner lookup INCLUDES PII fields
curl -sS "$BASE_URL/api/web/orders/$WEB_ORDER_ID/status" \
  -H "Authorization: Bearer $WEB_JWT" | jq '{id, status, customer_phone, delivery_address}'
```

---

## 8. Cancel Reversal Check (`POST /api/web/orders/{id}/cancel`)

Cancel `$WEB_ORDER_ID` while its status is still `new`:

```bash
# Snapshot user balance BEFORE cancel
curl -sS "$BASE_URL/api/web/user/profile" -H "Authorization: Bearer $WEB_JWT" | jq '{loyalty_points, total_orders, total_spent}'

# Cancel web order
curl -sS -X POST "$BASE_URL/api/web/orders/$WEB_ORDER_ID/cancel" \
  -H "Authorization: Bearer $WEB_JWT" | jq .

# Verify user balance AFTER cancel
curl -sS "$BASE_URL/api/web/user/profile" -H "Authorization: Bearer $WEB_JWT" | jq '{loyalty_points, total_orders, total_spent}'
```

```sql
-- Confirm atomic reversal in DB:
SELECT status FROM orders WHERE id = '<WEB_ORDER_ID>';
-- Expected: 'cancelled'

SELECT user_id, order_id, points, reason
FROM loyalty_transactions
WHERE order_id = '<WEB_ORDER_ID>'
ORDER BY created_at;
-- Expected: paired opposite rows summing to 0 for this order.

SELECT * FROM coupon_usage WHERE order_id = '<WEB_ORDER_ID>';
-- Expected: 0 rows (deleted on cancel).

SELECT code, used_count FROM coupons WHERE code = UPPER('<COUPON_CODE>');
-- Expected: used_count decremented back by 1.
```

---

## 9. Optional Rollback Verification (Staging Only)

After testing, verify `supabase/migrations/010_web_ordering_rollback.sql` cleanly restores the exact 15-parameter `create_order_atomic` signature from `009`:

```sql
SELECT oid::regprocedure AS signature, pronargs
FROM pg_proc
WHERE pronamespace = 'public'::regnamespace AND proname = 'create_order_atomic';
-- Expected after rollback: 1 row, pronargs = 15.
```
