BEGIN;

CREATE TABLE IF NOT EXISTS conversations (
    id SERIAL PRIMARY KEY,
    owner_sub VARCHAR(255) NOT NULL,
    title VARCHAR(120) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS ix_conversations_owner_sub
ON conversations(owner_sub);

CREATE TABLE IF NOT EXISTS chat_turns (
    id SERIAL PRIMARY KEY,
    conversation_id INTEGER NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    question TEXT NOT NULL,
    response JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS ix_chat_turns_conversation_id
ON chat_turns(conversation_id);

COMMIT;
