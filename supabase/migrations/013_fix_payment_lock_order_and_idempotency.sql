-- ============================================================================
-- 013: Enforce strict global lock ordering (orders -> payment_transactions)
--      across all payment RPCs, add Click prepare unique_violation retry,
--      fix cancel_payme_transaction_atomic FOUND check, and protect active
--      Payme 12h transactions in expire_stale_pending_orders.
-- ============================================================================

-- 1) prepare_click_transaction_atomic: orders -> payment_transactions + unique_violation idempotency
CREATE OR REPLACE FUNCTION prepare_click_transaction_atomic(
  p_order_id            TEXT,
  p_click_trans_id      TEXT,
  p_amount              BIGINT,
  p_merchant_prepare_id TEXT,
  p_raw_payload         JSONB DEFAULT '{}'::jsonb
) RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
  v_order        orders%ROWTYPE;
  v_existing_tx  payment_transactions%ROWTYPE;
  v_other_active BOOLEAN;
  v_now_ms       BIGINT := FLOOR(EXTRACT(EPOCH FROM NOW()) * 1000)::BIGINT;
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

  SELECT EXISTS (
    SELECT 1 FROM payment_transactions
    WHERE order_id = p_order_id
      AND (status = 'paid' OR (provider = 'payme' AND status = 'created'))
  ) INTO v_other_active;

  IF v_other_active THEN
    RETURN jsonb_build_object('success', false, 'code', 'OTHER_PROVIDER_ACTIVE');
  END IF;

  UPDATE payment_transactions
  SET status = 'cancelled', cancel_reason = -1, cancel_time = NOW(), cancel_time_ms = v_now_ms, updated_at = NOW()
  WHERE order_id = p_order_id AND provider = 'click' AND status = 'prepared';

  BEGIN
    INSERT INTO payment_transactions (
      order_id, provider, transaction_id, merchant_prepare_id,
      amount, status, create_time_ms, raw_payload
    ) VALUES (
      p_order_id, 'click', p_click_trans_id, p_merchant_prepare_id,
      p_amount, 'prepared', v_now_ms, COALESCE(p_raw_payload, '{}'::jsonb)
    );
  EXCEPTION WHEN unique_violation THEN
    SELECT * INTO v_existing_tx
    FROM payment_transactions
    WHERE provider = 'click' AND transaction_id = p_click_trans_id
    FOR UPDATE;
    IF NOT FOUND THEN
      RAISE;
    END IF;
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
  END;

  RETURN jsonb_build_object('success', true, 'merchant_prepare_id', p_merchant_prepare_id);
END;
$$;

REVOKE ALL ON FUNCTION prepare_click_transaction_atomic(TEXT, TEXT, BIGINT, TEXT, JSONB) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION prepare_click_transaction_atomic(TEXT, TEXT, BIGINT, TEXT, JSONB) TO service_role;

-- 2) cancel_click_transaction_atomic: lock orders FIRST, then payment_transactions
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
  v_order_id    TEXT;
  v_order_found BOOLEAN := FALSE;
  v_tx          payment_transactions%ROWTYPE;
  v_order       orders%ROWTYPE;
  v_now_ms      BIGINT := FLOOR(EXTRACT(EPOCH FROM NOW()) * 1000)::BIGINT;
BEGIN
  SELECT order_id INTO v_order_id
  FROM payment_transactions
  WHERE provider = 'click' AND transaction_id = p_click_trans_id
  LIMIT 1;

  IF NOT FOUND THEN
    RETURN jsonb_build_object('success', false, 'code', 'TX_NOT_FOUND');
  END IF;

  IF v_order_id IS NOT NULL THEN
    SELECT * INTO v_order FROM orders WHERE id = v_order_id FOR UPDATE;
    v_order_found := FOUND;
  END IF;

  SELECT * INTO v_tx
  FROM payment_transactions
  WHERE provider = 'click' AND transaction_id = p_click_trans_id
  FOR UPDATE;

  IF NOT FOUND THEN
    RETURN jsonb_build_object('success', false, 'code', 'TX_NOT_FOUND');
  END IF;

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

  IF v_order_found AND v_order.payment_status <> 'paid' THEN
    UPDATE orders
    SET payment_status = 'cancelled', updated_at = NOW()
    WHERE id = v_order.id;
  END IF;

  RETURN jsonb_build_object('success', true);
END;
$$;

REVOKE ALL ON FUNCTION cancel_click_transaction_atomic(TEXT, INTEGER, JSONB) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION cancel_click_transaction_atomic(TEXT, INTEGER, JSONB) TO service_role;

-- 3) complete_payment_atomic: lock orders FIRST, then payment_transactions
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
  v_order_id   TEXT;
  v_tx         payment_transactions%ROWTYPE;
  v_order      orders%ROWTYPE;
  v_ms         BIGINT := COALESCE(NULLIF(p_now_ms, 0), FLOOR(EXTRACT(EPOCH FROM NOW()) * 1000)::BIGINT);
  v_created_ms BIGINT;
  v_perf_ms    BIGINT;
BEGIN
  SELECT order_id INTO v_order_id
  FROM payment_transactions
  WHERE provider = p_provider AND transaction_id = p_transaction_id
  LIMIT 1;

  IF NOT FOUND THEN
    RETURN jsonb_build_object('success', false, 'code', 'TX_NOT_FOUND');
  END IF;

  SELECT * INTO v_order FROM orders WHERE id = v_order_id FOR UPDATE;
  IF NOT FOUND THEN
    RETURN jsonb_build_object('success', false, 'code', 'ORDER_NOT_FOUND');
  END IF;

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

-- 4) cancel_payme_transaction_atomic: lock orders FIRST, then payment_transactions, preserve v_order_found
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
  v_order_id    TEXT;
  v_order_found BOOLEAN := FALSE;
  v_tx          payment_transactions%ROWTYPE;
  v_order       orders%ROWTYPE;
  v_ms          BIGINT := COALESCE(NULLIF(p_now_ms, 0), FLOOR(EXTRACT(EPOCH FROM NOW()) * 1000)::BIGINT);
  v_state       INTEGER;
  v_cancel_ms   BIGINT;
  v_was_paid    BOOLEAN := FALSE;
BEGIN
  SELECT order_id INTO v_order_id
  FROM payment_transactions
  WHERE provider = 'payme' AND transaction_id = p_trans_id
  LIMIT 1;

  IF NOT FOUND THEN
    RETURN jsonb_build_object('success', false, 'code', 'TX_NOT_FOUND');
  END IF;

  IF v_order_id IS NOT NULL THEN
    SELECT * INTO v_order FROM orders WHERE id = v_order_id FOR UPDATE;
    v_order_found := FOUND;
  END IF;

  SELECT * INTO v_tx
  FROM payment_transactions
  WHERE provider = 'payme' AND transaction_id = p_trans_id
  FOR UPDATE;

  IF NOT FOUND THEN
    RETURN jsonb_build_object('success', false, 'code', 'TX_NOT_FOUND');
  END IF;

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

  IF v_was_paid AND v_order_found AND v_order.status = 'delivered' THEN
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

  IF v_order_found THEN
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

-- 5) expire_stale_pending_orders: set cancel_time_ms & skip active Payme 12h transactions
CREATE OR REPLACE FUNCTION expire_stale_pending_orders(p_ttl_minutes INTEGER DEFAULT 30)
RETURNS INTEGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
  v_ttl    INTEGER := GREATEST(5, COALESCE(p_ttl_minutes, 30));
  v_now_ms BIGINT := FLOOR(EXTRACT(EPOCH FROM NOW()) * 1000)::BIGINT;
  v_rec    RECORD;
  v_count  INTEGER := 0;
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
        WHERE pt.order_id = o.id
          AND (
            pt.status = 'paid'
            OR (
              pt.provider = 'payme'
              AND pt.status = 'created'
              AND (v_now_ms - COALESCE(pt.create_time_ms, FLOOR(EXTRACT(EPOCH FROM pt.created_at) * 1000)::BIGINT)) <= 43200000
            )
          )
      )
    ORDER BY o.created_at ASC
    LIMIT 50
    FOR UPDATE OF o SKIP LOCKED
  LOOP
    PERFORM _cancel_order_locked(v_rec.id, 'To''lov muddati tugadi (avtomatik bekor)', FALSE, 1, 0);
    UPDATE orders SET payment_status = 'cancelled', updated_at = NOW() WHERE id = v_rec.id AND payment_status = 'pending';
    UPDATE payment_transactions
      SET status = 'cancelled',
          cancel_reason = -1,
          cancel_time = COALESCE(cancel_time, NOW()),
          cancel_time_ms = COALESCE(cancel_time_ms, v_now_ms),
          updated_at = NOW()
      WHERE order_id = v_rec.id AND status IN ('created', 'prepared');
    v_count := v_count + 1;
  END LOOP;

  RETURN v_count;
END;
$$;

REVOKE ALL ON FUNCTION expire_stale_pending_orders(INTEGER) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION expire_stale_pending_orders(INTEGER) TO service_role;
