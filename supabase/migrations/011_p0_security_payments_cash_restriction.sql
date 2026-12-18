-- ============================================================================
-- 011: P0 Security, Payment Atomicity, Loyalty Integrity & Cash Restriction
--
-- Remediates:
--   P0-5: Deferred loyalty/order-stats settlement (only on payment_status='paid'),
--         valid_from check, parameterized LOYALTY_POINTS_VALUE, negative-safe reversal.
--   P0-6: Atomic Click & Payme payment RPCs with FOR UPDATE locks, millisecond
--         Payme timestamps, Payme -31007 delivered-order guard, cross-provider
--         double-payment prevention, 0-UZS order auto-paid handling.
--   P1-3: Strict forward-only order status FSM (transition_order_status_atomic).
--   Cash-Cancellation Restriction: Track cancelled cash orders on users,
--         atomically restrict subsequent cash checkouts, support admin override.
--   P0-4: Tightened public RLS on menu_items & categories, admin_audit_logs table.
-- ============================================================================

-- 1) Additive user columns for cash-cancellation restriction
ALTER TABLE users
  ADD COLUMN IF NOT EXISTS cash_payment_restricted BOOLEAN NOT NULL DEFAULT FALSE,
  ADD COLUMN IF NOT EXISTS cash_cancelled_count INTEGER NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS last_cash_cancelled_at TIMESTAMPTZ,
  ADD COLUMN IF NOT EXISTS cash_blocked_until TIMESTAMPTZ,
  ADD COLUMN IF NOT EXISTS cash_restricted_reason TEXT,
  ADD COLUMN IF NOT EXISTS cash_restriction_updated_by BIGINT,
  ADD COLUMN IF NOT EXISTS cash_restriction_updated_at TIMESTAMPTZ;

CREATE INDEX IF NOT EXISTS idx_users_cash_restricted
  ON users(id)
  WHERE cash_payment_restricted = TRUE;

-- 2) Additive order benefit settlement flags with idempotent historical backfill
DO $$
DECLARE
  v_had_loyalty_col BOOLEAN;
  v_had_stats_col BOOLEAN;
BEGIN
  SELECT EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_schema = 'public' AND table_name = 'orders' AND column_name = 'loyalty_points_awarded'
  ) INTO v_had_loyalty_col;

  SELECT EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_schema = 'public' AND table_name = 'orders' AND column_name = 'stats_awarded'
  ) INTO v_had_stats_col;

  IF NOT v_had_loyalty_col THEN
    ALTER TABLE orders ADD COLUMN loyalty_points_awarded BOOLEAN NOT NULL DEFAULT FALSE;
    UPDATE orders o
    SET loyalty_points_awarded = TRUE
    WHERE o.status <> 'cancelled'
      AND (
        o.payment_status = 'paid'
        OR EXISTS (
          SELECT 1 FROM loyalty_transactions lt
          WHERE lt.order_id = o.id AND lt.points > 0
        )
      );
  END IF;

  IF NOT v_had_stats_col THEN
    ALTER TABLE orders ADD COLUMN stats_awarded BOOLEAN NOT NULL DEFAULT FALSE;
    UPDATE orders
    SET stats_awarded = TRUE
    WHERE status <> 'cancelled';
  END IF;
END $$;

ALTER TABLE orders
  ADD COLUMN IF NOT EXISTS loyalty_points_awarded BOOLEAN NOT NULL DEFAULT FALSE,
  ADD COLUMN IF NOT EXISTS stats_awarded BOOLEAN NOT NULL DEFAULT FALSE,
  ADD COLUMN IF NOT EXISTS loyalty_points_refunded BOOLEAN NOT NULL DEFAULT FALSE;

-- 3) Additive millisecond timestamp columns & single-paid-tx invariant on payment_transactions
ALTER TABLE payment_transactions
  ADD COLUMN IF NOT EXISTS create_time_ms BIGINT,
  ADD COLUMN IF NOT EXISTS perform_time_ms BIGINT,
  ADD COLUMN IF NOT EXISTS cancel_time_ms BIGINT;

UPDATE payment_transactions
SET
  create_time_ms = COALESCE(create_time_ms, FLOOR(EXTRACT(EPOCH FROM created_at) * 1000)::BIGINT),
  perform_time_ms = CASE
    WHEN perform_time_ms IS NULL AND perform_time IS NOT NULL
      THEN FLOOR(EXTRACT(EPOCH FROM perform_time) * 1000)::BIGINT
    ELSE perform_time_ms
  END,
  cancel_time_ms = CASE
    WHEN cancel_time_ms IS NULL AND cancel_time IS NOT NULL
      THEN FLOOR(EXTRACT(EPOCH FROM cancel_time) * 1000)::BIGINT
    ELSE cancel_time_ms
  END
WHERE create_time_ms IS NULL
   OR (perform_time IS NOT NULL AND perform_time_ms IS NULL)
   OR (cancel_time IS NOT NULL AND cancel_time_ms IS NULL);

CREATE UNIQUE INDEX IF NOT EXISTS uq_payment_tx_paid_order
  ON payment_transactions(order_id)
  WHERE status = 'paid';

-- 4) Admin audit log table
CREATE TABLE IF NOT EXISTS admin_audit_logs (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  actor_id BIGINT,
  actor_role TEXT NOT NULL DEFAULT 'unknown',
  action TEXT NOT NULL,
  target_type TEXT,
  target_id TEXT,
  details JSONB NOT NULL DEFAULT '{}'::jsonb,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_admin_audit_logs_created
  ON admin_audit_logs(created_at DESC);

ALTER TABLE admin_audit_logs ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "admin_audit_logs_service_role" ON admin_audit_logs;
CREATE POLICY "admin_audit_logs_service_role" ON admin_audit_logs
  FOR ALL TO service_role USING (true) WITH CHECK (true);

-- 5) Tighten public RLS on menu_items & categories (hide deleted/unavailable/internal rows)
DROP POLICY IF EXISTS "Categories are viewable by everyone" ON categories;
CREATE POLICY "Categories are viewable by everyone" ON categories
  FOR SELECT USING (
    COALESCE(is_deleted, FALSE) = FALSE
    AND COALESCE(is_active, TRUE) = TRUE
  );

DROP POLICY IF EXISTS "Menu items are viewable by everyone" ON menu_items;
CREATE POLICY "Menu items are viewable by everyone" ON menu_items
  FOR SELECT USING (
    COALESCE(is_deleted, FALSE) = FALSE
    AND COALESCE(is_available, TRUE) = TRUE
  );

-- 6) Internal helper: atomically credit order stats & earned loyalty points ONCE upon paid state
CREATE OR REPLACE FUNCTION settle_paid_order_benefits(p_order_id TEXT)
RETURNS VOID
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
  v_order orders%ROWTYPE;
BEGIN
  SELECT * INTO v_order FROM orders WHERE id = p_order_id FOR UPDATE;
  IF NOT FOUND THEN
    RETURN;
  END IF;

  IF v_order.payment_status <> 'paid' OR v_order.status = 'cancelled' THEN
    RETURN;
  END IF;

  IF v_order.user_id IS NULL THEN
    RETURN;
  END IF;

  PERFORM 1 FROM users WHERE id = v_order.user_id FOR UPDATE;

  IF COALESCE(v_order.stats_awarded, FALSE) = FALSE THEN
    UPDATE users SET
      total_orders = COALESCE(total_orders, 0) + 1,
      total_spent  = COALESCE(total_spent, 0) + GREATEST(0, COALESCE(v_order.total, 0)),
      last_active  = NOW()
    WHERE id = v_order.user_id;

    UPDATE orders SET stats_awarded = TRUE WHERE id = p_order_id;
  END IF;

  IF COALESCE(v_order.loyalty_points_awarded, FALSE) = FALSE THEN
    UPDATE orders SET loyalty_points_awarded = TRUE WHERE id = p_order_id;

    IF COALESCE(v_order.loyalty_points_earned, 0) > 0 THEN
      UPDATE users SET
        loyalty_points = COALESCE(loyalty_points, 0) + v_order.loyalty_points_earned,
        last_active    = NOW()
      WHERE id = v_order.user_id;

      INSERT INTO loyalty_transactions (user_id, order_id, points, reason)
      VALUES (v_order.user_id, p_order_id, v_order.loyalty_points_earned, 'Buyurtmadan yig''ildi');
    END IF;
  END IF;
END;
$$;

REVOKE ALL ON FUNCTION settle_paid_order_benefits(TEXT) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION settle_paid_order_benefits(TEXT) TO service_role;

-- 7) Replace create_order_atomic: defer loyalty/stats until payment_status='paid',
--    enforce valid_from, LOYALTY_POINTS_VALUE, is_blocked, and cash restriction.
DO $$
DECLARE r RECORD;
BEGIN
  FOR r IN
    SELECT oid::regprocedure AS sig
    FROM pg_proc
    WHERE proname = 'create_order_atomic'
      AND pronamespace = 'public'::regnamespace
  LOOP
    EXECUTE 'DROP FUNCTION ' || r.sig;
  END LOOP;
END $$;

CREATE FUNCTION create_order_atomic(
  p_order_id              TEXT,
  p_user_id               BIGINT,
  p_items                 JSONB,
  p_subtotal              INTEGER,
  p_delivery_fee          INTEGER,
  p_discount              INTEGER,
  p_total                 INTEGER,
  p_delivery_address      TEXT,
  p_location              JSONB,
  p_note                  TEXT,
  p_coupon_code           TEXT,
  p_points_used           INTEGER,   -- UZS (multiple of p_point_value)
  p_points_earned         INTEGER,   -- points to credit AFTER payment_status = 'paid'
  p_language              TEXT,
  p_payment_method        TEXT DEFAULT 'cash',
  p_order_source          TEXT DEFAULT 'telegram',
  p_customer_name         TEXT DEFAULT NULL,
  p_customer_phone        TEXT DEFAULT NULL,
  p_point_value           INTEGER DEFAULT 10,
  p_cash_cancel_threshold INTEGER DEFAULT 1
) RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
  v_order_id         TEXT;
  v_tracking_token   UUID;
  v_day_key          TEXT;
  v_point_val        INTEGER := GREATEST(1, COALESCE(p_point_value, 10));
  v_points_uzs       INTEGER := COALESCE(p_points_used, 0);
  v_points_to_deduct INTEGER;
  v_max_points_uzs   INTEGER;
  v_remaining_uzs    INTEGER;
  v_user             users%ROWTYPE;
  v_coupon           coupons%ROWTYPE;
  v_item             JSONB;
  v_method           TEXT;
  v_source           TEXT;
  v_pay_status       TEXT;
  v_clean_coupon     TEXT := UPPER(TRIM(COALESCE(p_coupon_code, '')));
  v_cash_restricted  BOOLEAN := FALSE;
BEGIN
  IF p_items IS NULL OR jsonb_typeof(p_items) <> 'array' OR jsonb_array_length(p_items) = 0 THEN
    RETURN jsonb_build_object('success', false, 'error', 'Buyurtma tarkibi bo''sh bo''lishi mumkin emas');
  END IF;

  IF COALESCE(p_subtotal, -1) < 0 OR COALESCE(p_delivery_fee, -1) < 0 OR COALESCE(p_discount, -1) < 0 OR COALESCE(p_total, -1) < 0 THEN
    RETURN jsonb_build_object('success', false, 'error', 'Buyurtma summasi noto''g''ri');
  END IF;

  IF v_points_uzs < 0 THEN
    RETURN jsonb_build_object('success', false, 'error', 'Ball qiymati manfiy bo''lishi mumkin emas');
  END IF;

  v_points_to_deduct := FLOOR(v_points_uzs::NUMERIC / v_point_val)::INTEGER;
  v_max_points_uzs := FLOOR(p_subtotal * 0.30)::INTEGER;
  v_remaining_uzs := GREATEST(0, p_subtotal - LEAST(p_discount, p_subtotal));
  IF (v_points_to_deduct * v_point_val) > LEAST(v_max_points_uzs, v_remaining_uzs) THEN
    RETURN jsonb_build_object('success', false, 'error', 'Ball chegirmasi ruxsat etilgan limitdan oshmasligi kerak');
  END IF;

  v_method := LOWER(COALESCE(NULLIF(TRIM(p_payment_method), ''), 'cash'));
  IF v_method NOT IN ('cash', 'click', 'payme') THEN
    v_method := 'cash';
  END IF;

  v_source := LOWER(COALESCE(NULLIF(TRIM(p_order_source), ''), 'telegram'));
  IF v_source NOT IN ('telegram', 'web') THEN
    v_source := 'telegram';
  END IF;

  -- Ensure user row exists then lock for loyalty, block, and cash restriction checks
  INSERT INTO users (id, full_name, language)
  VALUES (p_user_id, COALESCE(NULLIF(TRIM(p_customer_name), ''), 'Telegram user'), COALESCE(p_language, 'uz'))
  ON CONFLICT (id) DO NOTHING;

  SELECT * INTO v_user FROM users WHERE id = p_user_id FOR UPDATE;

  IF COALESCE(v_user.is_blocked, FALSE) THEN
    RETURN jsonb_build_object('success', false, 'error', 'Sizning akkauntingiz bloklangan.', 'code', 'USER_BLOCKED');
  END IF;

  -- Auto-lift expired temporary cash block if cash_blocked_until has passed
  IF COALESCE(v_user.cash_payment_restricted, FALSE) AND v_user.cash_blocked_until IS NOT NULL AND v_user.cash_blocked_until <= NOW() THEN
    UPDATE users SET
      cash_payment_restricted = FALSE,
      cash_blocked_until = NULL,
      cash_cancelled_count = 0,
      cash_restricted_reason = NULL,
      cash_restriction_updated_at = NOW()
    WHERE id = p_user_id;
    v_user.cash_payment_restricted := FALSE;
    v_user.cash_cancelled_count := 0;
    v_user.cash_blocked_until := NULL;
  END IF;

  IF COALESCE(v_user.cash_payment_restricted, FALSE)
     AND (v_user.cash_blocked_until IS NULL OR v_user.cash_blocked_until > NOW()) THEN
    v_cash_restricted := TRUE;
  ELSIF COALESCE(p_cash_cancel_threshold, 1) > 0
        AND COALESCE(v_user.cash_cancelled_count, 0) >= p_cash_cancel_threshold THEN
    v_cash_restricted := TRUE;
  END IF;

  IF v_method = 'cash' AND v_cash_restricted THEN
    RETURN jsonb_build_object(
      'success', false,
      'code', 'CASH_PAYMENT_RESTRICTED',
      'error', 'Avvalgi naqd buyurtmani bekor qilganingiz sababli naqd to''lov cheklangan. Iltimos, Click yoki Payme orqali to''lang.'
    );
  END IF;

  IF v_points_to_deduct > 0 AND COALESCE(v_user.loyalty_points, 0) < v_points_to_deduct THEN
    RETURN jsonb_build_object('success', false, 'error', 'Ball yetarli emas');
  END IF;

  -- Lock & validate coupon atomically (including valid_from check)
  IF v_clean_coupon <> '' THEN
    SELECT * INTO v_coupon FROM coupons WHERE code = v_clean_coupon FOR UPDATE;

    IF NOT FOUND OR NOT COALESCE(v_coupon.is_active, FALSE) THEN
      RETURN jsonb_build_object('success', false, 'error', 'Kupon topilmadi yoki faol emas');
    END IF;

    IF v_coupon.valid_from IS NOT NULL AND NOW() < v_coupon.valid_from THEN
      RETURN jsonb_build_object('success', false, 'error', 'Kupon hali faollashmagan');
    END IF;

    IF v_coupon.valid_until IS NOT NULL AND NOW() > v_coupon.valid_until THEN
      RETURN jsonb_build_object('success', false, 'error', 'Kupon muddati tugagan');
    END IF;

    IF COALESCE(v_coupon.used_count, 0) >= COALESCE(v_coupon.max_uses, 0) THEN
      RETURN jsonb_build_object('success', false, 'error', 'Kupon limiti tugagan');
    END IF;

    IF p_subtotal < COALESCE(v_coupon.min_order_amount, 0) THEN
      RETURN jsonb_build_object('success', false, 'error', 'Minimal buyurtma summasiga yetmadi');
    END IF;

    IF EXISTS (
      SELECT 1 FROM coupon_usage WHERE coupon_id = v_coupon.id AND user_id = p_user_id
    ) THEN
      RETURN jsonb_build_object('success', false, 'error', 'Siz bu kuponni allaqachon ishlatgansiz');
    END IF;
  END IF;

  -- Generate order ID atomically
  IF p_order_id IS NULL OR TRIM(p_order_id) = '' THEN
    v_day_key := TO_CHAR(NOW() AT TIME ZONE 'Asia/Tashkent', 'YYMMDD');
    v_order_id := generate_daily_order_id(v_day_key);
  ELSIF p_order_id LIKE 'AUTO:%' THEN
    v_day_key := SUBSTRING(p_order_id FROM 6);
    IF v_day_key !~ '^[0-9]{6}$' THEN
      v_day_key := TO_CHAR(NOW() AT TIME ZONE 'Asia/Tashkent', 'YYMMDD');
    END IF;
    v_order_id := generate_daily_order_id(v_day_key);
  ELSE
    v_order_id := TRIM(p_order_id);
  END IF;

  -- 0-UZS fully discounted orders settle immediately without gateway capture
  v_pay_status := CASE WHEN p_total = 0 THEN 'paid' ELSE 'pending' END;

  INSERT INTO orders (
    id, user_id, items, subtotal, delivery_fee, discount, total,
    delivery_address, location, note, coupon_code,
    loyalty_points_used, loyalty_points_earned, loyalty_points_awarded,
    stats_awarded, loyalty_points_refunded,
    language, payment_method, payment_status,
    payment_confirmed_at, order_source, customer_name, customer_phone
  ) VALUES (
    v_order_id, p_user_id, p_items, p_subtotal, p_delivery_fee, p_discount, p_total,
    p_delivery_address, p_location, NULLIF(p_note, ''), NULLIF(v_clean_coupon, ''),
    v_points_to_deduct, GREATEST(0, COALESCE(p_points_earned, 0)), FALSE,
    FALSE, FALSE,
    COALESCE(p_language, 'uz'), v_method, v_pay_status,
    CASE WHEN v_pay_status = 'paid' THEN NOW() ELSE NULL END,
    v_source, NULLIF(TRIM(p_customer_name), ''), NULLIF(TRIM(p_customer_phone), '')
  )
  RETURNING tracking_token INTO v_tracking_token;

  -- Deduct spent points immediately so concurrent checkouts cannot double-spend
  UPDATE users SET
    loyalty_points = COALESCE(loyalty_points, 0) - v_points_to_deduct,
    last_active    = NOW()
  WHERE id = p_user_id;

  IF v_points_to_deduct > 0 THEN
    INSERT INTO loyalty_transactions (user_id, order_id, points, reason)
    VALUES (p_user_id, v_order_id, -v_points_to_deduct, 'Buyurtmada ishlatildi');
  END IF;

  -- Reserve coupon usage atomically (released automatically on cancel)
  IF v_clean_coupon <> '' AND v_coupon.id IS NOT NULL THEN
    UPDATE coupons SET used_count = used_count + 1 WHERE id = v_coupon.id;
    INSERT INTO coupon_usage (coupon_id, user_id, order_id)
    VALUES (v_coupon.id, p_user_id, v_order_id);
  END IF;

  -- Popularity stats
  FOR v_item IN SELECT * FROM jsonb_array_elements(p_items)
  LOOP
    UPDATE menu_items
    SET total_ordered = COALESCE(total_ordered, 0) + GREATEST(1, COALESCE((v_item->>'qty')::INTEGER, 1))
    WHERE id = (v_item->>'id')::UUID;
  END LOOP;

  -- Zero-UZS orders are already paid, so settle their benefits now
  IF v_pay_status = 'paid' THEN
    PERFORM settle_paid_order_benefits(v_order_id);
  END IF;

  RETURN jsonb_build_object(
    'success', true,
    'order_id', v_order_id,
    'tracking_token', v_tracking_token,
    'payment_status', v_pay_status
  );
EXCEPTION WHEN OTHERS THEN
  RETURN jsonb_build_object('success', false, 'error', SQLERRM);
END;
$$;

REVOKE ALL ON FUNCTION create_order_atomic(
  TEXT, BIGINT, JSONB, INTEGER, INTEGER, INTEGER, INTEGER,
  TEXT, JSONB, TEXT, TEXT, INTEGER, INTEGER, TEXT, TEXT,
  TEXT, TEXT, TEXT, INTEGER, INTEGER
) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION create_order_atomic(
  TEXT, BIGINT, JSONB, INTEGER, INTEGER, INTEGER, INTEGER,
  TEXT, JSONB, TEXT, TEXT, INTEGER, INTEGER, TEXT, TEXT,
  TEXT, TEXT, TEXT, INTEGER, INTEGER
) TO service_role;

-- 8) Internal shared cancellation helper (used by customer cancel, admin cancel, Payme refund)
CREATE OR REPLACE FUNCTION _cancel_order_locked(
  p_order_id              TEXT,
  p_reason                TEXT,
  p_penalize_cash         BOOLEAN DEFAULT FALSE,
  p_cash_cancel_threshold INTEGER DEFAULT 1,
  p_cash_block_hours      INTEGER DEFAULT 0
) RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
  v_order          orders%ROWTYPE;
  v_coupon_id      UUID;
  v_refund_used    INTEGER := 0;
  v_claw_earned    INTEGER := 0;
  v_stat_ord       INTEGER := 0;
  v_stat_spent     INTEGER := 0;
  v_cash_cnt       INTEGER := 0;
  v_now_restricted BOOLEAN := FALSE;
  v_blocked_until  TIMESTAMPTZ := NULL;
BEGIN
  SELECT * INTO v_order FROM orders WHERE id = p_order_id FOR UPDATE;
  IF NOT FOUND THEN
    RETURN jsonb_build_object('success', false, 'error', 'not_found');
  END IF;

  IF v_order.status = 'cancelled' THEN
    RETURN jsonb_build_object('success', true, 'order_id', p_order_id, 'status', 'cancelled', 'already_cancelled', true);
  END IF;

  UPDATE orders
  SET status = 'cancelled',
      updated_at = NOW()
  WHERE id = p_order_id;

  IF v_order.user_id IS NOT NULL THEN
    PERFORM 1 FROM users WHERE id = v_order.user_id FOR UPDATE;

    IF COALESCE(v_order.loyalty_points_refunded, FALSE) = FALSE THEN
      v_refund_used := GREATEST(0, COALESCE(v_order.loyalty_points_used, 0));
      v_claw_earned := CASE
        WHEN COALESCE(v_order.loyalty_points_awarded, FALSE) = TRUE
          THEN GREATEST(0, COALESCE(v_order.loyalty_points_earned, 0))
        ELSE 0
      END;
      v_stat_ord := CASE WHEN COALESCE(v_order.stats_awarded, FALSE) = TRUE THEN 1 ELSE 0 END;
      v_stat_spent := CASE
        WHEN COALESCE(v_order.stats_awarded, FALSE) = TRUE
          THEN GREATEST(0, COALESCE(v_order.total, 0))
        ELSE 0
      END;

      UPDATE users
      SET loyalty_points = COALESCE(loyalty_points, 0) + v_refund_used - v_claw_earned,
          total_orders   = GREATEST(0, COALESCE(total_orders, 0) - v_stat_ord),
          total_spent    = GREATEST(0, COALESCE(total_spent, 0) - v_stat_spent)
      WHERE id = v_order.user_id;

      UPDATE orders SET loyalty_points_refunded = TRUE WHERE id = p_order_id;

      IF v_refund_used > 0 THEN
        INSERT INTO loyalty_transactions (user_id, order_id, points, reason)
        VALUES (v_order.user_id, p_order_id, v_refund_used, p_reason);
      END IF;
      IF v_claw_earned > 0 THEN
        INSERT INTO loyalty_transactions (user_id, order_id, points, reason)
        VALUES (v_order.user_id, p_order_id, -v_claw_earned, p_reason);
      END IF;
    END IF;

    -- Apply cash-payment restriction if this was a cash order and penalization applies
    IF p_penalize_cash AND LOWER(COALESCE(v_order.payment_method, 'cash')) = 'cash' THEN
      SELECT COALESCE(cash_cancelled_count, 0) INTO v_cash_cnt
      FROM users WHERE id = v_order.user_id;

      v_cash_cnt := v_cash_cnt + 1;
      IF COALESCE(p_cash_cancel_threshold, 1) > 0 AND v_cash_cnt >= p_cash_cancel_threshold THEN
        v_now_restricted := TRUE;
        v_blocked_until := CASE
          WHEN COALESCE(p_cash_block_hours, 0) > 0
            THEN NOW() + make_interval(hours => p_cash_block_hours)
          ELSE NULL
        END;
      END IF;

      UPDATE users SET
        cash_cancelled_count = v_cash_cnt,
        last_cash_cancelled_at = NOW(),
        cash_payment_restricted = CASE WHEN v_now_restricted THEN TRUE ELSE cash_payment_restricted END,
        cash_blocked_until = CASE WHEN v_now_restricted THEN v_blocked_until ELSE cash_blocked_until END,
        cash_restricted_reason = CASE WHEN v_now_restricted THEN 'cash_order_cancelled' ELSE cash_restricted_reason END,
        cash_restriction_updated_at = CASE WHEN v_now_restricted THEN NOW() ELSE cash_restriction_updated_at END
      WHERE id = v_order.user_id;
    END IF;
  END IF;

  -- Release single-use coupon reservation atomically
  DELETE FROM coupon_usage
  WHERE order_id = p_order_id
  RETURNING coupon_id INTO v_coupon_id;

  IF v_coupon_id IS NOT NULL THEN
    UPDATE coupons
    SET used_count = GREATEST(0, used_count - 1)
    WHERE id = v_coupon_id;
  END IF;

  RETURN jsonb_build_object(
    'success', true,
    'order_id', p_order_id,
    'status', 'cancelled',
    'cash_restricted', v_now_restricted,
    'cash_blocked_until', v_blocked_until
  );
END;
$$;

REVOKE ALL ON FUNCTION _cancel_order_locked(TEXT, TEXT, BOOLEAN, INTEGER, INTEGER) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION _cancel_order_locked(TEXT, TEXT, BOOLEAN, INTEGER, INTEGER) TO service_role;

-- 9) Customer self-cancellation (cash orders trigger cash restriction check)
DROP FUNCTION IF EXISTS cancel_customer_order(TEXT, BIGINT);
DROP FUNCTION IF EXISTS cancel_customer_order(TEXT, BIGINT, INTEGER, INTEGER);

CREATE FUNCTION cancel_customer_order(
  p_order_id              TEXT,
  p_user_id               BIGINT,
  p_cash_cancel_threshold INTEGER DEFAULT 1,
  p_cash_block_hours      INTEGER DEFAULT 0
) RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
  v_order orders%ROWTYPE;
BEGIN
  SELECT * INTO v_order
  FROM orders
  WHERE id = p_order_id AND user_id = p_user_id
  FOR UPDATE;

  IF NOT FOUND THEN
    RETURN jsonb_build_object('success', false, 'error', 'not_found');
  END IF;

  IF v_order.status <> 'new' THEN
    RETURN jsonb_build_object('success', false, 'error', 'not_cancellable');
  END IF;

  -- Paid online orders require operator / gateway cancellation so funds are refunded
  IF v_order.payment_status = 'paid'
     AND LOWER(COALESCE(v_order.payment_method, 'cash')) IN ('click', 'payme')
     AND COALESCE(v_order.total, 0) > 0 THEN
    RETURN jsonb_build_object('success', false, 'error', 'paid_online_not_self_cancellable');
  END IF;

  RETURN _cancel_order_locked(
    p_order_id,
    'Buyurtma bekor qilindi',
    TRUE,
    p_cash_cancel_threshold,
    p_cash_block_hours
  );
END;
$$;

REVOKE ALL ON FUNCTION cancel_customer_order(TEXT, BIGINT, INTEGER, INTEGER) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION cancel_customer_order(TEXT, BIGINT, INTEGER, INTEGER) TO service_role;

-- 10) Admin order cancellation (blocks delivered orders; optional p_penalize_cash flag)
DROP FUNCTION IF EXISTS cancel_order_admin(TEXT);
DROP FUNCTION IF EXISTS cancel_order_admin(TEXT, BOOLEAN, INTEGER, INTEGER);

CREATE FUNCTION cancel_order_admin(
  p_order_id              TEXT,
  p_penalize_cash         BOOLEAN DEFAULT FALSE,
  p_cash_cancel_threshold INTEGER DEFAULT 1,
  p_cash_block_hours      INTEGER DEFAULT 0
) RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
  v_order orders%ROWTYPE;
BEGIN
  SELECT * INTO v_order FROM orders WHERE id = p_order_id FOR UPDATE;
  IF NOT FOUND THEN
    RETURN jsonb_build_object('success', false, 'error', 'not_found');
  END IF;

  IF v_order.status = 'cancelled' THEN
    RETURN jsonb_build_object('success', true, 'order_id', p_order_id, 'status', 'cancelled', 'already_cancelled', true);
  END IF;

  IF v_order.status = 'delivered' THEN
    RETURN jsonb_build_object('success', false, 'error', 'already_delivered');
  END IF;

  RETURN _cancel_order_locked(
    p_order_id,
    'Buyurtma admin tomonidan bekor qilindi',
    COALESCE(p_penalize_cash, FALSE),
    p_cash_cancel_threshold,
    p_cash_block_hours
  );
END;
$$;

REVOKE ALL ON FUNCTION cancel_order_admin(TEXT, BOOLEAN, INTEGER, INTEGER) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION cancel_order_admin(TEXT, BOOLEAN, INTEGER, INTEGER) TO service_role;

-- 11) Strict forward-only Order Status FSM (prevents delivered->confirmed->cancelled & concurrent overwrites)
CREATE OR REPLACE FUNCTION transition_order_status_atomic(
  p_order_id   TEXT,
  p_new_status TEXT,
  p_actor_role TEXT DEFAULT 'admin',
  p_actor_id   BIGINT DEFAULT 0
) RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
  v_order        orders%ROWTYPE;
  v_curr_rank    INTEGER;
  v_new_rank     INTEGER;
  v_new_pay_stat TEXT;
  v_pay_conf_at  TIMESTAMPTZ;
BEGIN
  IF p_new_status NOT IN ('new', 'confirmed', 'cooking', 'delivering', 'delivered', 'cancelled') THEN
    RETURN jsonb_build_object('success', false, 'error', 'invalid_status');
  END IF;

  SELECT * INTO v_order FROM orders WHERE id = p_order_id FOR UPDATE;
  IF NOT FOUND THEN
    RETURN jsonb_build_object('success', false, 'error', 'not_found');
  END IF;

  IF p_actor_role = 'courier' THEN
    IF v_order.courier_id IS NULL OR v_order.courier_id <> p_actor_id THEN
      RETURN jsonb_build_object('success', false, 'error', 'not_assigned');
    END IF;
    IF p_new_status NOT IN ('delivering', 'delivered') THEN
      RETURN jsonb_build_object('success', false, 'error', 'forbidden_transition');
    END IF;
  END IF;

  IF v_order.status = p_new_status THEN
    RETURN jsonb_build_object('success', true, 'order_id', p_order_id, 'status', v_order.status, 'unchanged', true);
  END IF;

  IF v_order.status IN ('delivered', 'cancelled') THEN
    RETURN jsonb_build_object('success', false, 'error', 'terminal_status');
  END IF;

  IF p_new_status = 'cancelled' THEN
    RETURN _cancel_order_locked(p_order_id, 'Buyurtma admin tomonidan bekor qilindi', FALSE, 1, 0);
  END IF;

  v_curr_rank := CASE v_order.status
    WHEN 'new' THEN 1
    WHEN 'confirmed' THEN 2
    WHEN 'cooking' THEN 3
    WHEN 'delivering' THEN 4
    WHEN 'delivered' THEN 5
    ELSE 99
  END;

  v_new_rank := CASE p_new_status
    WHEN 'new' THEN 1
    WHEN 'confirmed' THEN 2
    WHEN 'cooking' THEN 3
    WHEN 'delivering' THEN 4
    WHEN 'delivered' THEN 5
    ELSE 99
  END;

  IF v_new_rank < v_curr_rank THEN
    RETURN jsonb_build_object('success', false, 'error', 'backward_transition');
  END IF;

  v_new_pay_stat := v_order.payment_status;
  v_pay_conf_at := v_order.payment_confirmed_at;

  IF p_new_status = 'delivered'
     AND LOWER(COALESCE(v_order.payment_method, 'cash')) = 'cash'
     AND v_order.payment_status <> 'paid' THEN
    v_new_pay_stat := 'paid';
    v_pay_conf_at := NOW();
  END IF;

  UPDATE orders SET
    status = p_new_status,
    payment_status = v_new_pay_stat,
    payment_confirmed_at = v_pay_conf_at,
    updated_at = NOW()
  WHERE id = p_order_id;

  IF v_new_pay_stat = 'paid' THEN
    PERFORM settle_paid_order_benefits(p_order_id);
  END IF;

  RETURN jsonb_build_object('success', true, 'order_id', p_order_id, 'status', p_new_status, 'payment_status', v_new_pay_stat);
END;
$$;

REVOKE ALL ON FUNCTION transition_order_status_atomic(TEXT, TEXT, TEXT, BIGINT) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION transition_order_status_atomic(TEXT, TEXT, TEXT, BIGINT) TO service_role;

-- 12) Atomic Cash Manual Payment Confirm / Reject (disallows overriding Click/Payme webhooks)
CREATE OR REPLACE FUNCTION set_cash_payment_status_atomic(
  p_order_id       TEXT,
  p_admin_id       BIGINT,
  p_payment_status TEXT
) RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
  v_order       orders%ROWTYPE;
  v_conf_by     BIGINT := NULL;
BEGIN
  IF p_payment_status NOT IN ('paid', 'rejected') THEN
    RETURN jsonb_build_object('success', false, 'error', 'invalid_payment_status');
  END IF;

  SELECT * INTO v_order FROM orders WHERE id = p_order_id FOR UPDATE;
  IF NOT FOUND THEN
    RETURN jsonb_build_object('success', false, 'error', 'not_found');
  END IF;

  IF v_order.status = 'cancelled' THEN
    RETURN jsonb_build_object('success', false, 'error', 'order_cancelled');
  END IF;

  IF LOWER(COALESCE(v_order.payment_method, 'cash')) <> 'cash' THEN
    RETURN jsonb_build_object('success', false, 'error', 'online_payment_managed_by_gateway');
  END IF;

  IF v_order.payment_status = 'paid' AND p_payment_status = 'rejected' THEN
    RETURN jsonb_build_object('success', false, 'error', 'already_paid');
  END IF;

  IF p_admin_id > 0 AND EXISTS (SELECT 1 FROM users WHERE id = p_admin_id) THEN
    v_conf_by := p_admin_id;
  END IF;

  UPDATE orders SET
    payment_status = p_payment_status,
    payment_confirmed_by = v_conf_by,
    payment_confirmed_at = NOW(),
    updated_at = NOW()
  WHERE id = p_order_id;

  IF p_payment_status = 'paid' THEN
    PERFORM settle_paid_order_benefits(p_order_id);
  END IF;

  RETURN jsonb_build_object('success', true, 'order_id', p_order_id, 'payment_status', p_payment_status);
END;
$$;

REVOKE ALL ON FUNCTION set_cash_payment_status_atomic(TEXT, BIGINT, TEXT) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION set_cash_payment_status_atomic(TEXT, BIGINT, TEXT) TO service_role;

-- 13) Atomic Click Prepare
CREATE OR REPLACE FUNCTION prepare_click_transaction_atomic(
  p_order_id           TEXT,
  p_click_trans_id     TEXT,
  p_amount             BIGINT,
  p_merchant_prepare_id TEXT,
  p_raw_payload        JSONB DEFAULT '{}'::jsonb
) RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
  v_order       orders%ROWTYPE;
  v_existing_tx payment_transactions%ROWTYPE;
  v_other_active BOOLEAN;
  v_now_ms      BIGINT := FLOOR(EXTRACT(EPOCH FROM NOW()) * 1000)::BIGINT;
BEGIN
  SELECT * INTO v_order FROM orders WHERE id = p_order_id FOR UPDATE;
  IF NOT FOUND THEN
    RETURN jsonb_build_object('success', false, 'code', 'ORDER_NOT_FOUND');
  END IF;

  IF LOWER(COALESCE(v_order.payment_method, '')) <> 'click' THEN
    RETURN jsonb_build_object('success', false, 'code', 'PROVIDER_MISMATCH');
  END IF;

  IF v_order.status = 'cancelled' THEN
    RETURN jsonb_build_object('success', false, 'code', 'ORDER_CANCELLED');
  END IF;

  IF v_order.payment_status = 'paid' THEN
    RETURN jsonb_build_object('success', false, 'code', 'ALREADY_PAID');
  END IF;

  IF COALESCE(v_order.total, 0)::BIGINT <= 0 OR p_amount <> COALESCE(v_order.total, 0)::BIGINT THEN
    RETURN jsonb_build_object('success', false, 'code', 'INCORRECT_AMOUNT', 'expected', COALESCE(v_order.total, 0)::BIGINT);
  END IF;

  -- Check existing tx for same Click transaction_id (idempotent retry)
  SELECT * INTO v_existing_tx
  FROM payment_transactions
  WHERE provider = 'click' AND transaction_id = p_click_trans_id
  FOR UPDATE;

  IF FOUND THEN
    IF v_existing_tx.order_id <> p_order_id THEN
      RETURN jsonb_build_object('success', false, 'code', 'TX_MISMATCH');
    END IF;
    IF v_existing_tx.status = 'paid' THEN
      RETURN jsonb_build_object('success', false, 'code', 'ALREADY_PAID');
    END IF;
    IF v_existing_tx.status = 'cancelled' THEN
      RETURN jsonb_build_object('success', false, 'code', 'TX_CANCELLED');
    END IF;
    RETURN jsonb_build_object(
      'success', true,
      'merchant_prepare_id', COALESCE(v_existing_tx.merchant_prepare_id, v_existing_tx.id::TEXT)
    );
  END IF;

  -- Reject if another provider already has a paid or active Payme transaction
  SELECT EXISTS (
    SELECT 1 FROM payment_transactions
    WHERE order_id = p_order_id
      AND (status = 'paid' OR (provider = 'payme' AND status = 'created'))
  ) INTO v_other_active;

  IF v_other_active THEN
    RETURN jsonb_build_object('success', false, 'code', 'OTHER_PROVIDER_ACTIVE');
  END IF;

  -- Cancel older abandoned Click prepared attempts for this order before opening a new attempt
  UPDATE payment_transactions
  SET status = 'cancelled', cancel_reason = -1, cancel_time = NOW(), cancel_time_ms = v_now_ms, updated_at = NOW()
  WHERE order_id = p_order_id AND provider = 'click' AND status = 'prepared';

  INSERT INTO payment_transactions (
    order_id, provider, transaction_id, merchant_prepare_id,
    amount, status, create_time_ms, raw_payload
  ) VALUES (
    p_order_id, 'click', p_click_trans_id, p_merchant_prepare_id,
    p_amount, 'prepared', v_now_ms, COALESCE(p_raw_payload, '{}'::jsonb)
  );

  RETURN jsonb_build_object('success', true, 'merchant_prepare_id', p_merchant_prepare_id);
END;
$$;

REVOKE ALL ON FUNCTION prepare_click_transaction_atomic(TEXT, TEXT, BIGINT, TEXT, JSONB) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION prepare_click_transaction_atomic(TEXT, TEXT, BIGINT, TEXT, JSONB) TO service_role;

-- 14) Atomic Click Cancellation (on error < 0 in Complete/Prepare)
CREATE OR REPLACE FUNCTION cancel_click_transaction_atomic(
  p_click_trans_id TEXT,
  p_cancel_reason  INTEGER,
  p_raw_payload    JSONB DEFAULT '{}'::jsonb
) RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
  v_tx     payment_transactions%ROWTYPE;
  v_order  orders%ROWTYPE;
  v_now_ms BIGINT := FLOOR(EXTRACT(EPOCH FROM NOW()) * 1000)::BIGINT;
BEGIN
  SELECT * INTO v_tx
  FROM payment_transactions
  WHERE provider = 'click' AND transaction_id = p_click_trans_id
  FOR UPDATE;

  IF NOT FOUND THEN
    RETURN jsonb_build_object('success', false, 'code', 'TX_NOT_FOUND');
  END IF;

  SELECT * INTO v_order FROM orders WHERE id = v_tx.order_id FOR UPDATE;

  IF v_tx.status = 'paid' THEN
    RETURN jsonb_build_object('success', false, 'code', 'ALREADY_PAID');
  END IF;

  UPDATE payment_transactions
  SET status = 'cancelled',
      cancel_reason = p_cancel_reason,
      cancel_time = COALESCE(cancel_time, NOW()),
      cancel_time_ms = COALESCE(cancel_time_ms, v_now_ms),
      raw_payload = COALESCE(p_raw_payload, raw_payload),
      updated_at = NOW()
  WHERE id = v_tx.id;

  IF FOUND AND v_order.payment_status <> 'paid' THEN
    UPDATE orders
    SET payment_status = 'cancelled', updated_at = NOW()
    WHERE id = v_order.id;
  END IF;

  RETURN jsonb_build_object('success', true);
END;
$$;

REVOKE ALL ON FUNCTION cancel_click_transaction_atomic(TEXT, INTEGER, JSONB) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION cancel_click_transaction_atomic(TEXT, INTEGER, JSONB) TO service_role;

-- 15) Atomic Payme CreateTransaction
CREATE OR REPLACE FUNCTION create_payme_transaction_atomic(
  p_order_id     TEXT,
  p_trans_id     TEXT,
  p_amount_tiyin BIGINT,
  p_time_ms      BIGINT,
  p_raw_payload  JSONB DEFAULT '{}'::jsonb
) RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
  v_order        orders%ROWTYPE;
  v_tx           payment_transactions%ROWTYPE;
  v_other_tx     payment_transactions%ROWTYPE;
  v_now_ms       BIGINT := FLOOR(EXTRACT(EPOCH FROM NOW()) * 1000)::BIGINT;
  v_req_uzs      BIGINT;
  v_created_ms   BIGINT;
  v_new_id       UUID;
BEGIN
  IF p_amount_tiyin <= 0 OR (p_amount_tiyin % 100) <> 0 THEN
    RETURN jsonb_build_object('success', false, 'code', 'INVALID_AMOUNT');
  END IF;
  v_req_uzs := p_amount_tiyin / 100;

  SELECT * INTO v_tx
  FROM payment_transactions
  WHERE provider = 'payme' AND transaction_id = p_trans_id
  FOR UPDATE;

  IF FOUND THEN
    IF v_tx.order_id <> p_order_id THEN
      RETURN jsonb_build_object('success', false, 'code', 'ORDER_NOT_FOUND');
    END IF;
    IF (v_tx.amount * 100) <> p_amount_tiyin THEN
      RETURN jsonb_build_object('success', false, 'code', 'INVALID_AMOUNT');
    END IF;
    v_created_ms := COALESCE(v_tx.create_time_ms, FLOOR(EXTRACT(EPOCH FROM v_tx.created_at) * 1000)::BIGINT);

    IF v_tx.status = 'created' THEN
      IF (v_now_ms - v_created_ms) > 43200000 THEN
        UPDATE payment_transactions
        SET status = 'cancelled', cancel_reason = 4, cancel_time = NOW(), cancel_time_ms = v_now_ms, updated_at = NOW()
        WHERE id = v_tx.id;
        RETURN jsonb_build_object('success', false, 'code', 'TIMEOUT');
      END IF;
      RETURN jsonb_build_object(
        'success', true,
        'create_time', v_created_ms,
        'transaction', v_tx.id::TEXT,
        'state', 1
      );
    END IF;

    RETURN jsonb_build_object('success', false, 'code', 'UNABLE_TO_PERFORM');
  END IF;

  -- New transaction: lock order row first
  SELECT * INTO v_order FROM orders WHERE id = p_order_id FOR UPDATE;
  IF NOT FOUND THEN
    RETURN jsonb_build_object('success', false, 'code', 'ORDER_NOT_FOUND');
  END IF;

  IF v_order.status = 'cancelled' THEN
    RETURN jsonb_build_object('success', false, 'code', 'ORDER_CANCELLED');
  END IF;

  IF v_order.payment_status = 'paid' THEN
    RETURN jsonb_build_object('success', false, 'code', 'ALREADY_DONE');
  END IF;

  IF LOWER(COALESCE(v_order.payment_method, '')) <> 'payme' THEN
    RETURN jsonb_build_object('success', false, 'code', 'PROVIDER_MISMATCH');
  END IF;

  IF COALESCE(v_order.total, 0)::BIGINT <= 0 OR v_req_uzs <> COALESCE(v_order.total, 0)::BIGINT THEN
    RETURN jsonb_build_object('success', false, 'code', 'INVALID_AMOUNT');
  END IF;

  -- Check if another Payme/Click transaction is active or paid on this order
  SELECT * INTO v_other_tx
  FROM payment_transactions
  WHERE order_id = p_order_id
    AND status IN ('created', 'prepared', 'paid')
    AND transaction_id <> p_trans_id
  LIMIT 1
  FOR UPDATE;

  IF FOUND THEN
    IF v_other_tx.status = 'paid' THEN
      RETURN jsonb_build_object('success', false, 'code', 'ALREADY_DONE');
    END IF;
    RETURN jsonb_build_object('success', false, 'code', 'PENDING');
  END IF;

  v_created_ms := COALESCE(NULLIF(p_time_ms, 0), v_now_ms);
  INSERT INTO payment_transactions (
    order_id, provider, transaction_id, amount, status,
    create_time_ms, raw_payload
  ) VALUES (
    p_order_id, 'payme', p_trans_id, v_req_uzs, 'created',
    v_created_ms, COALESCE(p_raw_payload, '{}'::jsonb)
  )
  RETURNING id INTO v_new_id;

  RETURN jsonb_build_object(
    'success', true,
    'create_time', v_created_ms,
    'transaction', v_new_id::TEXT,
    'state', 1
  );
END;
$$;

REVOKE ALL ON FUNCTION create_payme_transaction_atomic(TEXT, TEXT, BIGINT, BIGINT, JSONB) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION create_payme_transaction_atomic(TEXT, TEXT, BIGINT, BIGINT, JSONB) TO service_role;

-- 16) Atomic Complete Payment (shared for Click Complete & Payme PerformTransaction)
CREATE OR REPLACE FUNCTION complete_payment_atomic(
  p_provider            TEXT,
  p_transaction_id      TEXT,
  p_expected_order_id   TEXT DEFAULT NULL,
  p_merchant_prepare_id TEXT DEFAULT NULL,
  p_expected_amount     BIGINT DEFAULT NULL,
  p_now_ms              BIGINT DEFAULT NULL,
  p_raw_payload         JSONB DEFAULT NULL
) RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
  v_tx         payment_transactions%ROWTYPE;
  v_order      orders%ROWTYPE;
  v_ms         BIGINT := COALESCE(NULLIF(p_now_ms, 0), FLOOR(EXTRACT(EPOCH FROM NOW()) * 1000)::BIGINT);
  v_created_ms BIGINT;
  v_perf_ms    BIGINT;
BEGIN
  SELECT * INTO v_tx
  FROM payment_transactions
  WHERE provider = p_provider AND transaction_id = p_transaction_id
  FOR UPDATE;

  IF NOT FOUND THEN
    RETURN jsonb_build_object('success', false, 'code', 'TX_NOT_FOUND');
  END IF;

  IF p_expected_order_id IS NOT NULL AND v_tx.order_id <> p_expected_order_id THEN
    RETURN jsonb_build_object('success', false, 'code', 'ORDER_MISMATCH');
  END IF;

  IF p_merchant_prepare_id IS NOT NULL AND COALESCE(v_tx.merchant_prepare_id, v_tx.id::TEXT) <> p_merchant_prepare_id THEN
    RETURN jsonb_build_object('success', false, 'code', 'PREPARE_MISMATCH');
  END IF;

  IF p_expected_amount IS NOT NULL AND v_tx.amount <> p_expected_amount THEN
    RETURN jsonb_build_object('success', false, 'code', 'INCORRECT_AMOUNT');
  END IF;

  SELECT * INTO v_order FROM orders WHERE id = v_tx.order_id FOR UPDATE;
  IF NOT FOUND THEN
    RETURN jsonb_build_object('success', false, 'code', 'ORDER_NOT_FOUND');
  END IF;

  -- Idempotent replay on already-paid transaction
  IF v_tx.status = 'paid' THEN
    v_perf_ms := COALESCE(v_tx.perform_time_ms, FLOOR(EXTRACT(EPOCH FROM COALESCE(v_tx.perform_time, NOW())) * 1000)::BIGINT);
    RETURN jsonb_build_object(
      'success', true,
      'already_paid', true,
      'transaction', v_tx.id::TEXT,
      'perform_time', v_perf_ms,
      'merchant_prepare_id', COALESCE(v_tx.merchant_prepare_id, v_tx.id::TEXT),
      'order_id', v_order.id
    );
  END IF;

  IF v_tx.status IN ('cancelled', 'failed') THEN
    RETURN jsonb_build_object('success', false, 'code', 'TX_CANCELLED');
  END IF;

  IF p_provider = 'payme' THEN
    IF v_tx.status <> 'created' THEN
      RETURN jsonb_build_object('success', false, 'code', 'UNABLE_TO_PERFORM');
    END IF;
    v_created_ms := COALESCE(v_tx.create_time_ms, FLOOR(EXTRACT(EPOCH FROM v_tx.created_at) * 1000)::BIGINT);
    IF (v_ms - v_created_ms) > 43200000 THEN
      UPDATE payment_transactions
      SET status = 'cancelled', cancel_reason = 4, cancel_time = NOW(), cancel_time_ms = v_ms, updated_at = NOW()
      WHERE id = v_tx.id;
      RETURN jsonb_build_object('success', false, 'code', 'TIMEOUT');
    END IF;
  END IF;

  IF v_order.status = 'cancelled' THEN
    RETURN jsonb_build_object('success', false, 'code', 'ORDER_CANCELLED');
  END IF;

  IF v_order.payment_status = 'paid' THEN
    RETURN jsonb_build_object('success', false, 'code', 'ALREADY_PAID');
  END IF;

  IF LOWER(COALESCE(v_order.payment_method, '')) <> p_provider THEN
    RETURN jsonb_build_object('success', false, 'code', 'PROVIDER_MISMATCH');
  END IF;

  UPDATE payment_transactions
  SET status = 'paid',
      perform_time = NOW(),
      perform_time_ms = v_ms,
      raw_payload = COALESCE(p_raw_payload, raw_payload),
      updated_at = NOW()
  WHERE id = v_tx.id;

  UPDATE orders
  SET payment_status = 'paid',
      payment_method = p_provider,
      payment_confirmed_at = NOW(),
      updated_at = NOW()
  WHERE id = v_order.id;

  PERFORM settle_paid_order_benefits(v_order.id);

  RETURN jsonb_build_object(
    'success', true,
    'already_paid', false,
    'transaction', v_tx.id::TEXT,
    'perform_time', v_ms,
    'merchant_prepare_id', COALESCE(v_tx.merchant_prepare_id, v_tx.id::TEXT),
    'order_id', v_order.id
  );
END;
$$;

REVOKE ALL ON FUNCTION complete_payment_atomic(TEXT, TEXT, TEXT, TEXT, BIGINT, BIGINT, JSONB) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION complete_payment_atomic(TEXT, TEXT, TEXT, TEXT, BIGINT, BIGINT, JSONB) TO service_role;

-- 17) Atomic Payme CancelTransaction (returns COULD_NOT_CANCEL for delivered paid orders,
--     and stops order + reverses loyalty/coupons if refunding a paid order)
CREATE OR REPLACE FUNCTION cancel_payme_transaction_atomic(
  p_trans_id TEXT,
  p_reason   INTEGER,
  p_now_ms   BIGINT DEFAULT NULL
) RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
  v_tx        payment_transactions%ROWTYPE;
  v_order     orders%ROWTYPE;
  v_ms        BIGINT := COALESCE(NULLIF(p_now_ms, 0), FLOOR(EXTRACT(EPOCH FROM NOW()) * 1000)::BIGINT);
  v_state     INTEGER;
  v_cancel_ms BIGINT;
  v_was_paid  BOOLEAN := FALSE;
BEGIN
  SELECT * INTO v_tx
  FROM payment_transactions
  WHERE provider = 'payme' AND transaction_id = p_trans_id
  FOR UPDATE;

  IF NOT FOUND THEN
    RETURN jsonb_build_object('success', false, 'code', 'TX_NOT_FOUND');
  END IF;

  SELECT * INTO v_order FROM orders WHERE id = v_tx.order_id FOR UPDATE;

  IF v_tx.status = 'cancelled' THEN
    v_cancel_ms := COALESCE(v_tx.cancel_time_ms, FLOOR(EXTRACT(EPOCH FROM COALESCE(v_tx.cancel_time, NOW())) * 1000)::BIGINT);
    v_state := CASE WHEN COALESCE(v_tx.perform_time_ms, 0) > 0 OR v_tx.perform_time IS NOT NULL THEN -2 ELSE -1 END;
    RETURN jsonb_build_object(
      'success', true,
      'already_cancelled', true,
      'transaction', v_tx.id::TEXT,
      'cancel_time', v_cancel_ms,
      'state', v_state,
      'order_id', v_tx.order_id,
      'was_paid', false
    );
  END IF;

  v_was_paid := (v_tx.status = 'paid');

  -- Official Payme rule -31007: cannot cancel/refund a completed transaction if order already delivered
  IF v_was_paid AND FOUND AND v_order.status = 'delivered' THEN
    RETURN jsonb_build_object('success', false, 'code', 'COULD_NOT_CANCEL');
  END IF;

  v_state := CASE WHEN v_was_paid THEN -2 ELSE -1 END;

  UPDATE payment_transactions
  SET status = 'cancelled',
      cancel_reason = p_reason,
      cancel_time = NOW(),
      cancel_time_ms = v_ms,
      updated_at = NOW()
  WHERE id = v_tx.id;

  IF FOUND THEN
    IF v_was_paid THEN
      UPDATE orders SET payment_status = 'cancelled', updated_at = NOW() WHERE id = v_order.id;
      IF v_order.status <> 'cancelled' THEN
        PERFORM _cancel_order_locked(v_order.id, 'Payme to''lovi bekor qilindi', FALSE, 1, 0);
      END IF;
    ELSIF v_order.payment_status <> 'paid' THEN
      UPDATE orders SET payment_status = 'cancelled', updated_at = NOW() WHERE id = v_order.id;
    END IF;
  END IF;

  RETURN jsonb_build_object(
    'success', true,
    'already_cancelled', false,
    'transaction', v_tx.id::TEXT,
    'cancel_time', v_ms,
    'state', v_state,
    'order_id', v_tx.order_id,
    'was_paid', v_was_paid
  );
END;
$$;

REVOKE ALL ON FUNCTION cancel_payme_transaction_atomic(TEXT, INTEGER, BIGINT) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION cancel_payme_transaction_atomic(TEXT, INTEGER, BIGINT) TO service_role;

-- 18) Admin User Cash Restriction Control + Audit Log
CREATE OR REPLACE FUNCTION set_user_cash_restriction_atomic(
  p_user_id     BIGINT,
  p_restricted  BOOLEAN,
  p_admin_id    BIGINT DEFAULT 0,
  p_admin_role  TEXT DEFAULT 'admin',
  p_reason      TEXT DEFAULT NULL,
  p_block_hours INTEGER DEFAULT 0
) RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
  v_user users%ROWTYPE;
  v_until TIMESTAMPTZ := NULL;
BEGIN
  SELECT * INTO v_user FROM users WHERE id = p_user_id FOR UPDATE;
  IF NOT FOUND THEN
    RETURN jsonb_build_object('success', false, 'error', 'not_found');
  END IF;

  IF p_restricted AND COALESCE(p_block_hours, 0) > 0 THEN
    v_until := NOW() + make_interval(hours => p_block_hours);
  END IF;

  UPDATE users SET
    cash_payment_restricted = p_restricted,
    cash_cancelled_count = CASE WHEN p_restricted THEN COALESCE(cash_cancelled_count, 0) ELSE 0 END,
    cash_blocked_until = CASE WHEN p_restricted THEN v_until ELSE NULL END,
    cash_restricted_reason = CASE WHEN p_restricted THEN COALESCE(NULLIF(TRIM(p_reason), ''), 'admin_manual') ELSE NULL END,
    cash_restriction_updated_by = CASE WHEN p_admin_id > 0 THEN p_admin_id ELSE NULL END,
    cash_restriction_updated_at = NOW()
  WHERE id = p_user_id;

  INSERT INTO admin_audit_logs (actor_id, actor_role, action, target_type, target_id, details)
  VALUES (
    p_admin_id,
    COALESCE(NULLIF(TRIM(p_admin_role), ''), 'admin'),
    CASE WHEN p_restricted THEN 'cash_restrict' ELSE 'cash_unrestrict' END,
    'user',
    p_user_id::TEXT,
    jsonb_build_object('reason', p_reason, 'block_hours', p_block_hours, 'blocked_until', v_until)
  );

  RETURN jsonb_build_object(
    'success', true,
    'user_id', p_user_id,
    'cash_payment_restricted', p_restricted,
    'cash_blocked_until', v_until
  );
END;
$$;

REVOKE ALL ON FUNCTION set_user_cash_restriction_atomic(BIGINT, BOOLEAN, BIGINT, TEXT, TEXT, INTEGER) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION set_user_cash_restriction_atomic(BIGINT, BOOLEAN, BIGINT, TEXT, TEXT, INTEGER) TO service_role;

-- 19) Stale Unpaid Online Order Reaper (releases coupon/points from abandoned Click/Payme checkouts)
CREATE OR REPLACE FUNCTION expire_stale_pending_orders(p_ttl_minutes INTEGER DEFAULT 30)
RETURNS INTEGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
  v_ttl   INTEGER := GREATEST(5, COALESCE(p_ttl_minutes, 30));
  v_rec   RECORD;
  v_count INTEGER := 0;
BEGIN
  FOR v_rec IN
    SELECT o.id
    FROM orders o
    WHERE o.status = 'new'
      AND o.payment_method IN ('click', 'payme')
      AND o.payment_status = 'pending'
      AND COALESCE(o.total, 0) > 0
      AND o.created_at < NOW() - make_interval(mins => v_ttl)
      AND NOT EXISTS (
        SELECT 1 FROM payment_transactions pt
        WHERE pt.order_id = o.id AND pt.status = 'paid'
      )
    ORDER BY o.created_at ASC
    LIMIT 50
    FOR UPDATE OF o SKIP LOCKED
  LOOP
    PERFORM _cancel_order_locked(v_rec.id, 'To''lov muddati tugadi (avtomatik bekor)', FALSE, 1, 0);
    UPDATE orders SET payment_status = 'cancelled', updated_at = NOW() WHERE id = v_rec.id AND payment_status = 'pending';
    UPDATE payment_transactions
      SET status = 'cancelled', cancel_reason = -1, cancel_time = COALESCE(cancel_time, NOW()), updated_at = NOW()
      WHERE order_id = v_rec.id AND status IN ('created', 'prepared');
    v_count := v_count + 1;
  END LOOP;

  RETURN v_count;
END;
$$;

REVOKE ALL ON FUNCTION expire_stale_pending_orders(INTEGER) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION expire_stale_pending_orders(INTEGER) TO service_role;
