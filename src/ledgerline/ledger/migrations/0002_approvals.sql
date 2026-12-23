-- Approvals (Phase 6, ADR-014, ADR-015): requests for a person's decision.
--
-- A request is never held open: the proxy records it and answers at once, and an
-- identical retry runs once after a person approves. This table is the only place
-- the proxy and the reviewer meet, so it guards itself:
--   1. roles: the proxy (ledgerline_app) may only add requests and mark an approved
--      one used; only ledgerline_reviewer may decide. The proxy can't approve its own.
--   2. a trigger allows only the valid state changes, stamps their times, and
--      refuses edits to what was asked, and any delete, for everyone.
-- Expiry is lazy: approvals_expire() turns overdue pending requests into 'expired'
-- (silence = deny). Both roles call it before reading.

CREATE TABLE approvals (
    id           text        PRIMARY KEY CHECK (id ~ '^ap-[a-z0-9]{8}$'),
    kind         text        NOT NULL CHECK (kind IN ('call', 'tool')),
    run_id       text        NOT NULL,
    server       text        NOT NULL,
    tool         text        NOT NULL,
    key          char(64)    NOT NULL CHECK (key ~ '^[0-9a-f]{64}$'),
    evidence     jsonb       NOT NULL,
    status       text        NOT NULL DEFAULT 'pending'
                             CHECK (status IN ('pending', 'approved', 'denied', 'expired')),
    requested_at timestamptz NOT NULL DEFAULT now(),
    expires_at   timestamptz,
    decided_by   text,
    decided_at   timestamptz,
    reason       text        CHECK (length(reason) <= 1000),
    used_at      timestamptz,
    CHECK ((status = 'pending') = (decided_at IS NULL)),
    CHECK ((decided_by IS NULL) = (decided_at IS NULL)),
    CHECK (used_at IS NULL OR status = 'approved'),
    CHECK (kind = 'tool' OR expires_at IS NOT NULL)
);

-- One open request per call in a run (ADR-015), and per tool definition (ADR-014).
CREATE UNIQUE INDEX approvals_one_pending_call ON approvals (run_id, tool, key)
    WHERE kind = 'call' AND status = 'pending';
CREATE UNIQUE INDEX approvals_one_pending_tool ON approvals (server, tool, key)
    WHERE kind = 'tool' AND status = 'pending';
CREATE INDEX approvals_by_status ON approvals (status, requested_at);

CREATE FUNCTION approvals_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF NEW.status <> 'pending' OR NEW.decided_at IS NOT NULL OR NEW.used_at IS NOT NULL THEN
            RAISE EXCEPTION 'a new approval request must be pending' USING ERRCODE = 'check_violation';
        END IF;
        NEW.requested_at := now();
        RETURN NEW;
    END IF;
    IF TG_OP <> 'UPDATE' THEN
        RAISE EXCEPTION 'approvals are kept: % is not allowed', TG_OP USING ERRCODE = 'insufficient_privilege';
    END IF;
    IF (NEW.id, NEW.kind, NEW.run_id, NEW.server, NEW.tool, NEW.key, NEW.evidence, NEW.requested_at, NEW.expires_at)
       IS DISTINCT FROM
       (OLD.id, OLD.kind, OLD.run_id, OLD.server, OLD.tool, OLD.key, OLD.evidence, OLD.requested_at, OLD.expires_at)
    THEN
        RAISE EXCEPTION 'what was asked can''t change' USING ERRCODE = 'insufficient_privilege';
    END IF;

    IF NEW.status IS DISTINCT FROM OLD.status THEN
        IF OLD.status <> 'pending' THEN
            RAISE EXCEPTION 'approval % was already %', OLD.id, OLD.status USING ERRCODE = 'check_violation';
        END IF;
        IF NEW.status = 'expired' THEN
            IF OLD.expires_at IS NULL OR now() < OLD.expires_at THEN
                RAISE EXCEPTION 'approval % hasn''t expired', OLD.id USING ERRCODE = 'check_violation';
            END IF;
        ELSIF OLD.expires_at IS NOT NULL AND now() >= OLD.expires_at THEN
            RAISE EXCEPTION 'approval % has expired', OLD.id USING ERRCODE = 'check_violation';
        END IF;
        IF NEW.decided_by IS NULL THEN
            RAISE EXCEPTION 'a decision needs decided_by' USING ERRCODE = 'check_violation';
        END IF;
        NEW.decided_at := now();
    ELSIF (NEW.decided_by, NEW.decided_at, NEW.reason) IS DISTINCT FROM (OLD.decided_by, OLD.decided_at, OLD.reason) THEN
        RAISE EXCEPTION 'a decision can''t be edited' USING ERRCODE = 'insufficient_privilege';
    END IF;

    IF NEW.used_at IS DISTINCT FROM OLD.used_at THEN
        IF OLD.used_at IS NOT NULL OR NEW.used_at IS NULL THEN
            RAISE EXCEPTION 'approval % was already used', OLD.id USING ERRCODE = 'check_violation';
        END IF;
        IF OLD.status <> 'approved' OR NEW.status <> 'approved' THEN
            RAISE EXCEPTION 'only an approved request can be used' USING ERRCODE = 'check_violation';
        END IF;
        IF OLD.expires_at IS NOT NULL AND now() >= OLD.expires_at THEN
            RAISE EXCEPTION 'approval % has expired', OLD.id USING ERRCODE = 'check_violation';
        END IF;
        NEW.used_at := now();
    END IF;
    RETURN NEW;
END
$$;

CREATE TRIGGER approvals_guard_rows
    BEFORE INSERT OR UPDATE OR DELETE ON approvals
    FOR EACH ROW EXECUTE FUNCTION approvals_guard();

CREATE TRIGGER approvals_no_truncate
    BEFORE TRUNCATE ON approvals
    FOR EACH STATEMENT EXECUTE FUNCTION ledger_append_only();

-- Runs as the owner, so neither role needs the right to change status itself.
CREATE FUNCTION approvals_expire() RETURNS integer
LANGUAGE sql SECURITY DEFINER SET search_path = public AS $$
    WITH expired AS (
        UPDATE approvals SET status = 'expired', decided_by = 'ledgerline:timeout'
        WHERE status = 'pending' AND expires_at IS NOT NULL AND expires_at <= now()
        RETURNING 1
    )
    SELECT count(*)::integer FROM expired
$$;

DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'ledgerline_reviewer') THEN
        CREATE ROLE ledgerline_reviewer NOLOGIN;
    END IF;
END
$$;

REVOKE ALL ON approvals FROM PUBLIC;
REVOKE ALL ON FUNCTION approvals_expire() FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO ledgerline_reviewer;

-- The proxy: ask, read, and mark an approved request used. Nothing else.
GRANT SELECT ON approvals TO ledgerline_app;
GRANT INSERT (id, kind, run_id, server, tool, key, evidence, expires_at) ON approvals TO ledgerline_app;
GRANT UPDATE (used_at) ON approvals TO ledgerline_app;

-- The reviewer: read and decide. It can't ask, and can't mark anything used.
GRANT SELECT ON approvals TO ledgerline_reviewer;
GRANT UPDATE (status, decided_by, reason) ON approvals TO ledgerline_reviewer;

GRANT EXECUTE ON FUNCTION approvals_expire() TO ledgerline_app, ledgerline_reviewer;
