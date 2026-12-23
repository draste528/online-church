BEGIN;
LOCK TABLE appointments IN SHARE ROW EXCLUSIVE MODE;
DO $$
BEGIN
 IF EXISTS (SELECT 1 FROM appointments WHERE status IN ('requested','approved')
            GROUP BY priest_id, scheduled_at HAVING count(*) > 1) THEN
   RAISE EXCEPTION 'Resolve duplicate active appointments before migration';
 END IF;
END $$;
CREATE UNIQUE INDEX IF NOT EXISTS uq_active_booking ON appointments(priest_id,scheduled_at)
 WHERE status IN ('requested','approved');
CREATE TABLE IF NOT EXISTS appointment_slots (
 slot_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 priest_id uuid NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
 scheduled_at timestamptz NOT NULL,
 closed boolean NOT NULL DEFAULT false
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_open_slot ON appointment_slots(priest_id,scheduled_at) WHERE closed IS FALSE;
INSERT INTO appointment_slots(slot_id, priest_id,scheduled_at,closed)
 SELECT gen_random_uuid(), priest_id, scheduled_at, false FROM appointments
 WHERE status IN ('requested','approved') AND scheduled_at > now() ON CONFLICT DO NOTHING;
CREATE TABLE IF NOT EXISTS appointment_keys (
 parishioner_id uuid REFERENCES users(user_id) ON DELETE CASCADE,
 key uuid NOT NULL,
 appointment_id uuid NOT NULL REFERENCES appointments(appointment_id) ON DELETE CASCADE,
 expires_at timestamptz NOT NULL,
 PRIMARY KEY(parishioner_id,key)
);
COMMIT;
