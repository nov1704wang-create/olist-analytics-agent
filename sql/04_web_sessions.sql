CREATE SCHEMA IF NOT EXISTS olist_chat;

CREATE TABLE IF NOT EXISTS olist_chat.sessions (
    id uuid PRIMARY KEY,
    touched_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX IF NOT EXISTS sessions_touched_at ON olist_chat.sessions (touched_at);

CREATE TABLE IF NOT EXISTS olist_chat.turns (
    session_id uuid NOT NULL REFERENCES olist_chat.sessions (id) ON DELETE CASCADE,
    number integer NOT NULL CHECK (number > 0),
    request_id uuid NOT NULL,
    payload jsonb NOT NULL,
    PRIMARY KEY (session_id, number),
    UNIQUE (session_id, request_id)
);

GRANT USAGE ON SCHEMA olist_chat TO olist_web_session;
GRANT SELECT, INSERT, DELETE, UPDATE (touched_at) ON olist_chat.sessions TO olist_web_session;
GRANT SELECT, INSERT ON olist_chat.turns TO olist_web_session;
