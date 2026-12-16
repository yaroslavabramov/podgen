-- Customer amounts are exact whole credits, also representable in a browser.
CREATE TABLE web_credit_accounts (
    project_id uuid PRIMARY KEY REFERENCES web_workspaces,
    balance bigint NOT NULL DEFAULT 0 CHECK (balance BETWEEN 0 AND 9007199254740991),
    held bigint NOT NULL DEFAULT 0 CHECK (held BETWEEN 0 AND balance),
    admission_day date, admissions integer NOT NULL DEFAULT 0 CHECK (admissions >= 0)
);

-- One sale across production, pauses, budget decisions and resumptions.
CREATE TABLE web_purchases (
    project_id uuid NOT NULL REFERENCES web_credit_accounts,
    purchase_key text NOT NULL,
    target_id uuid NOT NULL,
    service text NOT NULL CHECK (service IN ('episode','preview','repair')),
    tariff_version text NOT NULL,
    units integer NOT NULL CHECK (units BETWEEN 1 AND 120),
    unit_credits bigint NOT NULL CHECK (unit_credits BETWEEN 1 AND 1000000000),
    state text NOT NULL CHECK (state IN ('held','released','captured')),
    current_admission uuid NOT NULL,
    dispatch_counts jsonb NOT NULL DEFAULT '{}',
    PRIMARY KEY (project_id,purchase_key)
);

CREATE TABLE web_spend_admissions (
    project_id uuid NOT NULL,
    admission_id uuid NOT NULL,
    purchase_key text NOT NULL,
    initiator_id uuid NOT NULL,
    grant_revision bigint NOT NULL CHECK (grant_revision > 0),
    operation text NOT NULL CHECK (operation IN ('run','resume','continue_budget','repair','preview')),
    job_id uuid NOT NULL,
    request_hash text NOT NULL,
    quote jsonb NOT NULL,
    terms jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (project_id,admission_id),
    FOREIGN KEY (project_id,purchase_key) REFERENCES web_purchases,
    FOREIGN KEY (project_id,initiator_id) REFERENCES web_memberships
);
CREATE UNIQUE INDEX web_single_paid_command ON web_spend_admissions(project_id,job_id)
    WHERE operation <> 'preview';
CREATE INDEX web_spend_history ON web_spend_admissions(project_id,purchase_key,created_at);
CREATE TRIGGER immutable_web_spend_admissions BEFORE UPDATE OR DELETE ON web_spend_admissions
    FOR EACH ROW EXECUTE FUNCTION reject_history_mutation();

CREATE TABLE web_credit_entries (
    project_id uuid NOT NULL REFERENCES web_credit_accounts,
    operation_id uuid NOT NULL,
    sequence bigint GENERATED ALWAYS AS IDENTITY,
    kind text NOT NULL,
    balance_delta bigint NOT NULL,
    held_delta bigint NOT NULL,
    admission_id uuid,
    operator_name text,
    reason text NOT NULL CHECK (length(reason) BETWEEN 1 AND 1000),
    reverses uuid,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (project_id,operation_id),
    FOREIGN KEY (project_id,admission_id) REFERENCES web_spend_admissions,
    FOREIGN KEY (project_id,reverses) REFERENCES web_credit_entries,
    CHECK ((kind='refund') = (reverses IS NOT NULL)),
    CHECK (admission_id IS NOT NULL OR operator_name IS NOT NULL),
    CHECK ((kind='hold' AND balance_delta=0 AND held_delta>0) OR
           (kind='release' AND balance_delta=0 AND held_delta<0) OR
           (kind='capture' AND balance_delta=held_delta AND balance_delta<0) OR
           (kind IN ('refund','credit') AND balance_delta>0 AND held_delta=0) OR
           (kind='debit' AND balance_delta<0 AND held_delta=0))
);
CREATE UNIQUE INDEX web_single_refund ON web_credit_entries(project_id,reverses) WHERE reverses IS NOT NULL;
CREATE INDEX web_credit_history ON web_credit_entries(project_id,sequence DESC);
CREATE TRIGGER immutable_web_credit_entries BEFORE UPDATE OR DELETE ON web_credit_entries
    FOR EACH ROW EXECUTE FUNCTION reject_history_mutation();

-- Native immutable receipts own the evidence. Retain an allowance until a
-- specific charge is established, including after interrupted workers.
CREATE TABLE web_provider_dispatches (
    project_id uuid NOT NULL,
    action text NOT NULL,
    physical_id text NOT NULL CHECK (length(physical_id) BETWEEN 1 AND 512),
    admission_id uuid NOT NULL,
    reserved_usd numeric(24,9) NOT NULL CHECK (reserved_usd > 0),
    amount_usd numeric(24,9) CHECK (amount_usd >= 0),
    outcome text NOT NULL DEFAULT 'reserved'
        CHECK (outcome IN ('reserved','unknown','rejected','measured','estimated','confirmed')),
    evidence_id uuid,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (project_id,action,physical_id),
    FOREIGN KEY (project_id,admission_id) REFERENCES web_spend_admissions,
    CHECK ((outcome IN ('reserved','unknown')) = (amount_usd IS NULL))
);
CREATE INDEX web_dispatch_admission ON web_provider_dispatches(project_id,admission_id);

ALTER TABLE web_commands ADD COLUMN admission_id uuid,
    ADD FOREIGN KEY (project_id,admission_id) REFERENCES web_spend_admissions;
ALTER TABLE web_auditions ADD COLUMN admission_id uuid,
    ADD FOREIGN KEY (project_id,admission_id) REFERENCES web_spend_admissions;
