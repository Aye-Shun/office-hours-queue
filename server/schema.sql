CREATE TABLE IF NOT EXISTS queues (
    id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    code           text NOT NULL UNIQUE,
    name           text NOT NULL CHECK (char_length(name) BETWEEN 1 AND 80),
    staff_key_hash bytea NOT NULL,
    is_open        boolean NOT NULL DEFAULT true,
    created_at     timestamptz NOT NULL DEFAULT now()
);

-- The order of the line. A student who isn't there when called gets a new, later number.
CREATE SEQUENCE IF NOT EXISTS places;

CREATE TABLE IF NOT EXISTS tickets (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    queue_id    bigint NOT NULL REFERENCES queues ON DELETE CASCADE,
    token_hash  bytea NOT NULL,
    student     text NOT NULL CHECK (char_length(student) BETWEEN 1 AND 60),
    topic       text NOT NULL CHECK (char_length(topic) <= 200),
    state       text NOT NULL DEFAULT 'waiting' CHECK (state IN ('waiting', 'helping', 'done', 'left')),
    place       bigint NOT NULL DEFAULT nextval('places'),
    helper      text,
    joined_at   timestamptz NOT NULL DEFAULT now(),
    called_at   timestamptz,
    finished_at timestamptz,
    CHECK (state <> 'helping' OR (helper IS NOT NULL AND called_at IS NOT NULL))
);

CREATE INDEX IF NOT EXISTS waiting_line ON tickets (queue_id, place) WHERE state = 'waiting';

-- Two rules the server can't break, however many requests arrive at once.
CREATE UNIQUE INDEX IF NOT EXISTS one_student_per_helper ON tickets (queue_id, helper) WHERE state = 'helping';
CREATE UNIQUE INDEX IF NOT EXISTS one_place_per_student ON tickets (queue_id, token_hash) WHERE state IN ('waiting', 'helping');

-- Postgres sends a notification when the transaction commits, never before, so whoever
-- hears it and looks will see the change.
CREATE OR REPLACE FUNCTION announce_ticket() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    PERFORM pg_notify('queue_changed', NEW.queue_id::text);
    RETURN NULL;
END $$;

CREATE OR REPLACE FUNCTION announce_queue() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    PERFORM pg_notify('queue_changed', OLD.id::text);
    RETURN NULL;
END $$;

CREATE OR REPLACE TRIGGER ticket_changed AFTER INSERT OR UPDATE ON tickets
    FOR EACH ROW EXECUTE FUNCTION announce_ticket();
CREATE OR REPLACE TRIGGER queue_changed AFTER UPDATE OR DELETE ON queues
    FOR EACH ROW EXECUTE FUNCTION announce_queue();
