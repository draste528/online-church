-- Email verification: brings an existing database to the schema in docs/church_db_init.sql.
-- Accounts that exist before this migration count as verified, so nobody loses access. Safe to run repeatedly:
-- the second run changes nothing. Run it after 07_auth_accounts.sql.
--   docker compose exec -T postgres_dwh psql -v ON_ERROR_STOP=1 -U church_admin -d church_dwh < analytics/sql/09_email_verification.sql
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = current_schema() AND table_name = 'users' AND column_name = 'email_verified_at'
    ) THEN
        ALTER TABLE users ADD COLUMN email_verified_at TIMESTAMP WITH TIME ZONE;
        UPDATE users SET email_verified_at = NOW();
    END IF;
END $$;
