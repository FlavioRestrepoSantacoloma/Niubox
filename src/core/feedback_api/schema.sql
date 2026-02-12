-- Feedback labels table (also created by Alembic migration, but included here for Edge Function reference)
CREATE TABLE IF NOT EXISTS feedback_labels (
    id SERIAL PRIMARY KEY,
    item_id INTEGER REFERENCES items(id),
    cluster_id INTEGER REFERENCES clusters(id),
    label VARCHAR(20) NOT NULL CHECK (label IN ('relevant', 'not_relevant')),
    submitted_by VARCHAR(255),
    submitted_at TIMESTAMPTZ DEFAULT NOW(),
    used_in_prompt BOOLEAN DEFAULT FALSE
);

CREATE INDEX IF NOT EXISTS ix_feedback_labels_item ON feedback_labels(item_id);
CREATE INDEX IF NOT EXISTS ix_feedback_labels_submitted ON feedback_labels(submitted_at DESC);
