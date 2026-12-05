-- ============================================================================
-- Rollback for 010_web_ordering.sql
-- Restores the exact 15-parameter create_order_atomic RPC from migration 009
-- and drops the additive web ordering columns/table.
-- ============================================================================

-- 1) Drop 18-parameter web overload explicitly and restore 15-parameter create_order_atomic from 009
DROP FUNCTION IF EXISTS create_order_atomic(
  TEXT, BIGINT, JSONB, INTEGER, INTEGER, INTEGER, INTEGER,
  TEXT, JSONB, TEXT, TEXT, INTEGER, INTEGER, TEXT, TEXT,
  TEXT, TEXT, TEXT
);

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
  p_points_used      INTEGER,
  p_points_earned    INTEGER,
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

  v_method := LOWER(COALESCE(NULLIF(TRIM(p_payment_method), ''), 'cash'));
  IF v_method NOT IN ('cash', 'click', 'payme') THEN
    v_method := 'cash';
  END IF;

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

  INSERT INTO users (id, full_name, language)
  VALUES (p_user_id, 'Telegram user', COALESCE(p_language, 'uz'))
  ON CONFLICT (id) DO NOTHING;

  SELECT loyalty_points INTO v_balance
  FROM users WHERE id = p_user_id FOR UPDATE;

  IF v_points_to_deduct > 0 AND COALESCE(v_balance, 0) < v_points_to_deduct THEN
    RETURN jsonb_build_object('success', false, 'error', 'Ball yetarli emas');
  END IF;

  IF v_clean_coupon <> '' THEN
    SELECT * INTO v_coupon FROM coupons WHERE code = v_clean_coupon FOR UPDATE;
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
    IF EXISTS (SELECT 1 FROM coupon_usage WHERE coupon_id = v_coupon.id AND user_id = p_user_id) THEN
      RETURN jsonb_build_object('success', false, 'error', 'Siz bu kuponni allaqachon ishlatgansiz');
    END IF;
  END IF;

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

  IF v_clean_coupon <> '' AND v_coupon.id IS NOT NULL THEN
    UPDATE coupons SET used_count = used_count + 1 WHERE id = v_coupon.id;
    INSERT INTO coupon_usage (coupon_id, user_id, order_id)
    VALUES (v_coupon.id, p_user_id, v_order_id);
  END IF;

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

-- 2) Drop web_auth_nonces and order columns
DROP TABLE IF EXISTS web_auth_nonces;
DROP INDEX IF EXISTS idx_orders_source_created;
DROP INDEX IF EXISTS uq_orders_tracking_token;
ALTER TABLE orders DROP CONSTRAINT IF EXISTS orders_order_source_check;
ALTER TABLE orders
  DROP COLUMN IF EXISTS customer_phone,
  DROP COLUMN IF EXISTS customer_name,
  DROP COLUMN IF EXISTS order_source,
  DROP COLUMN IF EXISTS tracking_token;
