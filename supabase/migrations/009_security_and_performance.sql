-- ============================================================================
-- 009: Security, Concurrency, and Integrity Hardening
--
-- Fixes:
--   1. Atomic daily order ID sequence table (eliminates concurrent checkout ID collisions)
--   2. Server-side validation inside create_order_atomic (non-empty items, non-negative
--      totals/points, 30% loyalty cap, atomic coupon lock & single-use enforcement)
--   3. Atomic cancel_order_admin RPC (restores points, user stats, and coupon usage)
--   4. RLS lockdown on system_settings, product_code_sequences, order_daily_sequences
--      so anon clients cannot query Click/Payme secrets directly via Supabase REST
--   5. Composite indexes for analytics, order lists, and courier queries
-- ============================================================================

-- 1) Atomic daily order sequence table
CREATE TABLE IF NOT EXISTS order_daily_sequences (
  day_key TEXT PRIMARY KEY,
  next_value INTEGER NOT NULL DEFAULT 1
);

-- Seed/sync with any existing YYMMDD-NNN orders
INSERT INTO order_daily_sequences (day_key, next_value)
SELECT
  SPLIT_PART(id, '-', 1) AS day_key,
  MAX((SPLIT_PART(id, '-', 2))::INTEGER) + 1 AS next_value
FROM orders
WHERE id ~ '^[0-9]{6}-[0-9]+$'
GROUP BY SPLIT_PART(id, '-', 1)
ON CONFLICT (day_key) DO UPDATE
  SET next_value = GREATEST(order_daily_sequences.next_value, EXCLUDED.next_value);

CREATE OR REPLACE FUNCTION generate_daily_order_id(p_day_key TEXT)
RETURNS TEXT
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
  v_seq INTEGER;
  v_order_id TEXT;
BEGIN
  INSERT INTO order_daily_sequences (day_key, next_value)
  VALUES (p_day_key, 1)
  ON CONFLICT (day_key) DO NOTHING;

  LOOP
    UPDATE order_daily_sequences
    SET next_value = next_value + 1
    WHERE day_key = p_day_key
    RETURNING next_value - 1 INTO v_seq;

    v_order_id := p_day_key || '-' || LPAD(v_seq::TEXT, 3, '0');
    EXIT WHEN NOT EXISTS (SELECT 1 FROM orders WHERE id = v_order_id);
  END LOOP;

  RETURN v_order_id;
END;
$$;

REVOKE ALL ON FUNCTION generate_daily_order_id(TEXT) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION generate_daily_order_id(TEXT) TO service_role;

-- 2) Harden create_order_atomic RPC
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
  p_order_id         TEXT,
  p_user_id          BIGINT,
  p_items            JSONB,
  p_subtotal         INTEGER,
  p_delivery_fee     INTEGER,
  p_discount         INTEGER,
  p_total            INTEGER,
  p_delivery_address TEXT,
  p_location         JSONB,
  p_note             TEXT,
  p_coupon_code      TEXT,
  p_points_used      INTEGER,   -- UZS (multiple of 10; 1 point = 10 UZS)
  p_points_earned    INTEGER,   -- points
  p_language         TEXT,
  p_payment_method   TEXT DEFAULT 'cash'
) RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
  v_order_id         TEXT;
  v_day_key          TEXT;
  v_points_uzs       INTEGER := COALESCE(p_points_used, 0);
  v_points_to_deduct INTEGER;
  v_max_points_uzs   INTEGER;
  v_balance          INTEGER;
  v_coupon           coupons%ROWTYPE;
  v_item             JSONB;
  v_method           TEXT;
  v_clean_coupon     TEXT := UPPER(TRIM(COALESCE(p_coupon_code, '')));
BEGIN
  -- Validate basic invariants
  IF p_items IS NULL OR jsonb_typeof(p_items) <> 'array' OR jsonb_array_length(p_items) = 0 THEN
    RETURN jsonb_build_object('success', false, 'error', 'Buyurtma tarkibi bo''sh bo''lishi mumkin emas');
  END IF;

  IF COALESCE(p_subtotal, -1) < 0 OR COALESCE(p_delivery_fee, -1) < 0 OR COALESCE(p_discount, -1) < 0 OR COALESCE(p_total, -1) < 0 THEN
    RETURN jsonb_build_object('success', false, 'error', 'Buyurtma summasi noto''g''ri');
  END IF;

  IF v_points_uzs < 0 THEN
    RETURN jsonb_build_object('success', false, 'error', 'Ball qiymati manfiy bo''lishi mumkin emas');
  END IF;

  v_points_to_deduct := FLOOR(v_points_uzs / 10.0)::INTEGER;
  v_max_points_uzs := FLOOR(p_subtotal * 0.30)::INTEGER;
  IF (v_points_to_deduct * 10) > v_max_points_uzs THEN
    RETURN jsonb_build_object('success', false, 'error', 'Ball chegirmasi 30% dan oshmasligi kerak');
  END IF;

  -- Payment method check
  v_method := LOWER(COALESCE(NULLIF(TRIM(p_payment_method), ''), 'cash'));
  IF v_method NOT IN ('cash', 'click', 'payme') THEN
    v_method := 'cash';
  END IF;

  -- Determine order_id atomically when AUTO:<YYMMDD> or empty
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

  -- Ensure user exists
  INSERT INTO users (id, full_name, language)
  VALUES (p_user_id, 'Telegram user', COALESCE(p_language, 'uz'))
  ON CONFLICT (id) DO NOTHING;

  -- Lock user row for loyalty check & update
  SELECT loyalty_points INTO v_balance
  FROM users WHERE id = p_user_id FOR UPDATE;

  IF v_points_to_deduct > 0 AND COALESCE(v_balance, 0) < v_points_to_deduct THEN
    RETURN jsonb_build_object('success', false, 'error', 'Ball yetarli emas');
  END IF;

  -- Lock & validate coupon atomically before inserting order
  IF v_clean_coupon <> '' THEN
    SELECT * INTO v_coupon
    FROM coupons
    WHERE code = v_clean_coupon
    FOR UPDATE;

    IF NOT FOUND OR NOT COALESCE(v_coupon.is_active, FALSE) THEN
      RETURN jsonb_build_object('success', false, 'error', 'Kupon topilmadi yoki faol emas');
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
      SELECT 1 FROM coupon_usage
      WHERE coupon_id = v_coupon.id AND user_id = p_user_id
    ) THEN
      RETURN jsonb_build_object('success', false, 'error', 'Siz bu kuponni allaqachon ishlatgansiz');
    END IF;
  END IF;

  -- Insert order
  INSERT INTO orders (
    id, user_id, items, subtotal, delivery_fee, discount, total,
    delivery_address, location, note, coupon_code,
    loyalty_points_used, loyalty_points_earned, language, payment_method,
    payment_status
  ) VALUES (
    v_order_id, p_user_id, p_items, p_subtotal, p_delivery_fee, p_discount, p_total,
    p_delivery_address, p_location, NULLIF(p_note, ''), NULLIF(v_clean_coupon, ''),
    v_points_to_deduct, GREATEST(0, COALESCE(p_points_earned, 0)), COALESCE(p_language, 'uz'),
    v_method, 'pending'
  );

  -- Update user stats & loyalty balance
  UPDATE users SET
    loyalty_points = GREATEST(0, COALESCE(loyalty_points, 0) - v_points_to_deduct + GREATEST(0, COALESCE(p_points_earned, 0))),
    total_orders   = COALESCE(total_orders, 0) + 1,
    total_spent    = COALESCE(total_spent, 0) + p_total,
    last_active    = NOW()
  WHERE id = p_user_id;

  IF v_points_to_deduct > 0 THEN
    INSERT INTO loyalty_transactions (user_id, order_id, points, reason)
    VALUES (p_user_id, v_order_id, -v_points_to_deduct, 'Buyurtmada ishlatildi');
  END IF;
  IF GREATEST(0, COALESCE(p_points_earned, 0)) > 0 THEN
    INSERT INTO loyalty_transactions (user_id, order_id, points, reason)
    VALUES (p_user_id, v_order_id, p_points_earned, 'Buyurtmadan yig''ildi');
  END IF;

  -- Record coupon usage atomically
  IF v_clean_coupon <> '' AND v_coupon.id IS NOT NULL THEN
    UPDATE coupons SET used_count = used_count + 1 WHERE id = v_coupon.id;
    INSERT INTO coupon_usage (coupon_id, user_id, order_id)
    VALUES (v_coupon.id, p_user_id, v_order_id);
  END IF;

  -- Product popularity stats
  FOR v_item IN SELECT * FROM jsonb_array_elements(p_items)
  LOOP
    UPDATE menu_items
    SET total_ordered = COALESCE(total_ordered, 0) + GREATEST(1, COALESCE((v_item->>'qty')::INTEGER, 1))
    WHERE id = (v_item->>'id')::UUID;
  END LOOP;

  RETURN jsonb_build_object('success', true, 'order_id', v_order_id);
EXCEPTION WHEN OTHERS THEN
  RETURN jsonb_build_object('success', false, 'error', SQLERRM);
END;
$$;

REVOKE ALL ON FUNCTION create_order_atomic(TEXT, BIGINT, JSONB, INTEGER, INTEGER, INTEGER, INTEGER, TEXT, JSONB, TEXT, TEXT, INTEGER, INTEGER, TEXT, TEXT) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION create_order_atomic(TEXT, BIGINT, JSONB, INTEGER, INTEGER, INTEGER, INTEGER, TEXT, JSONB, TEXT, TEXT, INTEGER, INTEGER, TEXT, TEXT) TO service_role;

-- 3) Atomic admin order cancellation (reverses loyalty, user totals, and coupon usage)
CREATE OR REPLACE FUNCTION cancel_order_admin(
  p_order_id TEXT
) RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
  v_order orders%ROWTYPE;
  v_coupon_id UUID;
BEGIN
  SELECT * INTO v_order
  FROM orders
  WHERE id = p_order_id
  FOR UPDATE;

  IF NOT FOUND THEN
    RETURN jsonb_build_object('success', false, 'error', 'not_found');
  END IF;

  IF v_order.status = 'cancelled' THEN
    RETURN jsonb_build_object('success', true, 'order_id', p_order_id, 'status', 'cancelled', 'already_cancelled', true);
  END IF;

  IF v_order.status = 'delivered' THEN
    RETURN jsonb_build_object('success', false, 'error', 'already_delivered');
  END IF;

  UPDATE orders
  SET status = 'cancelled'
  WHERE id = p_order_id;

  IF v_order.user_id IS NOT NULL THEN
    UPDATE users
    SET loyalty_points = GREATEST(
          0,
          COALESCE(loyalty_points, 0)
            - COALESCE(v_order.loyalty_points_earned, 0)
            + COALESCE(v_order.loyalty_points_used, 0)
        ),
        total_orders = GREATEST(0, COALESCE(total_orders, 0) - 1),
        total_spent = GREATEST(0, COALESCE(total_spent, 0) - COALESCE(v_order.total, 0))
    WHERE id = v_order.user_id;

    INSERT INTO loyalty_transactions (user_id, order_id, points, reason)
    SELECT user_id, order_id, -points, 'Buyurtma admin tomonidan bekor qilindi'
    FROM loyalty_transactions
    WHERE user_id = v_order.user_id AND order_id = p_order_id AND points <> 0;

    DELETE FROM coupon_usage
    WHERE user_id = v_order.user_id AND order_id = p_order_id
    RETURNING coupon_id INTO v_coupon_id;

    IF v_coupon_id IS NOT NULL THEN
      UPDATE coupons
      SET used_count = GREATEST(0, used_count - 1)
      WHERE id = v_coupon_id;
    END IF;
  END IF;

  RETURN jsonb_build_object('success', true, 'order_id', p_order_id, 'status', 'cancelled');
END;
$$;

REVOKE ALL ON FUNCTION cancel_order_admin(TEXT) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION cancel_order_admin(TEXT) TO service_role;

-- 4) RLS Lockdown for sensitive internal tables (especially system_settings containing Click/Payme keys)
ALTER TABLE system_settings ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "system_settings_service_role" ON system_settings;
CREATE POLICY "system_settings_service_role" ON system_settings
  FOR ALL TO service_role USING (true) WITH CHECK (true);

ALTER TABLE product_code_sequences ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "product_code_sequences_service_role" ON product_code_sequences;
CREATE POLICY "product_code_sequences_service_role" ON product_code_sequences
  FOR ALL TO service_role USING (true) WITH CHECK (true);

ALTER TABLE order_daily_sequences ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "order_daily_sequences_service_role" ON order_daily_sequences;
CREATE POLICY "order_daily_sequences_service_role" ON order_daily_sequences
  FOR ALL TO service_role USING (true) WITH CHECK (true);

-- 5) Performance indexes
CREATE INDEX IF NOT EXISTS idx_orders_created_status_pay
  ON orders (created_at DESC, status, payment_status);
CREATE INDEX IF NOT EXISTS idx_orders_courier_status
  ON orders (courier_id, status)
  WHERE courier_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_users_created_at
  ON users (created_at DESC);
