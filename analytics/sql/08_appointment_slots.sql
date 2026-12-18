-- Booking a priest (BE-055, SCRUM-24): brings an existing database to the schema in docs/church_db_init.sql.
-- A new database gets it from church_db_init.sql directly. Safe to run repeatedly; no rows are changed.
--   docker compose exec -T postgres_dwh psql -v ON_ERROR_STOP=1 -U church_admin -d church_dwh < analytics/sql/08_appointment_slots.sql
-- Run 06_appointment_metrics.sql as well: the booking API records its events through appointment_events.record().
BEGIN;

CREATE TABLE IF NOT EXISTS appointment_slots (
    slot_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    priest_id UUID NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    scheduled_at TIMESTAMP WITH TIME ZONE NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_appointment_slots_priest_time UNIQUE (priest_id, scheduled_at)
);

ALTER TABLE appointments ADD COLUMN IF NOT EXISTS idempotency_key UUID;

-- Fails (and changes nothing) if two active requests already share a priest and time: resolve them by hand first.
CREATE UNIQUE INDEX IF NOT EXISTS uq_appointments_active_slot ON appointments(priest_id, scheduled_at) WHERE status <> 'rejected';
CREATE UNIQUE INDEX IF NOT EXISTS uq_appointments_idempotency ON appointments(parishioner_id, idempotency_key);

COMMIT;
