-- ============================================================================
-- 012: P1/P2/P3 Operational Resilience, Storage/Broadcast Jobs, FSM Persistence,
--      Schema Drift Alignment & Performance Indexes
-- ============================================================================

-- 1) Users: track Telegram bot blocks (403 Forbidden) so broadcasts skip dead chats
ALTER TABLE users
  ADD COLUMN IF NOT EXISTS bot_blocked BOOLEAN NOT NULL DEFAULT FALSE;

CREATE INDEX IF NOT EXISTS idx_users_active_broadcast
  ON users(id)
  WHERE id > 0 AND COALESCE(is_blocked, FALSE) = FALSE AND COALESCE(bot_blocked, FALSE) = FALSE;

-- 2) Orders: SLA alerting marker & delivery_type alignment + hot status/date index
ALTER TABLE orders
  ADD COLUMN IF NOT EXISTS sla_alerted_at TIMESTAMPTZ,
  ADD COLUMN IF NOT EXISTS delivery_type TEXT;

CREATE INDEX IF NOT EXISTS idx_orders_status_created_at
  ON orders(status, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_orders_new_sla
  ON orders(created_at)
  WHERE status = 'new' AND sla_alerted_at IS NULL;

-- 3) Menu items & system settings schema drift safety
ALTER TABLE menu_items
  ADD COLUMN IF NOT EXISTS image_blurhash TEXT;

ALTER TABLE system_settings
  ADD COLUMN IF NOT EXISTS bot_disabled_message TEXT DEFAULT '';

-- 4) Persistent Broadcast Jobs (survives restarts, tracks progress & blocked chats)
CREATE TABLE IF NOT EXISTS broadcast_jobs (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  created_by BIGINT,  
  message TEXT NOT NULL,
  total_users INTEGER NOT NULL DEFAULT 0,
  sent_count INTEGER NOT NULL DEFAULT 0,
  failed_count INTEGER NOT NULL DEFAULT 0,
  blocked_count INTEGER NOT NULL DEFAULT 0,
  last_user_id BIGINT DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'running'
    CHECK (status IN ('running', 'completed', 'failed', 'cancelled')),
  error TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  completed_at TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS idx_broadcast_jobs_created_at
  ON broadcast_jobs(created_at DESC);

ALTER TABLE broadcast_jobs ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "broadcast_jobs_service_role" ON broadcast_jobs;
CREATE POLICY "broadcast_jobs_service_role" ON broadcast_jobs
  FOR ALL TO service_role USING (true) WITH CHECK (true);

-- 5) Persistent Aiogram FSM Storage (survives bot restarts without requiring Redis)
CREATE TABLE IF NOT EXISTS aiogram_fsm_states (
  storage_key TEXT PRIMARY KEY,
  state TEXT,
  data JSONB NOT NULL DEFAULT '{}'::jsonb,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_aiogram_fsm_updated_at
  ON aiogram_fsm_states(updated_at);

ALTER TABLE aiogram_fsm_states ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "aiogram_fsm_states_service_role" ON aiogram_fsm_states;
CREATE POLICY "aiogram_fsm_states_service_role" ON aiogram_fsm_states
  FOR ALL TO service_role USING (true) WITH CHECK (true);
