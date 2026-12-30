-- A disabled user keeps the time of the change.
ALTER TABLE users ADD COLUMN disabled_at timestamptz;
