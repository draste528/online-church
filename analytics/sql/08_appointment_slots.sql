-- Booking a priest (BE-055, SCRUM-24): brings an existing database to the schema in docs/church_db_init.sql.
-- A new database gets it from church_db_init.sql directly. Safe to run repeatedly; the second run changes nothing.
-- A database that ran the earlier booking draft (07_booking.sql: appointment_slots.closed, appointment_keys) is
-- converted: closed slots are deleted (closing a slot deletes it here) and idempotency keys move into appointments.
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

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM information_schema.columns
               WHERE table_name = 'appointment_slots' AND column_name = 'closed') THEN
        DELETE FROM appointment_slots WHERE closed;
        DROP INDEX IF EXISTS uq_open_slot;
        ALTER TABLE appointment_slots DROP COLUMN closed;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'uq_appointment_slots_priest_time') THEN
        ALTER TABLE appointment_slots ADD CONSTRAINT uq_appointment_slots_priest_time UNIQUE (priest_id, scheduled_at);
    END IF;
END $$;
ALTER TABLE appointment_slots ADD COLUMN IF NOT EXISTS created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW();

ALTER TABLE appointments ADD COLUMN IF NOT EXISTS idempotency_key UUID;
DO $$
BEGIN
    IF to_regclass('appointment_keys') IS NOT NULL THEN
        UPDATE appointments a SET idempotency_key = k.key
        FROM appointment_keys k
        WHERE k.appointment_id = a.appointment_id AND a.idempotency_key IS NULL;
        DROP TABLE appointment_keys;
    END IF;
END $$;
DROP INDEX IF EXISTS uq_active_booking;  -- the draft's index; uq_appointments_active_slot below also covers completed

-- Fails (and changes nothing) if two active requests already share a priest and time: resolve them by hand first.
CREATE UNIQUE INDEX IF NOT EXISTS uq_appointments_active_slot ON appointments(priest_id, scheduled_at) WHERE status <> 'rejected';
CREATE UNIQUE INDEX IF NOT EXISTS uq_appointments_idempotency ON appointments(parishioner_id, idempotency_key);

COMMIT;
