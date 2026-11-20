-- Accounts and authorization (BE-006): brings an existing database to the schema in docs/church_db_init.sql.
-- A new database gets it from church_db_init.sql directly. Safe to run repeatedly; existing sessions survive.
--   docker compose exec -T postgres_dwh psql -U church_admin -d church_dwh < analytics/sql/06_auth_accounts.sql
-- Run 05_users_registration_profile.sql first on a database that is older than PR #10.

-- Brute-force protection and last login
ALTER TABLE users ADD COLUMN IF NOT EXISTS failed_login_attempts INT NOT NULL DEFAULT 0;
ALTER TABLE users ADD COLUMN IF NOT EXISTS locked_until TIMESTAMP WITH TIME ZONE;
ALTER TABLE users ADD COLUMN IF NOT EXISTS last_login_at TIMESTAMP WITH TIME ZONE;

-- Language: VARCHAR(5), 'ru' for new users who do not choose one (existing NULLs stay NULL)
ALTER TABLE users ALTER COLUMN preferred_language TYPE VARCHAR(5);
ALTER TABLE users ALTER COLUMN preferred_language SET DEFAULT 'ru';

-- Refresh tokens: id, rotation family, revocation instead of deletion, user agent
ALTER TABLE refresh_tokens ADD COLUMN IF NOT EXISTS token_id UUID NOT NULL DEFAULT gen_random_uuid();
ALTER TABLE refresh_tokens ADD COLUMN IF NOT EXISTS family_id UUID NOT NULL DEFAULT gen_random_uuid();
ALTER TABLE refresh_tokens ADD COLUMN IF NOT EXISTS revoked_at TIMESTAMP WITH TIME ZONE;
ALTER TABLE refresh_tokens ADD COLUMN IF NOT EXISTS user_agent VARCHAR(200);
ALTER TABLE refresh_tokens ALTER COLUMN family_id DROP DEFAULT;  -- the backend always sets it

DO $$
DECLARE
    pk_name TEXT;
BEGIN
    -- The primary key moves from token_hash to token_id (token_hash keeps a unique index below).
    SELECT tc.constraint_name INTO pk_name
    FROM information_schema.table_constraints tc
    JOIN information_schema.key_column_usage kcu
      ON kcu.constraint_name = tc.constraint_name AND kcu.table_name = tc.table_name
    WHERE tc.table_name = 'refresh_tokens' AND tc.constraint_type = 'PRIMARY KEY' AND kcu.column_name = 'token_hash';
    IF pk_name IS NOT NULL THEN
        EXECUTE format('ALTER TABLE refresh_tokens DROP CONSTRAINT %I', pk_name);
        ALTER TABLE refresh_tokens ADD PRIMARY KEY (token_id);
    END IF;
END $$;
CREATE UNIQUE INDEX IF NOT EXISTS uq_refresh_tokens_hash ON refresh_tokens(token_hash);
CREATE INDEX IF NOT EXISTS idx_refresh_tokens_user ON refresh_tokens(user_id);

-- Orders and donations of a logged-in user (guests keep NULL)
ALTER TABLE shop_orders ADD COLUMN IF NOT EXISTS user_id UUID REFERENCES users(user_id) ON DELETE SET NULL;
CREATE INDEX IF NOT EXISTS idx_shop_orders_user ON shop_orders(user_id);
CREATE INDEX IF NOT EXISTS idx_donations_user ON donations(user_id);
