CREATE TABLE IF NOT EXISTS datasets (
    id uuid PRIMARY KEY,
    name text NOT NULL,
    source_bytes integer NOT NULL,
    current_version integer NOT NULL DEFAULT 1,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS versions (
    dataset_id uuid REFERENCES datasets(id),
    version integer CHECK (version > 0),
    parent_version integer,
    content bytea NOT NULL,
    digest text NOT NULL,
    profile jsonb NOT NULL,
    label text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (dataset_id, version),
    FOREIGN KEY (dataset_id, parent_version) REFERENCES versions(dataset_id, version)
);
CREATE TABLE IF NOT EXISTS definitions (
    dataset_id uuid,
    version integer,
    column_name text,
    definition jsonb NOT NULL,
    PRIMARY KEY (dataset_id, version, column_name),
    FOREIGN KEY (dataset_id,version) REFERENCES versions(dataset_id,version)
);
CREATE TABLE IF NOT EXISTS plans (
    id uuid PRIMARY KEY,
    dataset_id uuid NOT NULL,
    input_version integer NOT NULL,
    input_digest text NOT NULL,
    origin text NOT NULL,
    request text NOT NULL,
    operations jsonb NOT NULL,
    preview jsonb NOT NULL,
    semantic_context jsonb NOT NULL,
    status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','executed','rejected','failed')),
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (dataset_id, input_version) REFERENCES versions(dataset_id, version)
);
CREATE TABLE IF NOT EXISTS execution_log (
    id uuid PRIMARY KEY,
    dataset_id uuid NOT NULL,
    plan_id uuid UNIQUE REFERENCES plans(id),
    input_version integer NOT NULL,
    output_version integer,
    status text NOT NULL,
    duration_ms double precision NOT NULL,
    detail jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (dataset_id, input_version) REFERENCES versions(dataset_id, version),
    FOREIGN KEY (dataset_id, output_version) REFERENCES versions(dataset_id, version)
);
CREATE INDEX IF NOT EXISTS execution_dataset_time ON execution_log (dataset_id, created_at DESC);
CREATE OR REPLACE FUNCTION idap_reject_history_changes() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'IDAP history is append-only';
END;
$$;
CREATE OR REPLACE TRIGGER immutable_versions BEFORE UPDATE OR DELETE ON versions
    FOR EACH ROW EXECUTE FUNCTION idap_reject_history_changes();
CREATE OR REPLACE TRIGGER immutable_executions BEFORE UPDATE OR DELETE ON execution_log
    FOR EACH ROW EXECUTE FUNCTION idap_reject_history_changes();
