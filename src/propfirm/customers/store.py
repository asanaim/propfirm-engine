"""Customer records in PostgreSQL (schema `customers` by default).

Identifiers are short and fixed-width: CIF00000001 (customer), ORD00000001
(order), ACC00000001 (trading account), from database sequences.

Schema changes are numbered migrations (`propfirm.pgschema`); a new change
is a new number, never an edit.

Records and caches (CLAUDE.md: records are append-only):
- `order_events` is the record of every order; the status columns of
  `orders` (status, provider_ref, acc, failure, paid_at, provisioned_at) are
  a cache of `history.order_state`, written in the same transaction as each
  event and rebuilt by `rebuild_status`. Triggers refuse UPDATE and DELETE
  on `order_events` and `accounts`, and any change to an order's facts.
- `cif_events` is the record of every customer; `cif.status` is a cache of
  `history.cif_status`. `cif`, `cif_events` and `screenings` hold personal
  data, so they carry no such trigger: the code never updates or deletes
  them, and they stay erasable on a lawful request (data-protection work).

Money is whole cents (BIGINT); discount shares are stored as exact text
("1/10"); times are UTC milliseconds supplied by the caller.
"""

import json
from dataclasses import dataclass
from datetime import date
from fractions import Fraction
from typing import Any, Self

import asyncpg

from propfirm.customers.history import (
    ORDER_KINDS,
    OrderEvent,
    cif_status,
    order_state,
    placeholder_ref,
)
from propfirm.customers.notifications import (
    NoticeSource,
    block_notice,
    customer_contact,
    insert_notice,
    purchase_notice,
    wording,
)
from propfirm.customers.returned import order_returned
from propfirm.customers.sources import OrderConsent, OrderSource, SourceLine, sorted_lines
from propfirm.customers.terms import Terms, terms_from_json, terms_json, terms_of
from propfirm.pgschema import GUARD_DELETES, Conn, check_schema
from propfirm.pgschema import migrate as _migrate
from propfirm.policy import Policy, stage_of

_LOCK_CLASS = 0x63757374  # "cust"

_MIGRATIONS: tuple[tuple[int, str], ...] = (
    (
        1,
        """
        CREATE SEQUENCE {s}.cif_seq;
        CREATE SEQUENCE {s}.ord_seq;
        CREATE SEQUENCE {s}.acc_seq;
        CREATE TABLE {s}.cif (
            cif text PRIMARY KEY,
            subject text NOT NULL UNIQUE,
            email text NOT NULL,
            full_name text NOT NULL,
            date_of_birth date NOT NULL,
            residence_country text NOT NULL CHECK (residence_country ~ '^[A-Z]{{2}}$'),
            status text NOT NULL CHECK (status IN ('registered', 'blocked')),
            created_at bigint NOT NULL
        );
        CREATE TABLE {s}.cif_events (
            id bigserial PRIMARY KEY,
            cif text REFERENCES {s}.cif (cif),
            subject text NOT NULL,
            ts bigint NOT NULL,
            kind text NOT NULL,
            detail jsonb NOT NULL
        );
        CREATE INDEX ON {s}.cif_events (subject, id);
        CREATE TABLE {s}.screenings (
            id bigserial PRIMARY KEY,
            cif text NOT NULL REFERENCES {s}.cif (cif),
            provider text NOT NULL,
            result text NOT NULL CHECK (result IN ('clear', 'hit')),
            ts bigint NOT NULL,
            detail jsonb NOT NULL
        );
        CREATE TABLE {s}.discount_codes (
            code text PRIMARY KEY CHECK (code ~ '^[A-Z0-9-]{{3,32}}$'),
            discount text NOT NULL,
            active boolean NOT NULL,
            created_at bigint NOT NULL
        );
        CREATE TABLE {s}.orders (
            ord text PRIMARY KEY,
            cif text NOT NULL REFERENCES {s}.cif (cif),
            product_id text NOT NULL,
            size_cents bigint NOT NULL CHECK (size_cents > 0),
            list_price_cents bigint NOT NULL CHECK (list_price_cents > 0),
            discount_kind text NOT NULL,
            discount text NOT NULL,
            discount_code text REFERENCES {s}.discount_codes (code),
            price_cents bigint NOT NULL CHECK (price_cents >= 0),
            rsv_id text NOT NULL,
            status text NOT NULL
                CHECK (status IN ('pending', 'paid', 'provisioned', 'failed')),
            provider text NOT NULL,
            provider_ref text NOT NULL UNIQUE,
            acc text UNIQUE,
            failure text,
            created_at bigint NOT NULL,
            paid_at bigint,
            provisioned_at bigint
        );
        CREATE INDEX ON {s}.orders (cif, product_id);
        CREATE TABLE {s}.accounts (
            acc text PRIMARY KEY,
            cif text NOT NULL REFERENCES {s}.cif (cif),
            ord text NOT NULL UNIQUE REFERENCES {s}.orders (ord),
            product_id text NOT NULL,
            rsv_id text NOT NULL,
            size_cents bigint NOT NULL,
            created_at bigint NOT NULL
        );
        CREATE INDEX ON {s}.accounts (cif);
        """,
    ),
    (
        2,
        """
        CREATE TABLE {s}.order_events (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            ord text NOT NULL REFERENCES {s}.orders (ord),
            kind text NOT NULL CHECK (kind IN ('created', 'invoiced', 'paid',
                'payment_repeated', 'account_assigned', 'provision_attempted',
                'provisioned', 'failed')),
            ts bigint NOT NULL,
            detail jsonb NOT NULL
        );
        CREATE INDEX ON {s}.order_events (ord, id);
        CREATE FUNCTION {s}.append_only() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION '% is append-only', TG_TABLE_NAME;
        END $$;
        CREATE TRIGGER order_events_append_only BEFORE UPDATE OR DELETE ON {s}.order_events
            FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        CREATE TRIGGER accounts_append_only BEFORE UPDATE OR DELETE ON {s}.accounts
            FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        CREATE FUNCTION {s}.order_facts_fixed() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'orders are append-only';
            END IF;
            IF (NEW.ord, NEW.cif, NEW.product_id, NEW.size_cents, NEW.list_price_cents,
                NEW.discount_kind, NEW.discount, NEW.discount_code, NEW.price_cents,
                NEW.rsv_id, NEW.provider, NEW.created_at)
               IS DISTINCT FROM
               (OLD.ord, OLD.cif, OLD.product_id, OLD.size_cents, OLD.list_price_cents,
                OLD.discount_kind, OLD.discount, OLD.discount_code, OLD.price_cents,
                OLD.rsv_id, OLD.provider, OLD.created_at) THEN
                RAISE EXCEPTION 'order facts never change';
            END IF;
            RETURN NEW;
        END $$;
        CREATE TRIGGER orders_facts_fixed BEFORE UPDATE OR DELETE ON {s}.orders
            FOR EACH ROW EXECUTE FUNCTION {s}.order_facts_fixed();

        -- history for orders made before this migration, from their columns
        INSERT INTO {s}.order_events (ord, kind, ts, detail)
        SELECT ord, 'created', created_at, jsonb_build_object(
            'product_id', product_id, 'size_cents', size_cents,
            'list_price_cents', list_price_cents, 'discount_kind', discount_kind,
            'discount', discount, 'discount_code', discount_code,
            'price_cents', price_cents, 'rsv_id', rsv_id, 'provider', provider,
            'backfilled', true)
        FROM {s}.orders ORDER BY ord;
        INSERT INTO {s}.order_events (ord, kind, ts, detail)
        SELECT ord, 'invoiced', created_at,
            jsonb_build_object('provider_ref', provider_ref, 'backfilled', true)
        FROM {s}.orders WHERE provider_ref <> 'pending-' || ord ORDER BY ord;
        INSERT INTO {s}.order_events (ord, kind, ts, detail)
        SELECT ord, 'paid', paid_at, jsonb_build_object('backfilled', true)
        FROM {s}.orders WHERE paid_at IS NOT NULL ORDER BY ord;
        INSERT INTO {s}.order_events (ord, kind, ts, detail)
        SELECT ord, 'account_assigned', coalesce(paid_at, created_at),
            jsonb_build_object('acc', acc, 'backfilled', true)
        FROM {s}.orders WHERE acc IS NOT NULL ORDER BY ord;
        INSERT INTO {s}.order_events (ord, kind, ts, detail)
        SELECT ord, 'provisioned', provisioned_at,
            jsonb_build_object('acc', acc, 'journal_seq', NULL, 'backfilled', true)
        FROM {s}.orders WHERE status = 'provisioned' ORDER BY ord;
        INSERT INTO {s}.order_events (ord, kind, ts, detail)
        SELECT ord, 'failed', coalesce(paid_at, created_at),
            jsonb_build_object('reason', failure, 'journal_seq', NULL, 'backfilled', true)
        FROM {s}.orders WHERE status = 'failed' ORDER BY ord;
        """,
    ),
    (
        3,
        """
        CREATE SEQUENCE {s}.prg_seq;
        CREATE TABLE {s}.progressions (
            prg text PRIMARY KEY,
            from_acc text NOT NULL UNIQUE REFERENCES {s}.accounts (acc),
            cif text NOT NULL REFERENCES {s}.cif (cif),
            ord text NOT NULL REFERENCES {s}.orders (ord),
            product_id text NOT NULL,
            size_cents bigint NOT NULL CHECK (size_cents > 0),
            from_stage text NOT NULL CHECK (from_stage IN ('s1', 's2')),
            to_stage text CHECK (to_stage IN ('s2', 'funded')),
            passed_seq bigint NOT NULL,
            passed_at bigint NOT NULL,
            created_at bigint NOT NULL,
            status text NOT NULL CHECK (status IN ('provisioning', 'provisioned', 'failed',
                'review', 'approved', 'denied', 'blocked')),
            to_rsv_id text,
            to_acc text,
            failure text,
            decided_by text,
            decided_at bigint
        );
        CREATE INDEX ON {s}.progressions (cif);
        CREATE INDEX ON {s}.progressions (status);
        CREATE TABLE {s}.progression_events (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            prg text NOT NULL REFERENCES {s}.progressions (prg),
            kind text NOT NULL CHECK (kind IN ('created', 'account_assigned',
                'provision_attempted', 'provisioned', 'failed', 'approved', 'denied')),
            ts bigint NOT NULL,
            detail jsonb NOT NULL
        );
        CREATE INDEX ON {s}.progression_events (prg, id);
        CREATE TRIGGER progression_events_append_only
            BEFORE UPDATE OR DELETE ON {s}.progression_events
            FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        CREATE FUNCTION {s}.progression_facts_fixed() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'progressions are append-only';
            END IF;
            IF (NEW.prg, NEW.from_acc, NEW.cif, NEW.ord, NEW.product_id, NEW.size_cents,
                NEW.from_stage, NEW.to_stage, NEW.passed_seq, NEW.passed_at, NEW.created_at)
               IS DISTINCT FROM
               (OLD.prg, OLD.from_acc, OLD.cif, OLD.ord, OLD.product_id, OLD.size_cents,
                OLD.from_stage, OLD.to_stage, OLD.passed_seq, OLD.passed_at, OLD.created_at) THEN
                RAISE EXCEPTION 'progression facts never change';
            END IF;
            RETURN NEW;
        END $$;
        CREATE TRIGGER progressions_facts_fixed BEFORE UPDATE OR DELETE ON {s}.progressions
            FOR EACH ROW EXECUTE FUNCTION {s}.progression_facts_fixed();
        CREATE TABLE {s}.lifecycle_cursor (
            id smallint PRIMARY KEY CHECK (id = 1),
            seq bigint NOT NULL CHECK (seq >= 0)
        );
        INSERT INTO {s}.lifecycle_cursor (id, seq) VALUES (1, 0);

        -- every stage account of a challenge belongs to the order that bought it
        ALTER TABLE {s}.accounts ADD COLUMN stage text;
        ALTER TABLE {s}.accounts ADD COLUMN progression text REFERENCES {s}.progressions (prg);
        ALTER TABLE {s}.accounts DISABLE TRIGGER accounts_append_only;
        UPDATE {s}.accounts
            SET stage = substring(rsv_id from '-(s1|s2|funded)-v[0-9]+(?:-a[0-9]+)?$');
        ALTER TABLE {s}.accounts ENABLE TRIGGER accounts_append_only;
        ALTER TABLE {s}.accounts ALTER COLUMN stage SET NOT NULL;
        ALTER TABLE {s}.accounts ADD CHECK (stage IN ('s1', 's2', 'funded'));
        ALTER TABLE {s}.accounts DROP CONSTRAINT accounts_ord_key;
        CREATE INDEX ON {s}.accounts (ord);
        """,
    ),
    (
        4,
        """
        CREATE SEQUENCE {s}.onb_seq;
        CREATE SEQUENCE {s}.kyc_seq;
        CREATE SEQUENCE {s}.ctr_seq;
        -- identity checks: personal data, so no trigger (erasable on a lawful
        -- request); the code only ever inserts
        CREATE TABLE {s}.kyc_cases (
            kyc text PRIMARY KEY,
            cif text NOT NULL REFERENCES {s}.cif (cif),
            provider text NOT NULL,
            session_id text NOT NULL,
            url text NOT NULL,
            created_at bigint NOT NULL,
            UNIQUE (provider, session_id)
        );
        CREATE INDEX ON {s}.kyc_cases (cif);
        CREATE TABLE {s}.kyc_results (
            kyc text PRIMARY KEY REFERENCES {s}.kyc_cases (kyc),
            result text NOT NULL CHECK (result IN ('approved', 'declined')),
            full_name text,
            date_of_birth date,
            document_country text CHECK (document_country ~ '^[A-Z]{{2}}$'),
            ts bigint NOT NULL,
            detail jsonb NOT NULL,
            CHECK (result = 'declined' OR full_name IS NOT NULL)
        );
        CREATE TABLE {s}.onboardings (
            onb text PRIMARY KEY,
            cif text NOT NULL REFERENCES {s}.cif (cif),
            source text NOT NULL CHECK (source IN ('progression', 'order')),
            prg text UNIQUE REFERENCES {s}.progressions (prg),
            ord text NOT NULL REFERENCES {s}.orders (ord),
            product_id text NOT NULL,
            size_cents bigint NOT NULL CHECK (size_cents > 0),
            rsv_id text NOT NULL,
            created_at bigint NOT NULL,
            status text NOT NULL CHECK (status IN ('verification', 'verification_declined',
                'checks', 'review', 'rejected', 'contract', 'signature', 'signed',
                'provisioned', 'failed')),
            kyc text REFERENCES {s}.kyc_cases (kyc),
            kyc_attempts integer NOT NULL DEFAULT 0,
            acc text,
            contract text,
            failure text,
            CHECK ((source = 'progression') = (prg IS NOT NULL))
        );
        CREATE UNIQUE INDEX ON {s}.onboardings (ord) WHERE source = 'order';
        CREATE INDEX ON {s}.onboardings (cif);
        CREATE INDEX ON {s}.onboardings (status);
        CREATE TABLE {s}.onboarding_events (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            onb text NOT NULL REFERENCES {s}.onboardings (onb),
            kind text NOT NULL CHECK (kind IN ('created', 'kyc_requested', 'kyc_declined',
                'kyc_approved', 'screened', 'review_required', 'approved', 'denied',
                'rejected', 'cleared', 'account_assigned', 'contract_issued', 'signed',
                'provision_attempted', 'provisioned', 'failed')),
            ts bigint NOT NULL,
            detail jsonb NOT NULL
        );
        CREATE INDEX ON {s}.onboarding_events (onb, id);
        CREATE TRIGGER onboarding_events_append_only
            BEFORE UPDATE OR DELETE ON {s}.onboarding_events
            FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        CREATE FUNCTION {s}.onboarding_facts_fixed() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'onboardings are append-only';
            END IF;
            IF (NEW.onb, NEW.cif, NEW.source, NEW.prg, NEW.ord, NEW.product_id,
                NEW.size_cents, NEW.rsv_id, NEW.created_at)
               IS DISTINCT FROM
               (OLD.onb, OLD.cif, OLD.source, OLD.prg, OLD.ord, OLD.product_id,
                OLD.size_cents, OLD.rsv_id, OLD.created_at) THEN
                RAISE EXCEPTION 'onboarding facts never change';
            END IF;
            RETURN NEW;
        END $$;
        CREATE TRIGGER onboardings_facts_fixed BEFORE UPDATE OR DELETE ON {s}.onboardings
            FOR EACH ROW EXECUTE FUNCTION {s}.onboarding_facts_fixed();
        -- signed agreements are legal records: kept whole
        CREATE TABLE {s}.contracts (
            contract text PRIMARY KEY,
            onb text NOT NULL REFERENCES {s}.onboardings (onb),
            template text NOT NULL,
            sha256 text NOT NULL CHECK (sha256 ~ '^[0-9a-f]{{64}}$'),
            body text NOT NULL,
            draft boolean NOT NULL,
            created_at bigint NOT NULL
        );
        CREATE TRIGGER contracts_append_only BEFORE UPDATE OR DELETE ON {s}.contracts
            FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        ALTER TABLE {s}.accounts ADD COLUMN onboarding text REFERENCES {s}.onboardings (onb);
        """,
    ),
    (
        5,
        """
        CREATE SEQUENCE {s}.cas_seq;
        CREATE SEQUENCE {s}.alr_seq;
        CREATE TABLE {s}.cases (
            cas text PRIMARY KEY,
            cif text NOT NULL REFERENCES {s}.cif (cif),
            opened_at bigint NOT NULL,
            status text NOT NULL CHECK (status IN ('open', 'decision_pending', 'actioning',
                'closed')),
            severity text NOT NULL CHECK (severity IN ('low', 'medium', 'high')),
            due_at bigint NOT NULL,
            assignee text,
            outcome text CHECK (outcome IN ('cleared', 'warning', 'actioned')),
            proposed_by text,
            closed_at bigint
        );
        -- one case not closed per customer
        CREATE UNIQUE INDEX ON {s}.cases (cif) WHERE status <> 'closed';
        CREATE INDEX ON {s}.cases (status, due_at);
        CREATE TABLE {s}.case_events (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            cas text NOT NULL REFERENCES {s}.cases (cas),
            kind text NOT NULL CHECK (kind IN ('opened', 'alert', 'assigned', 'note',
                'closed', 'proposed', 'rejected', 'confirmed', 'applied', 'reopened')),
            ts bigint NOT NULL,
            detail jsonb NOT NULL
        );
        CREATE INDEX ON {s}.case_events (cas, id);
        CREATE TRIGGER case_events_append_only BEFORE UPDATE OR DELETE ON {s}.case_events
            FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        CREATE TABLE {s}.alerts (
            alr text PRIMARY KEY,
            cas text NOT NULL REFERENCES {s}.cases (cas),
            cif text NOT NULL REFERENCES {s}.cif (cif),
            acc text,
            source text NOT NULL,
            kind text NOT NULL CHECK (kind IN ('integrity', 'fraud', 'aml')),
            severity text NOT NULL CHECK (severity IN ('low', 'medium', 'high')),
            ts bigint NOT NULL,
            detail jsonb NOT NULL
        );
        CREATE INDEX ON {s}.alerts (cif);
        CREATE TRIGGER alerts_append_only BEFORE UPDATE OR DELETE ON {s}.alerts
            FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        CREATE FUNCTION {s}.case_facts_fixed() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'cases are append-only';
            END IF;
            IF (NEW.cas, NEW.cif, NEW.opened_at) IS DISTINCT FROM
               (OLD.cas, OLD.cif, OLD.opened_at) THEN
                RAISE EXCEPTION 'case facts never change';
            END IF;
            RETURN NEW;
        END $$;
        CREATE TRIGGER cases_facts_fixed BEFORE UPDATE OR DELETE ON {s}.cases
            FOR EACH ROW EXECUTE FUNCTION {s}.case_facts_fixed();
        """,
    ),
    (
        6,
        """
        CREATE SEQUENCE {s}.wal_seq;
        CREATE SEQUENCE {s}.po_seq;
        -- payout wallets: the latest per customer is in use; kept for the
        -- payout record (append-only)
        CREATE TABLE {s}.wallets (
            wal text PRIMARY KEY,
            cif text NOT NULL REFERENCES {s}.cif (cif),
            network text NOT NULL CHECK (network = 'TRC20'),
            address text NOT NULL CHECK (address ~ '^T[1-9A-HJ-NP-Za-km-z]{{33}}$'),
            added_at bigint NOT NULL,
            added_by text NOT NULL,
            detail jsonb NOT NULL
        );
        CREATE INDEX ON {s}.wallets (cif, added_at);
        CREATE TRIGGER wallets_append_only BEFORE UPDATE OR DELETE ON {s}.wallets
            FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        CREATE TABLE {s}.payouts (
            po text PRIMARY KEY,
            acc text NOT NULL REFERENCES {s}.accounts (acc),
            cif text NOT NULL REFERENCES {s}.cif (cif),
            ord text NOT NULL REFERENCES {s}.orders (ord),
            wal text NOT NULL REFERENCES {s}.wallets (wal),
            requested_at bigint NOT NULL,
            trader_amount_cents bigint NOT NULL CHECK (trader_amount_cents > 0),
            debit_cents bigint NOT NULL CHECK (debit_cents > 0),
            status text NOT NULL CHECK (status IN ('requested', 'approved', 'debited', 'sent',
                'paid', 'denied', 'cancelled', 'failed')),
            approvals integer NOT NULL DEFAULT 0,
            debited_at bigint,
            paid_at bigint,
            provider_ref text,
            failure text
        );
        -- one payout in progress per account
        CREATE UNIQUE INDEX ON {s}.payouts (acc) WHERE status IN ('requested', 'approved');
        CREATE INDEX ON {s}.payouts (status);
        CREATE INDEX ON {s}.payouts (ord);
        CREATE TABLE {s}.payout_events (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            po text NOT NULL REFERENCES {s}.payouts (po),
            kind text NOT NULL CHECK (kind IN ('requested', 'approved', 'denied', 'cancelled',
                'rechecked', 'failed', 'debit_attempted', 'debited', 'sent', 'send_failed',
                'paid')),
            ts bigint NOT NULL,
            detail jsonb NOT NULL
        );
        CREATE INDEX ON {s}.payout_events (po, id);
        CREATE TRIGGER payout_events_append_only BEFORE UPDATE OR DELETE ON {s}.payout_events
            FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        CREATE FUNCTION {s}.payout_facts_fixed() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'payouts are append-only';
            END IF;
            IF (NEW.po, NEW.acc, NEW.cif, NEW.ord, NEW.wal, NEW.requested_at,
                NEW.trader_amount_cents, NEW.debit_cents)
               IS DISTINCT FROM
               (OLD.po, OLD.acc, OLD.cif, OLD.ord, OLD.wal, OLD.requested_at,
                OLD.trader_amount_cents, OLD.debit_cents) THEN
                RAISE EXCEPTION 'payout facts never change';
            END IF;
            RETURN NEW;
        END $$;
        CREATE TRIGGER payouts_facts_fixed BEFORE UPDATE OR DELETE ON {s}.payouts
            FOR EACH ROW EXECUTE FUNCTION {s}.payout_facts_fixed();
        """,
    ),
    (
        7,
        """
        CREATE SEQUENCE {s}.ntf_seq;
        -- security emails (outbox); personal data: insert-only by the code,
        -- erasable
        CREATE TABLE {s}.notifications (
            ntf text PRIMARY KEY,
            cif text NOT NULL REFERENCES {s}.cif (cif),
            kind text NOT NULL CHECK (kind IN ('wallet_changed')),
            recipient text NOT NULL,
            subject text NOT NULL,
            body text NOT NULL,
            created_at bigint NOT NULL,
            detail jsonb NOT NULL
        );
        CREATE INDEX ON {s}.notifications (cif);
        CREATE TABLE {s}.notification_events (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            ntf text NOT NULL REFERENCES {s}.notifications (ntf) ON DELETE CASCADE,
            kind text NOT NULL CHECK (kind IN ('sent', 'failed')),
            ts bigint NOT NULL,
            detail jsonb NOT NULL
        );
        CREATE INDEX ON {s}.notification_events (ntf, id);
        CREATE TRIGGER notification_events_append_only BEFORE UPDATE ON {s}.notification_events
            FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        """,
    ),
    (
        8,
        """
        -- how far the news-violation sweep has read the engine journal
        CREATE TABLE {s}.news_cursor (
            id int PRIMARY KEY CHECK (id = 1),
            seq bigint NOT NULL
        );
        INSERT INTO {s}.news_cursor (id, seq) VALUES (1, 0);
        """,
    ),
    (
        9,
        """
        -- rule AC00 (8 Nov 2026): a review decision needs two people; the first
        -- is a proposal, a second person carries it out or rejects it
        ALTER TABLE {s}.progression_events DROP CONSTRAINT progression_events_kind_check;
        ALTER TABLE {s}.progression_events ADD CONSTRAINT progression_events_kind_check
            CHECK (kind IN ('created', 'account_assigned', 'provision_attempted',
                'provisioned', 'failed', 'approved', 'denied', 'proposed',
                'proposal_rejected'));
        ALTER TABLE {s}.onboarding_events DROP CONSTRAINT onboarding_events_kind_check;
        ALTER TABLE {s}.onboarding_events ADD CONSTRAINT onboarding_events_kind_check
            CHECK (kind IN ('created', 'kyc_requested', 'kyc_declined', 'kyc_approved',
                'screened', 'review_required', 'approved', 'denied', 'proposed',
                'proposal_rejected', 'rejected', 'cleared', 'account_assigned',
                'contract_issued', 'signed', 'provision_attempted', 'provisioned', 'failed'));
        """,
    ),
    (
        10,
        """
        -- market break rule (D-13.23, 13 Nov 2026): the trader is emailed when
        -- trades are closed before a market break
        ALTER TABLE {s}.notifications DROP CONSTRAINT notifications_kind_check;
        ALTER TABLE {s}.notifications ADD CONSTRAINT notifications_kind_check
            CHECK (kind IN ('wallet_changed', 'market_break_close'));
        -- how far the market-break sweep has read the engine journal
        CREATE TABLE {s}.break_cursor (
            id int PRIMARY KEY CHECK (id = 1),
            seq bigint NOT NULL
        );
        INSERT INTO {s}.break_cursor (id, seq) VALUES (1, 0);
        """,
    ),
    (
        11,
        """
        -- owner decision, 14 Nov 2026 (D-14.1): automatic emails only for
        -- serious matters; a market-break closure is not one, so its sweep is
        -- removed. The notice kind stays allowed for any row already written.
        DROP TABLE {s}.break_cursor;
        """,
    ),
    (
        12,
        """
        -- D-14.1 as amended 14 Nov 2026: an evaluation pass is emailed
        ALTER TABLE {s}.notifications DROP CONSTRAINT notifications_kind_check;
        ALTER TABLE {s}.notifications ADD CONSTRAINT notifications_kind_check
            CHECK (kind IN ('wallet_changed', 'market_break_close', 'stage_passed'));
        """,
    ),
    (
        13,
        """
        -- the public leaderboard (14 Nov 2026): a trader who opts out is
        -- left off it; one row per customer, removed when they opt back in
        CREATE TABLE {s}.leaderboard_hidden (
            cif text PRIMARY KEY REFERENCES {s}.cif (cif),
            hidden_at bigint NOT NULL
        );
        """,
    ),
    (
        14,
        """
        -- bad-price corrections (D-14.4): one person proposes, another
        -- approves; the engine inputs then reverse each account's effect
        CREATE SEQUENCE {s}.cor_seq;
        CREATE TABLE {s}.corrections (
            cor text PRIMARY KEY,
            symbol text NOT NULL,
            price_seq bigint NOT NULL,
            bad_price bigint NOT NULL,
            good_price bigint NOT NULL,
            price_ts bigint NOT NULL,
            reason text NOT NULL,
            items jsonb NOT NULL,
            status text NOT NULL CHECK (status IN ('proposed', 'applied', 'rejected')),
            proposed_by text NOT NULL,
            proposed_at bigint NOT NULL,
            decided_by text,
            decided_at bigint,
            outcome jsonb
        );
        CREATE UNIQUE INDEX corrections_one_open ON {s}.corrections (symbol, price_seq)
            WHERE status <> 'rejected';
        """,
    ),
    (
        15,
        """
        -- trader classes, first use (D-14.5): an account flagged for short
        -- holds is class C; staff set it back; every change kept
        CREATE TABLE {s}.account_class_changes (
            acc text NOT NULL REFERENCES {s}.accounts (acc),
            at bigint NOT NULL,
            class text NOT NULL CHECK (class IN ('A', 'B', 'C', 'D')),
            reason text NOT NULL,
            set_by text NOT NULL,
            PRIMARY KEY (acc, at)
        );
        """,
    ),
    (
        16,
        """
        -- scaling steps (D-14.8): the daily job proposes, staff approve, the
        -- engine adds the allocation; one open or applied step per number
        CREATE SEQUENCE {s}.scl_seq;
        CREATE TABLE {s}.scaling_steps (
            scl text PRIMARY KEY,
            acc text NOT NULL REFERENCES {s}.accounts (acc),
            ord text NOT NULL REFERENCES {s}.orders (ord),
            step integer NOT NULL CHECK (step >= 1),
            add_cents bigint NOT NULL CHECK (add_cents > 0),
            measures jsonb NOT NULL,
            status text NOT NULL CHECK (status IN ('proposed', 'applied', 'rejected')),
            proposed_at bigint NOT NULL,
            decided_by text,
            decided_at bigint,
            balance_after_cents bigint,
            outcome jsonb
        );
        CREATE UNIQUE INDEX scaling_one_per_step ON {s}.scaling_steps (acc, step)
            WHERE status <> 'rejected';
        """,
    ),
    (
        17,
        """
        -- retakes (D-13.6): the order bought at the retake price and the
        -- breached order it uses; a failed or lapsed order frees the breach
        CREATE TABLE {s}.retakes (
            ord text PRIMARY KEY REFERENCES {s}.orders (ord),
            of_ord text NOT NULL REFERENCES {s}.orders (ord),
            created_at bigint NOT NULL
        );
        CREATE INDEX ON {s}.retakes (of_ord);
        """,
    ),
    (
        18,
        """
        -- free trial (D-13.17): one per customer; a failed one does not count
        CREATE UNIQUE INDEX orders_one_trial ON {s}.orders (cif)
            WHERE rsv_id LIKE '%-trial' AND status <> 'failed';
        """,
    ),
    (
        19,
        """
        -- coupons screen (D-14.14): an end and a use limit per code, and
        -- every change kept (who, when, why)
        ALTER TABLE {s}.discount_codes
            ADD COLUMN expires_at bigint,
            ADD COLUMN max_uses integer CHECK (max_uses > 0),
            ADD COLUMN created_by text;
        CREATE TABLE {s}.discount_code_changes (
            id bigserial PRIMARY KEY,
            code text NOT NULL REFERENCES {s}.discount_codes (code),
            change text NOT NULL CHECK (change IN ('created', 'on', 'off')),
            by_login text NOT NULL,
            reason text NOT NULL,
            ts bigint NOT NULL
        );
        CREATE INDEX ON {s}.orders (discount_code) WHERE discount_code IS NOT NULL;
        """,
    ),
    (
        20,
        """
        -- referral ledger (D-14.15): each trader's code, who referred whom
        -- (once, at registration), and an append-only ledger of commission
        -- (one accrual per referred customer; a clawback is a new entry)
        CREATE TABLE {s}.referral_codes (
            cif text PRIMARY KEY REFERENCES {s}.cif (cif),
            code text NOT NULL UNIQUE CHECK (code ~ '^[A-Z0-9]{{8}}$'),
            created_at bigint NOT NULL
        );
        CREATE TABLE {s}.referrals (
            cif text PRIMARY KEY REFERENCES {s}.cif (cif),
            referrer_cif text NOT NULL REFERENCES {s}.cif (cif) CHECK (referrer_cif <> cif),
            code text NOT NULL,
            created_at bigint NOT NULL
        );
        CREATE INDEX ON {s}.referrals (referrer_cif);
        CREATE TABLE {s}.referral_entries (
            id bigserial PRIMARY KEY,
            referrer_cif text NOT NULL REFERENCES {s}.cif (cif),
            referred_cif text NOT NULL REFERENCES {s}.cif (cif),
            ord text NOT NULL REFERENCES {s}.orders (ord),
            kind text NOT NULL CHECK (kind IN ('accrued', 'clawback')),
            amount_cents bigint NOT NULL,
            available_at bigint NOT NULL,
            by_login text,
            reason text,
            ts bigint NOT NULL,
            CHECK ((kind = 'accrued') = (amount_cents > 0))
        );
        CREATE UNIQUE INDEX referral_one_entry ON {s}.referral_entries (ord, kind);
        CREATE INDEX ON {s}.referral_entries (referrer_cif);
        """,
    ),
    (
        21,
        """
        -- operator ledger (build plan step 3, D-14.16): the firm's own books,
        -- double entry in US cents, append-only; entries are made from the
        -- source records (idempotent by entry id) or by approved proposal
        CREATE TABLE {s}.ops_entries (
            entry_id text PRIMARY KEY,
            occurred_at bigint NOT NULL,
            kind text NOT NULL,
            reference text NOT NULL,
            memo text NOT NULL DEFAULT '',
            created_by text NOT NULL,
            created_at bigint NOT NULL
        );
        CREATE INDEX ON {s}.ops_entries (occurred_at);
        CREATE TABLE {s}.ops_postings (
            entry_id text NOT NULL REFERENCES {s}.ops_entries (entry_id),
            line integer NOT NULL,
            account text NOT NULL,
            amount_cents bigint NOT NULL CHECK (amount_cents <> 0),
            PRIMARY KEY (entry_id, line)
        );
        CREATE INDEX ON {s}.ops_postings (account);
        CREATE TRIGGER ops_entries_append_only BEFORE UPDATE OR DELETE ON {s}.ops_entries
            FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        CREATE TRIGGER ops_postings_append_only BEFORE UPDATE OR DELETE ON {s}.ops_postings
            FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        CREATE SEQUENCE {s}.exp_seq;
        CREATE TABLE {s}.ops_expenses (
            exp text PRIMARY KEY,
            category text NOT NULL,
            amount_cents bigint NOT NULL CHECK (amount_cents > 0),
            memo text NOT NULL,
            paid boolean NOT NULL,
            incurred_at bigint NOT NULL,
            proposed_by text NOT NULL,
            proposed_at bigint NOT NULL,
            status text NOT NULL CHECK (status IN ('proposed', 'approved', 'rejected')),
            decided_by text,
            decided_at bigint,
            reason text,
            CHECK (decided_by IS NULL OR decided_by <> proposed_by)
        );
        """,
    ),
    (
        22,
        """
        -- reconciliation (build plan step 3, line 6; D-14.21): a processor
        -- statement as uploaded, one row per line, matched to an order (money
        -- in) or a payout (money out) when it is read; append-only, a new
        -- upload is a new run
        CREATE SEQUENCE {s}.rec_seq;
        CREATE TABLE {s}.recon_runs (
            run text PRIMARY KEY,
            provider text NOT NULL,
            covers text NOT NULL CHECK (covers IN ('in', 'out', 'both')),
            period_from bigint NOT NULL,
            period_to bigint NOT NULL CHECK (period_to > period_from),
            filename text NOT NULL,
            sha256 text NOT NULL,
            uploaded_by text NOT NULL,
            uploaded_at bigint NOT NULL,
            UNIQUE (provider, sha256)
        );
        CREATE TABLE {s}.recon_lines (
            run text NOT NULL REFERENCES {s}.recon_runs (run),
            line integer NOT NULL,
            occurred_at bigint NOT NULL,
            reference text NOT NULL,
            direction text NOT NULL CHECK (direction IN ('in', 'out')),
            amount_cents bigint NOT NULL CHECK (amount_cents > 0),
            fee_cents bigint NOT NULL CHECK (fee_cents >= 0),
            currency text NOT NULL,
            status text NOT NULL CHECK (status IN ('matched', 'amount_differs',
                'not_settled', 'unmatched', 'repeated')),
            record text,
            expected_cents bigint,
            PRIMARY KEY (run, line)
        );
        CREATE INDEX ON {s}.recon_lines (reference);
        CREATE TRIGGER recon_runs_append_only BEFORE UPDATE OR DELETE ON {s}.recon_runs
            FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        CREATE TRIGGER recon_lines_append_only BEFORE UPDATE OR DELETE ON {s}.recon_lines
            FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        """,
    ),
    (
        23,
        """
        -- refunds and chargebacks (build plan step 3, line 7; D-14.22). A
        -- refund is proposed by one member of staff and decided by another;
        -- a chargeback is recorded by one and its outcome decided by another.
        CREATE SEQUENCE {s}.rfd_seq;
        CREATE TABLE {s}.refunds (
            rfd text PRIMARY KEY,
            ord text NOT NULL REFERENCES {s}.orders (ord),
            amount_cents bigint NOT NULL CHECK (amount_cents > 0),
            reason text NOT NULL,
            proposed_by text NOT NULL,
            proposed_at bigint NOT NULL,
            status text NOT NULL CHECK (status IN ('proposed', 'approved', 'rejected')),
            decided_by text,
            decided_at bigint,
            decision_reason text,
            ended_acc text,
            CHECK (decided_by IS NULL OR decided_by <> proposed_by)
        );
        CREATE INDEX ON {s}.refunds (ord);
        CREATE SEQUENCE {s}.cbk_seq;
        CREATE TABLE {s}.chargebacks (
            cbk text PRIMARY KEY,
            ord text NOT NULL REFERENCES {s}.orders (ord),
            cif text NOT NULL REFERENCES {s}.cif (cif),
            amount_cents bigint NOT NULL CHECK (amount_cents > 0),
            fee_cents bigint NOT NULL CHECK (fee_cents >= 0),
            provider_case text NOT NULL,
            reason text NOT NULL,
            received_at bigint NOT NULL,
            recorded_by text NOT NULL,
            recorded_at bigint NOT NULL,
            status text NOT NULL CHECK (status IN ('open', 'won', 'lost')),
            decided_by text,
            decided_at bigint,
            decision_reason text,
            cas text,
            ended_acc text,
            CHECK (decided_by IS NULL OR decided_by <> recorded_by)
        );
        CREATE INDEX ON {s}.chargebacks (ord);
        CREATE INDEX ON {s}.chargebacks (cif);
        """,
    ),
    (
        24,
        """
        -- reserve states and moves (D-14.23): each change of the coverage
        -- state as it was seen (append-only), and owners' top-ups and
        -- releases, proposed by one member of staff and decided by another
        CREATE TABLE {s}.reserve_states (
            seq bigserial PRIMARY KEY,
            at bigint NOT NULL,
            state text NOT NULL CHECK (state IN ('normal', 'amber', 'red', 'breach')),
            k text,
            reserve_cents bigint NOT NULL,
            required_cents bigint NOT NULL
        );
        CREATE TRIGGER reserve_states_append_only BEFORE UPDATE OR DELETE ON {s}.reserve_states
            FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        CREATE SEQUENCE {s}.rsm_seq;
        CREATE TABLE {s}.reserve_moves (
            rsm text PRIMARY KEY,
            kind text NOT NULL CHECK (kind IN ('topup', 'release')),
            amount_cents bigint NOT NULL CHECK (amount_cents > 0),
            reason text NOT NULL,
            proposed_by text NOT NULL,
            proposed_at bigint NOT NULL,
            status text NOT NULL CHECK (status IN ('proposed', 'approved', 'rejected')),
            decided_by text,
            decided_at bigint,
            decision_reason text,
            CHECK (decided_by IS NULL OR decided_by <> proposed_by)
        );
        """,
    ),
    (
        25,
        """
        -- receipts of manual payments (D-14.24): a bank transfer or other
        -- payment checked by hand; one member of staff records it, another
        -- confirms it, and only then is the order paid
        CREATE SEQUENCE {s}.rcp_seq;
        CREATE TABLE {s}.receipts (
            rcp text PRIMARY KEY,
            ord text NOT NULL REFERENCES {s}.orders (ord),
            amount_cents bigint NOT NULL CHECK (amount_cents > 0),
            reference text NOT NULL,
            received_at bigint NOT NULL,
            recorded_by text NOT NULL,
            recorded_at bigint NOT NULL,
            status text NOT NULL CHECK (status IN ('recorded', 'confirmed', 'rejected')),
            decided_by text,
            decided_at bigint,
            decision_reason text,
            CHECK (decided_by IS NULL OR decided_by <> recorded_by)
        );
        CREATE UNIQUE INDEX receipts_one_open ON {s}.receipts (ord)
            WHERE status IN ('recorded', 'confirmed');
        """,
    ),
    (
        26,
        """
        -- payout rails and withdrawal methods (D-14.25): the method a payout
        -- was asked for, its charge taken at request time, the currency
        -- sent; and transfers sent by hand, recorded with their transaction
        ALTER TABLE {s}.payouts ADD COLUMN method_id text;
        ALTER TABLE {s}.payouts ADD COLUMN charge_cents bigint NOT NULL DEFAULT 0
            CHECK (charge_cents >= 0);
        ALTER TABLE {s}.payouts ADD COLUMN currency text NOT NULL DEFAULT 'USDT';
        ALTER TABLE {s}.payouts ADD CONSTRAINT payouts_charge_below_amount
            CHECK (charge_cents < trader_amount_cents);
        CREATE TABLE {s}.payout_transfers (
            po text PRIMARY KEY REFERENCES {s}.payouts (po),
            tx_ref text NOT NULL,
            recorded_by text NOT NULL,
            recorded_at bigint NOT NULL
        );
        CREATE TRIGGER payout_transfers_append_only BEFORE UPDATE OR DELETE
            ON {s}.payout_transfers FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        """,
    ),
    (
        27,
        """
        -- payout networks (D-14.26): a wallet may be on any network built;
        -- the policy decides which are open for new wallets
        ALTER TABLE {s}.wallets DROP CONSTRAINT wallets_network_check;
        ALTER TABLE {s}.wallets DROP CONSTRAINT wallets_address_check;
        ALTER TABLE {s}.wallets ADD CONSTRAINT wallets_network_address CHECK (
            (network = 'TRC20' AND address ~ '^T[1-9A-HJ-NP-Za-km-z]{{33}}$')
            OR (network IN ('ERC20', 'BEP20', 'POLYGON') AND address ~ '^0x[0-9a-fA-F]{{40}}$')
        );
        """,
    ),
    (
        28,
        """
        -- identity clusters (build plan step 5, line 1; D-14.27): a link
        -- between two customers and why; derived from the records and
        -- rebuildable, so a link's evidence and last sighting are updated
        CREATE TABLE {s}.cluster_links (
            a_cif text NOT NULL REFERENCES {s}.cif (cif),
            b_cif text NOT NULL REFERENCES {s}.cif (cif),
            reason text NOT NULL CHECK (reason IN ('identity', 'wallet', 'trades')),
            evidence jsonb NOT NULL,
            first_seen bigint NOT NULL,
            last_seen bigint NOT NULL,
            PRIMARY KEY (a_cif, b_cif, reason),
            CHECK (a_cif < b_cif)
        );
        CREATE INDEX ON {s}.cluster_links (b_cif);
        """,
    ),
    (
        29,
        """
        -- request rate (D-14.31): a trading day on which an account went over
        -- the order request limit and was throttled; a repeat opens a case
        CREATE TABLE {s}.rate_days (
            acc text NOT NULL REFERENCES {s}.accounts (acc),
            day bigint NOT NULL,
            at bigint NOT NULL,
            requests integer NOT NULL,
            PRIMARY KEY (acc, day)
        );
        """,
    ),
    (
        30,
        """
        -- exposure desk (D-14.32): lot cap cut levels per symbol and side,
        -- as decided (append-only); the levels in force are a replay
        CREATE TABLE {s}.exposure_moves (
            seq bigserial PRIMARY KEY,
            at bigint NOT NULL,
            symbol text NOT NULL,
            side text NOT NULL CHECK (side IN ('buy', 'sell')),
            event text NOT NULL CHECK (event IN ('raise', 'under', 'over', 'restore')),
            level text NOT NULL CHECK (level IN ('halve', 'quarter')),
            ratio text NOT NULL,
            scenario text,
            policy_version bigint NOT NULL
        );
        CREATE TRIGGER exposure_moves_append_only BEFORE UPDATE OR DELETE
            ON {s}.exposure_moves FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        """,
    ),
    (
        31,
        """
        -- cohort alarm (D-14.33): a cohort above its zero edge bound, and the
        -- staff decision that clears it (both append-only)
        CREATE TABLE {s}.cohort_alarms (
            id bigserial PRIMARY KEY,
            kind text NOT NULL CHECK (kind IN ('product', 'affiliate')),
            key text NOT NULL,
            product_id text NOT NULL,
            resolved integer NOT NULL CHECK (resolved > 0),
            passed integer NOT NULL CHECK (passed >= 0 AND passed <= resolved),
            bound text NOT NULL,
            raised_at bigint NOT NULL
        );
        CREATE INDEX ON {s}.cohort_alarms (kind, key);
        CREATE TABLE {s}.cohort_clears (
            alarm bigint PRIMARY KEY REFERENCES {s}.cohort_alarms (id),
            cleared_at bigint NOT NULL,
            cleared_by text NOT NULL,
            reason text NOT NULL CHECK (reason <> '')
        );
        CREATE TRIGGER cohort_alarms_append_only BEFORE UPDATE OR DELETE
            ON {s}.cohort_alarms FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        CREATE TRIGGER cohort_clears_append_only BEFORE UPDATE OR DELETE
            ON {s}.cohort_clears FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        """,
    ),
    (
        32,
        """
        -- cohort alarm, four eyes (D-14.33): the first person's request to
        -- clear an alarm; a second person confirms it in cohort_clears
        CREATE TABLE {s}.cohort_clear_requests (
            alarm bigint PRIMARY KEY REFERENCES {s}.cohort_alarms (id),
            requested_at bigint NOT NULL,
            requested_by text NOT NULL,
            reason text NOT NULL CHECK (reason <> '')
        );
        CREATE TRIGGER cohort_clear_requests_append_only BEFORE UPDATE OR DELETE
            ON {s}.cohort_clear_requests FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        """,
    ),
    (
        33,
        """
        -- account sharing (D-14.35): each sign in once (no IP address; the
        -- device as a hash; the place in tenths of a degree), and each time a
        -- customer is asked to step up (both append-only)
        CREATE TABLE {s}.sign_ins (
            cif text NOT NULL REFERENCES {s}.cif (cif),
            at bigint NOT NULL,
            device text NOT NULL,
            country text,
            lat integer CHECK (lat BETWEEN -900 AND 900),
            lon integer CHECK (lon BETWEEN -1800 AND 1800),
            PRIMARY KEY (cif, at, device)
        );
        CREATE TABLE {s}.step_ups (
            cif text NOT NULL REFERENCES {s}.cif (cif),
            at bigint NOT NULL,
            reason text NOT NULL,
            PRIMARY KEY (cif, at)
        );
        CREATE TRIGGER sign_ins_append_only BEFORE UPDATE OR DELETE
            ON {s}.sign_ins FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        CREATE TRIGGER step_ups_append_only BEFORE UPDATE OR DELETE
            ON {s}.step_ups FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        """,
    ),
    (
        34,
        """
        -- stale price (D-14.36): each client fill better than the reference
        -- source by more than its spread, with the reference quote it was
        -- measured against (evidence). Never updated; deleted only by the
        -- licensed-data purge (the reference quote is the vendor's)
        CREATE TABLE {s}.stale_fills (
            acc text NOT NULL REFERENCES {s}.accounts (acc),
            position_id text NOT NULL,
            kind text NOT NULL CHECK (kind IN ('open', 'close')),
            ts bigint NOT NULL,
            symbol text NOT NULL,
            price bigint NOT NULL,
            ref_ts bigint NOT NULL,
            ref_bid bigint NOT NULL,
            ref_ask bigint NOT NULL,
            advantage bigint NOT NULL,
            PRIMARY KEY (acc, position_id, kind, ts)
        );
        CREATE INDEX ON {s}.stale_fills (acc, ts);
        CREATE FUNCTION {s}.no_update() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION '% is never updated', TG_TABLE_NAME;
        END;
        $$;
        CREATE TRIGGER stale_fills_no_update BEFORE UPDATE
            ON {s}.stale_fills FOR EACH ROW EXECUTE FUNCTION {s}.no_update();
        """,
    ),
    (
        35,
        """
        -- subscribers (rule AC25, D-15.1): each subscribe, confirm and
        -- unsubscribe with its consent record (append-only)
        CREATE TABLE {s}.subscriber_events (
            seq bigserial PRIMARY KEY,
            email text NOT NULL,
            kind text NOT NULL CHECK (kind IN ('subscribed', 'confirmed', 'unsubscribed')),
            at bigint NOT NULL,
            detail jsonb NOT NULL
        );
        CREATE INDEX ON {s}.subscriber_events (email, seq);
        CREATE TRIGGER subscriber_events_append_only BEFORE UPDATE OR DELETE
            ON {s}.subscriber_events FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        """,
    ),
    (
        36,
        """
        -- newsletter (D-15.2): campaigns, their two person decisions, the
        -- audience fixed at approval and each send attempt (all append-only)
        CREATE TABLE {s}.campaigns (
            id bigserial PRIMARY KEY,
            subject text NOT NULL CHECK (length(subject) BETWEEN 3 AND 200),
            body text NOT NULL CHECK (length(body) BETWEEN 10 AND 50000),
            created_by text NOT NULL,
            created_at bigint NOT NULL
        );
        CREATE TABLE {s}.campaign_events (
            seq bigserial PRIMARY KEY,
            campaign bigint NOT NULL REFERENCES {s}.campaigns (id),
            kind text NOT NULL CHECK (kind IN ('proposed', 'approved', 'rejected', 'cancelled')),
            by_whom text NOT NULL,
            at bigint NOT NULL,
            reason text
        );
        CREATE TABLE {s}.campaign_audience (
            campaign bigint NOT NULL REFERENCES {s}.campaigns (id),
            email text NOT NULL,
            PRIMARY KEY (campaign, email)
        );
        CREATE TABLE {s}.campaign_results (
            seq bigserial PRIMARY KEY,
            campaign bigint NOT NULL,
            email text NOT NULL,
            at bigint NOT NULL,
            outcome text NOT NULL CHECK (outcome IN ('sent', 'failed', 'skipped')),
            message_id text,
            unsubscribe_sha text,
            error text,
            FOREIGN KEY (campaign, email) REFERENCES {s}.campaign_audience (campaign, email)
        );
        CREATE INDEX ON {s}.campaign_results (campaign, email);
        CREATE INDEX ON {s}.campaign_results (unsubscribe_sha);
        CREATE TRIGGER campaigns_append_only BEFORE UPDATE OR DELETE
            ON {s}.campaigns FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        CREATE TRIGGER campaign_events_append_only BEFORE UPDATE OR DELETE
            ON {s}.campaign_events FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        CREATE TRIGGER campaign_audience_append_only BEFORE UPDATE OR DELETE
            ON {s}.campaign_audience FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        CREATE TRIGGER campaign_results_append_only BEFORE UPDATE OR DELETE
            ON {s}.campaign_results FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        """,
    ),
    (
        37,
        """
        -- deletion (rule AC27; D-15.4): the leaderboard opt-out becomes a
        -- record of each choice, latest wins, instead of a row deleted on
        -- opting back in; then every table is guarded against DELETE and
        -- TRUNCATE
        CREATE TABLE {s}.leaderboard_choices (
            id bigserial PRIMARY KEY,
            cif text NOT NULL REFERENCES {s}.cif (cif),
            visible boolean NOT NULL,
            ts bigint NOT NULL
        );
        CREATE INDEX ON {s}.leaderboard_choices (cif, id);
        CREATE TRIGGER leaderboard_choices_append_only BEFORE UPDATE OR DELETE
            ON {s}.leaderboard_choices FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        INSERT INTO {s}.leaderboard_choices (cif, visible, ts)
            SELECT cif, false, hidden_at FROM {s}.leaderboard_hidden ORDER BY hidden_at, cif;
        DROP TABLE {s}.leaderboard_hidden;
        COMMENT ON TABLE {s}.stale_fills IS
            'licensed: OANDA reference prices, purgeable (D-14.36)';
        CREATE FUNCTION {s}.leaderboard_shown(who text) RETURNS boolean
            LANGUAGE sql STABLE AS $fn$
            SELECT coalesce((SELECT visible FROM {s}.leaderboard_choices
                WHERE cif = who ORDER BY id DESC LIMIT 1), true)
        $fn$;
        """
        + GUARD_DELETES,
    ),
    (
        38,
        """
        -- erasure of personal data (rule AC27; D-15.5): one owner proposes,
        -- the other decides; an approval runs the erasure at once
        CREATE TABLE {s}.erasures (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            cif text NOT NULL REFERENCES {s}.cif (cif),
            reason text NOT NULL CHECK (length(reason) > 0),
            proposed_by text NOT NULL,
            proposed_at bigint NOT NULL
        );
        CREATE INDEX ON {s}.erasures (cif);
        CREATE TABLE {s}.erasure_decisions (
            erasure bigint PRIMARY KEY REFERENCES {s}.erasures (id),
            kind text NOT NULL CHECK (kind IN ('approved', 'rejected', 'cancelled')),
            decided_by text NOT NULL,
            decided_at bigint NOT NULL,
            reason text NOT NULL
        );
        CREATE TABLE {s}.erasure_runs (
            erasure bigint PRIMARY KEY REFERENCES {s}.erasure_decisions (erasure),
            ran_at bigint NOT NULL,
            erased jsonb NOT NULL
        );
        CREATE TRIGGER erasures_append_only BEFORE UPDATE OR DELETE ON {s}.erasures
            FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        CREATE TRIGGER erasure_decisions_append_only BEFORE UPDATE OR DELETE
            ON {s}.erasure_decisions FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        CREATE TRIGGER erasure_runs_append_only BEFORE UPDATE OR DELETE ON {s}.erasure_runs
            FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        -- an append-only row holding personal data may be overwritten only
        -- inside an approved erasure's own transaction, before its run is
        -- recorded; never deleted
        CREATE OR REPLACE FUNCTION {s}.append_only() RETURNS trigger LANGUAGE plpgsql AS $fn$
        DECLARE
            e text := current_setting('propfirm.erasure', true);
        BEGIN
            IF TG_OP = 'UPDATE'
                AND TG_TABLE_NAME IN ('sign_ins', 'wallets', 'contracts', 'subscriber_events',
                    'campaign_audience', 'campaign_results')
                AND e ~ '^[0-9]{{1,18}}$'
                AND EXISTS (SELECT 1 FROM {s}.erasure_decisions
                    WHERE erasure = e::bigint AND kind = 'approved')
                AND NOT EXISTS (SELECT 1 FROM {s}.erasure_runs WHERE erasure = e::bigint)
            THEN
                RETURN NEW;
            END IF;
            RAISE EXCEPTION '% is append-only', TG_TABLE_NAME;
        END $fn$;
        ALTER TABLE {s}.wallets DROP CONSTRAINT wallets_network_address;
        ALTER TABLE {s}.wallets ADD CONSTRAINT wallets_network_address CHECK (
            (network = 'TRC20' AND address ~ '^T[1-9A-HJ-NP-Za-km-z]{{33}}$')
            OR (network IN ('ERC20', 'BEP20', 'POLYGON') AND address ~ '^0x[0-9a-fA-F]{{40}}$')
            OR address = 'erased'
        );
        """
        + GUARD_DELETES,
    ),
    (
        39,
        """
        -- testimonials (rule AC09; D-15.6): a trader's words with the exact
        -- consent they ticked; withdrawing takes them off the site
        CREATE TABLE {s}.testimonials (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            cif text NOT NULL REFERENCES {s}.cif (cif),
            quote text NOT NULL,
            name text NOT NULL,
            country text NOT NULL,
            consent text NOT NULL,
            consent_version text NOT NULL CHECK (consent_version ~ '^[0-9a-f]{{12}}$'),
            created_at bigint NOT NULL
        );
        CREATE INDEX ON {s}.testimonials (cif);
        CREATE TABLE {s}.testimonial_withdrawals (
            testimonial bigint PRIMARY KEY REFERENCES {s}.testimonials (id),
            at bigint NOT NULL
        );
        CREATE TRIGGER testimonials_append_only BEFORE UPDATE OR DELETE ON {s}.testimonials
            FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        CREATE TRIGGER testimonial_withdrawals_append_only BEFORE UPDATE OR DELETE
            ON {s}.testimonial_withdrawals FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        -- an erasure (D-15.5) also overwrites a testimonial's words and name
        CREATE OR REPLACE FUNCTION {s}.append_only() RETURNS trigger LANGUAGE plpgsql AS $fn$
        DECLARE
            e text := current_setting('propfirm.erasure', true);
        BEGIN
            IF TG_OP = 'UPDATE'
                AND TG_TABLE_NAME IN ('sign_ins', 'wallets', 'contracts', 'subscriber_events',
                    'campaign_audience', 'campaign_results', 'testimonials')
                AND e ~ '^[0-9]{{1,18}}$'
                AND EXISTS (SELECT 1 FROM {s}.erasure_decisions
                    WHERE erasure = e::bigint AND kind = 'approved')
                AND NOT EXISTS (SELECT 1 FROM {s}.erasure_runs WHERE erasure = e::bigint)
            THEN
                RETURN NEW;
            END IF;
            RAISE EXCEPTION '% is append-only', TG_TABLE_NAME;
        END $fn$;
        """
        + GUARD_DELETES,
    ),
    (
        40,
        """
        -- support tickets, disputes and appeals (rule AC21; D-15.7): every
        -- message, file and step is a record; status is derived from them
        CREATE SEQUENCE {s}.tkt_seq;
        CREATE TABLE {s}.tickets (
            tkt text PRIMARY KEY CHECK (tkt ~ '^TKT[0-9]{{8}}$'),
            cif text NOT NULL REFERENCES {s}.cif (cif),
            category text NOT NULL CHECK (category IN ('general', 'billing', 'technical',
                'rules', 'kyc', 'payout', 'access', 'complaint', 'breach_dispute',
                'payout_dispute')),
            subject text NOT NULL,
            acc text REFERENCES {s}.accounts (acc),
            po text REFERENCES {s}.payouts (po),
            created_at bigint NOT NULL,
            CHECK (category <> 'breach_dispute' OR acc IS NOT NULL),
            CHECK (category <> 'payout_dispute' OR po IS NOT NULL)
        );
        CREATE INDEX ON {s}.tickets (cif);
        -- one dispute per breach and per denied payout
        CREATE UNIQUE INDEX ON {s}.tickets (acc) WHERE category = 'breach_dispute';
        CREATE UNIQUE INDEX ON {s}.tickets (po) WHERE category = 'payout_dispute';
        CREATE TABLE {s}.ticket_messages (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            tkt text NOT NULL REFERENCES {s}.tickets (tkt),
            cif text NOT NULL REFERENCES {s}.cif (cif),
            staff text,  -- the employee's login; NULL: the trader wrote it
            body text NOT NULL,
            at bigint NOT NULL
        );
        CREATE INDEX ON {s}.ticket_messages (tkt, id);
        CREATE TABLE {s}.ticket_files (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            message bigint NOT NULL REFERENCES {s}.ticket_messages (id),
            name text NOT NULL,
            mime text NOT NULL CHECK (mime IN ('image/png', 'image/jpeg', 'application/pdf')),
            size integer NOT NULL CHECK (size > 0),
            sha256 text NOT NULL CHECK (sha256 ~ '^[0-9a-f]{{64}}$'),
            content bytea NOT NULL
        );
        CREATE INDEX ON {s}.ticket_files (message);
        CREATE TABLE {s}.ticket_events (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            tkt text NOT NULL REFERENCES {s}.tickets (tkt),
            kind text NOT NULL CHECK (kind IN ('closed', 'reopened', 'taken', 'decided',
                'appealed', 'appeal_decided')),
            actor text NOT NULL,
            at bigint NOT NULL,
            detail jsonb NOT NULL
        );
        CREATE INDEX ON {s}.ticket_events (tkt, id);
        CREATE TRIGGER tickets_append_only BEFORE UPDATE OR DELETE ON {s}.tickets
            FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        CREATE TRIGGER ticket_messages_append_only BEFORE UPDATE OR DELETE
            ON {s}.ticket_messages FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        CREATE TRIGGER ticket_files_append_only BEFORE UPDATE OR DELETE ON {s}.ticket_files
            FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        CREATE TRIGGER ticket_events_append_only BEFORE UPDATE OR DELETE ON {s}.ticket_events
            FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        ALTER TABLE {s}.notifications DROP CONSTRAINT notifications_kind_check;
        ALTER TABLE {s}.notifications ADD CONSTRAINT notifications_kind_check
            CHECK (kind IN ('wallet_changed', 'market_break_close', 'stage_passed',
                'ticket_answered'));
        -- an erasure (D-15.5) also overwrites ticket subjects, messages and files
        CREATE OR REPLACE FUNCTION {s}.append_only() RETURNS trigger LANGUAGE plpgsql AS $fn$
        DECLARE
            e text := current_setting('propfirm.erasure', true);
        BEGIN
            IF TG_OP = 'UPDATE'
                AND TG_TABLE_NAME IN ('sign_ins', 'wallets', 'contracts', 'subscriber_events',
                    'campaign_audience', 'campaign_results', 'testimonials', 'tickets',
                    'ticket_messages', 'ticket_files')
                AND e ~ '^[0-9]{{1,18}}$'
                AND EXISTS (SELECT 1 FROM {s}.erasure_decisions
                    WHERE erasure = e::bigint AND kind = 'approved')
                AND NOT EXISTS (SELECT 1 FROM {s}.erasure_runs WHERE erasure = e::bigint)
            THEN
                RETURN NEW;
            END IF;
            RAISE EXCEPTION '% is append-only', TG_TABLE_NAME;
        END $fn$;
        """
        + GUARD_DELETES,
    ),
    (
        41,
        """
        -- D-14.1 built (D-15.8): the serious events are emailed
        ALTER TABLE {s}.notifications DROP CONSTRAINT notifications_kind_check;
        ALTER TABLE {s}.notifications ADD CONSTRAINT notifications_kind_check
            CHECK (kind IN ('wallet_changed', 'market_break_close', 'stage_passed',
                'ticket_answered', 'purchase_paid', 'account_breached', 'account_voided',
                'customer_blocked', 'refund_approved', 'chargeback_recorded',
                'payout_update'));
        """
        + GUARD_DELETES,
    ),
    (
        42,
        """
        -- the weekly account statement (D-15.10): one per trader and week;
        -- a trader's choice to receive it, append-only (on until turned off)
        CREATE TABLE {s}.statements (
            cif text NOT NULL REFERENCES {s}.cif (cif),
            period_end bigint NOT NULL,
            accounts integer NOT NULL CHECK (accounts >= 0),
            at bigint NOT NULL,
            PRIMARY KEY (cif, period_end)
        );
        CREATE TABLE {s}.statement_choices (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            cif text NOT NULL REFERENCES {s}.cif (cif),
            wanted boolean NOT NULL,
            at bigint NOT NULL
        );
        CREATE INDEX ON {s}.statement_choices (cif, id);
        CREATE TRIGGER statements_append_only BEFORE UPDATE OR DELETE ON {s}.statements
            FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        CREATE TRIGGER statement_choices_append_only BEFORE UPDATE OR DELETE
            ON {s}.statement_choices FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        ALTER TABLE {s}.notifications DROP CONSTRAINT notifications_kind_check;
        ALTER TABLE {s}.notifications ADD CONSTRAINT notifications_kind_check
            CHECK (kind IN ('wallet_changed', 'market_break_close', 'stage_passed',
                'ticket_answered', 'purchase_paid', 'account_breached', 'account_voided',
                'customer_blocked', 'refund_approved', 'chargeback_recorded',
                'payout_update', 'account_statement'));
        """
        + GUARD_DELETES,
    ),
    (
        43,
        """
        -- rule AC03: the money terms each order was bought on
        CREATE TABLE {s}.order_terms (
            ord text PRIMARY KEY REFERENCES {s}.orders (ord),
            terms jsonb NOT NULL,
            recorded_at bigint NOT NULL
        );
        CREATE FUNCTION {s}.terms_fixed() RETURNS trigger LANGUAGE plpgsql AS $fn$
        BEGIN
            RAISE EXCEPTION 'the terms an order was bought on never change (rule AC03)';
        END $fn$;
        CREATE TRIGGER order_terms_fixed BEFORE UPDATE ON {s}.order_terms
            FOR EACH ROW EXECUTE FUNCTION {s}.terms_fixed();
        """
        + GUARD_DELETES,
    ),
    (
        44,
        """
        -- D-15.26: the key certificates' check codes are made with, made once
        -- by the first API to start (unless PROPFIRM_DOCUMENTS_KEY is set) and
        -- never changed: a new key would void every code already printed
        CREATE TABLE {s}.document_key (
            id smallint PRIMARY KEY CHECK (id = 1),
            key bytea NOT NULL CHECK (octet_length(key) >= 32),
            created_at bigint NOT NULL
        );
        CREATE FUNCTION {s}.document_key_fixed() RETURNS trigger LANGUAGE plpgsql AS $fn$
        BEGIN
            RAISE EXCEPTION 'the documents key never changes (D-15.26)';
        END $fn$;
        CREATE TRIGGER document_key_fixed BEFORE UPDATE ON {s}.document_key
            FOR EACH ROW EXECUTE FUNCTION {s}.document_key_fixed();
        """
        + GUARD_DELETES,
    ),
    (
        45,
        """
        -- audit pass 3, D03: two people for money that leaves or comes back
        -- (owner, 8 Nov 2026: every decision has a proposer and an approver).
        -- A payout sent by hand is paid once a second person confirms the
        -- recorded transfer.
        CREATE TABLE {s}.payout_transfer_checks (
            po text PRIMARY KEY REFERENCES {s}.payout_transfers (po),
            confirmed_by text NOT NULL,
            confirmed_at bigint NOT NULL
        );
        CREATE TRIGGER payout_transfer_checks_append_only BEFORE UPDATE OR DELETE
            ON {s}.payout_transfer_checks FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        -- a commission clawback: one proposes, another decides
        CREATE TABLE {s}.referral_clawbacks (
            id bigserial PRIMARY KEY,
            ord text NOT NULL REFERENCES {s}.orders (ord),
            proposed_by text NOT NULL,
            reason text NOT NULL,
            proposed_at bigint NOT NULL
        );
        CREATE INDEX ON {s}.referral_clawbacks (ord);
        CREATE TABLE {s}.referral_clawback_decisions (
            id bigint PRIMARY KEY REFERENCES {s}.referral_clawbacks (id),
            approved boolean NOT NULL,
            decided_by text NOT NULL,
            reason text NOT NULL,
            decided_at bigint NOT NULL
        );
        CREATE TRIGGER referral_clawbacks_append_only BEFORE UPDATE OR DELETE
            ON {s}.referral_clawbacks FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        CREATE TRIGGER referral_clawback_decisions_append_only BEFORE UPDATE OR DELETE
            ON {s}.referral_clawback_decisions FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        """
        + GUARD_DELETES,
    ),
    (
        46,
        """
        -- rule AC12, D-15.42: browser notifications beside the emails. A
        -- browser's push address and keys are personal data: insert-only by
        -- the code, erasable. Turning one off, and every push attempt, are
        -- append-only.
        CREATE SEQUENCE {s}.psb_seq;
        CREATE TABLE {s}.push_subscriptions (
            psb text PRIMARY KEY,
            cif text NOT NULL REFERENCES {s}.cif (cif),
            endpoint text NOT NULL,
            p256dh text NOT NULL,
            auth text NOT NULL,
            created_at bigint NOT NULL
        );
        CREATE INDEX ON {s}.push_subscriptions (cif);
        CREATE INDEX ON {s}.push_subscriptions (endpoint);
        CREATE TABLE {s}.push_subscription_ends (
            psb text PRIMARY KEY REFERENCES {s}.push_subscriptions (psb),
            reason text NOT NULL
                CHECK (reason IN ('trader', 'gone', 'replaced', 'moved', 'erased')),
            ended_at bigint NOT NULL
        );
        CREATE TABLE {s}.push_events (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            ntf text NOT NULL REFERENCES {s}.notifications (ntf),
            psb text NOT NULL REFERENCES {s}.push_subscriptions (psb),
            kind text NOT NULL CHECK (kind IN ('sent', 'failed', 'gone')),
            ts bigint NOT NULL,
            detail jsonb NOT NULL
        );
        CREATE INDEX ON {s}.push_events (ntf, psb);
        CREATE TRIGGER push_subscription_ends_append_only BEFORE UPDATE OR DELETE
            ON {s}.push_subscription_ends FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        CREATE TRIGGER push_events_append_only BEFORE UPDATE OR DELETE
            ON {s}.push_events FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        """
        + GUARD_DELETES,
    ),
    (
        47,
        """
        -- plan section 10, line 7, D-15.50: the early warnings before a
        -- breach, pushed to the trader's browsers and never emailed
        ALTER TABLE {s}.notifications DROP CONSTRAINT notifications_kind_check;
        ALTER TABLE {s}.notifications ADD CONSTRAINT notifications_kind_check
            CHECK (kind IN ('wallet_changed', 'market_break_close', 'stage_passed',
                'ticket_answered', 'purchase_paid', 'account_breached', 'account_voided',
                'customer_blocked', 'refund_approved', 'chargeback_recorded',
                'payout_update', 'account_statement', 'loss_warning'));
        """
        + GUARD_DELETES,
    ),
    (
        48,
        """
        -- plan section 11, line 1, D-15.52: where each order came from, for
        -- the sales by source report; one row per order, written with it
        CREATE TABLE {s}.order_sources (
            ord text PRIMARY KEY REFERENCES {s}.orders (ord),
            channel text NOT NULL CHECK (channel IN
                ('partner', 'paid', 'email', 'social', 'search', 'other', 'direct')),
            partner text,
            source text,
            medium text,
            campaign text,
            referrer_host text,
            recorded_at bigint NOT NULL
        );
        CREATE INDEX ON {s}.order_sources (channel, partner);
        CREATE TRIGGER order_sources_append_only BEFORE UPDATE OR DELETE
            ON {s}.order_sources FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        """
        + GUARD_DELETES,
    ),
    (
        49,
        """
        -- plan section 11, line 3, D-15.54: marketing messages as a channel
        -- of their own. Each trader's choice per channel with the wording
        -- version they saw (latest wins; the consent record, rule AC25),
        -- the messages and their two person decisions (rule AC00), and
        -- their outbox kinds: a push row and, while the operator allows
        -- it, an email row
        CREATE TABLE {s}.marketing_choices (
            id bigserial PRIMARY KEY,
            cif text NOT NULL REFERENCES {s}.cif (cif),
            channel text NOT NULL CHECK (channel IN ('notice', 'push', 'email')),
            wanted boolean NOT NULL,
            wording_version text NOT NULL CHECK (wording_version ~ '^[0-9a-f]{{12}}$'),
            ts bigint NOT NULL
        );
        CREATE INDEX ON {s}.marketing_choices (cif, channel, id);
        CREATE TRIGGER marketing_choices_append_only BEFORE UPDATE OR DELETE
            ON {s}.marketing_choices FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        CREATE TABLE {s}.marketing_messages (
            id bigserial PRIMARY KEY,
            title text NOT NULL CHECK (length(title) BETWEEN 3 AND 80),
            body text NOT NULL CHECK (length(body) BETWEEN 10 AND 600),
            link text NOT NULL,
            created_by text NOT NULL,
            created_at bigint NOT NULL
        );
        CREATE TRIGGER marketing_messages_append_only BEFORE UPDATE OR DELETE
            ON {s}.marketing_messages FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        CREATE TABLE {s}.marketing_events (
            seq bigserial PRIMARY KEY,
            message bigint NOT NULL REFERENCES {s}.marketing_messages (id),
            kind text NOT NULL CHECK (kind IN ('proposed', 'approved', 'rejected', 'cancelled')),
            by_whom text NOT NULL,
            at bigint NOT NULL,
            reason text
        );
        CREATE INDEX ON {s}.marketing_events (message, seq);
        CREATE TRIGGER marketing_events_append_only BEFORE UPDATE OR DELETE
            ON {s}.marketing_events FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        ALTER TABLE {s}.notifications DROP CONSTRAINT notifications_kind_check;
        ALTER TABLE {s}.notifications ADD CONSTRAINT notifications_kind_check
            CHECK (kind IN ('wallet_changed', 'market_break_close', 'stage_passed',
                'ticket_answered', 'purchase_paid', 'account_breached', 'account_voided',
                'customer_blocked', 'refund_approved', 'chargeback_recorded',
                'payout_update', 'account_statement', 'loss_warning', 'marketing',
                'marketing_email'));
        """
        + GUARD_DELETES,
    ),
    (
        50,
        """
        -- plan section 11, line 4, D-15.56 and D-15.57: the trader's answer
        -- to a review request, one per paid payout or per account that ended
        -- in a breach: they opened the review page or dismissed the request.
        -- No reward is offered, so none is recorded
        CREATE TABLE {s}.review_answers (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            cif text NOT NULL REFERENCES {s}.cif (cif),
            po text UNIQUE REFERENCES {s}.payouts (po),
            acc text UNIQUE REFERENCES {s}.accounts (acc),
            answer text NOT NULL CHECK (answer IN ('opened', 'dismissed')),
            ts bigint NOT NULL,
            CHECK ((po IS NULL) <> (acc IS NULL))
        );
        CREATE INDEX ON {s}.review_answers (cif, ts);
        CREATE TRIGGER review_answers_append_only BEFORE UPDATE OR DELETE
            ON {s}.review_answers FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        -- D-15.57: the trader's choice to be asked for reviews or not, from
        -- the profile page or the request's own button; the latest stands,
        -- none means the policy's `ask_default`
        CREATE TABLE {s}.review_choices (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            cif text NOT NULL REFERENCES {s}.cif (cif),
            wanted boolean NOT NULL,
            ts bigint NOT NULL
        );
        CREATE INDEX ON {s}.review_choices (cif, id);
        CREATE TRIGGER review_choices_append_only BEFORE UPDATE OR DELETE
            ON {s}.review_choices FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        """
        + GUARD_DELETES,
    ),
    (
        51,
        """
        -- D-15.59: partner commission used. A spend pays the whole price of
        -- one order with commission; a cash out sends commission to the
        -- partner's payout wallet in USDT, from request to paid in its own
        -- append-only history. Neither row ever changes
        CREATE TABLE {s}.commission_spends (
            ord text PRIMARY KEY REFERENCES {s}.orders (ord),
            cif text NOT NULL REFERENCES {s}.cif (cif),
            amount_cents bigint NOT NULL CHECK (amount_cents > 0),
            ts bigint NOT NULL
        );
        CREATE INDEX ON {s}.commission_spends (cif);
        CREATE TRIGGER commission_spends_append_only BEFORE UPDATE OR DELETE
            ON {s}.commission_spends FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        CREATE SEQUENCE {s}.cco_seq;
        CREATE TABLE {s}.commission_cashouts (
            cco text PRIMARY KEY,
            cif text NOT NULL REFERENCES {s}.cif (cif),
            wal text NOT NULL REFERENCES {s}.wallets (wal),
            amount_cents bigint NOT NULL CHECK (amount_cents > 0),
            requested_at bigint NOT NULL
        );
        CREATE INDEX ON {s}.commission_cashouts (cif);
        CREATE TRIGGER commission_cashouts_append_only BEFORE UPDATE OR DELETE
            ON {s}.commission_cashouts FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        CREATE TABLE {s}.commission_cashout_events (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            cco text NOT NULL REFERENCES {s}.commission_cashouts (cco),
            kind text NOT NULL CHECK (kind IN ('requested', 'proposed', 'proposal_rejected',
                'approved', 'denied', 'cancelled', 'sent', 'send_failed', 'paid')),
            ts bigint NOT NULL,
            detail jsonb NOT NULL
        );
        CREATE INDEX ON {s}.commission_cashout_events (cco, id);
        CREATE TRIGGER commission_cashout_events_append_only BEFORE UPDATE OR DELETE
            ON {s}.commission_cashout_events FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        """
        + GUARD_DELETES,
    ),
    (
        52,
        """
        -- plan section 11, line 5, D-15.61: an unpaid order the trader set
        -- aside with "Not now" on the home page reminder, one per order; the
        -- order is not reminded of again. The order itself is unchanged
        CREATE TABLE {s}.unpaid_dismissals (
            ord text PRIMARY KEY REFERENCES {s}.orders (ord),
            cif text NOT NULL REFERENCES {s}.cif (cif),
            ts bigint NOT NULL
        );
        CREATE INDEX ON {s}.unpaid_dismissals (cif);
        CREATE TRIGGER unpaid_dismissals_append_only BEFORE UPDATE OR DELETE
            ON {s}.unpaid_dismissals FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        """
        + GUARD_DELETES,
    ),
    (
        53,
        """
        -- plan section 11, line 6, D-15.62: a partner's commission stopped by
        -- one member of staff, resumed by two (one asks, another confirms);
        -- the state is read from the events in order
        CREATE TABLE {s}.partner_commission_events (
            id bigserial PRIMARY KEY,
            cif text NOT NULL REFERENCES {s}.cif (cif),
            kind text NOT NULL CHECK (kind IN ('stopped', 'resume_asked', 'resumed')),
            by_login text NOT NULL,
            reason text NOT NULL CHECK (reason <> ''),
            ts bigint NOT NULL
        );
        CREATE INDEX ON {s}.partner_commission_events (cif);
        CREATE TRIGGER partner_commission_events_append_only BEFORE UPDATE OR DELETE
            ON {s}.partner_commission_events FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        """
        + GUARD_DELETES,
    ),
    (
        54,
        """
        -- plan section 10, line 6, D-15.65: a trader's personal tokens for
        -- the read-only trader API. Only the token's SHA-256 is kept, never
        -- the token; a revocation is a row of its own, and each day a token
        -- was used is one row (its first use that day)
        CREATE SEQUENCE {s}.tok_seq;
        CREATE TABLE {s}.api_tokens (
            tok text PRIMARY KEY,
            cif text NOT NULL REFERENCES {s}.cif (cif),
            name text NOT NULL CHECK (length(name) BETWEEN 1 AND 40),
            hash text NOT NULL UNIQUE CHECK (hash ~ '^[0-9a-f]{{64}}$'),
            hint text NOT NULL,
            created_at bigint NOT NULL,
            expires_at bigint NOT NULL CHECK (expires_at > created_at)
        );
        CREATE INDEX ON {s}.api_tokens (cif);
        CREATE TRIGGER api_tokens_append_only BEFORE UPDATE OR DELETE
            ON {s}.api_tokens FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        CREATE TABLE {s}.api_token_revocations (
            tok text PRIMARY KEY REFERENCES {s}.api_tokens (tok),
            by_whom text NOT NULL,
            ts bigint NOT NULL
        );
        CREATE TRIGGER api_token_revocations_append_only BEFORE UPDATE OR DELETE
            ON {s}.api_token_revocations FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        CREATE TABLE {s}.api_token_days (
            tok text NOT NULL REFERENCES {s}.api_tokens (tok),
            day bigint NOT NULL,
            first_at bigint NOT NULL,
            PRIMARY KEY (tok, day)
        );
        CREATE TRIGGER api_token_days_append_only BEFORE UPDATE OR DELETE
            ON {s}.api_token_days FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        """
        + GUARD_DELETES,
    ),
    (
        55,
        """
        -- plan section 9, part A, line 9, D-15.75: a trader's time zone and
        -- which notices reach them by email and by push; the latest row
        -- stands, a notice obeys the choice in force when it was written
        CREATE TABLE {s}.time_zone_choices (
            id bigserial PRIMARY KEY,
            cif text NOT NULL REFERENCES {s}.cif (cif),
            zone text NOT NULL CHECK (length(zone) <= 64),
            at bigint NOT NULL
        );
        CREATE INDEX ON {s}.time_zone_choices (cif, id);
        CREATE TRIGGER time_zone_choices_append_only BEFORE UPDATE OR DELETE
            ON {s}.time_zone_choices FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        CREATE TABLE {s}.notice_choices (
            id bigserial PRIMARY KEY,
            cif text NOT NULL REFERENCES {s}.cif (cif),
            kind text NOT NULL,
            channel text NOT NULL CHECK (channel IN ('email', 'push')),
            wanted boolean NOT NULL,
            at bigint NOT NULL
        );
        CREATE INDEX ON {s}.notice_choices (cif, kind, channel, id);
        CREATE TRIGGER notice_choices_append_only BEFORE UPDATE OR DELETE
            ON {s}.notice_choices FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        """
        + GUARD_DELETES,
    ),
    (
        56,
        """
        -- D-15.80: what the buyer agreed to with each order, written in the
        -- order's own transaction: the policy pages in force as
        -- [[slug, version], ...] and whether the checkout boxes were ticked
        CREATE TABLE {s}.order_consents (
            ord text PRIMARY KEY REFERENCES {s}.orders (ord),
            pages jsonb NOT NULL CHECK (jsonb_typeof(pages) = 'array'),
            ticked boolean NOT NULL,
            at bigint NOT NULL
        );
        CREATE TRIGGER order_consents_append_only BEFORE UPDATE OR DELETE
            ON {s}.order_consents FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        """
        + GUARD_DELETES,
    ),
    (
        57,
        """
        -- D-15.86: the name on a trader's certificates (full, first name and
        -- initial, or a nickname); the latest row stands
        CREATE TABLE {s}.certificate_names (
            id bigserial PRIMARY KEY,
            cif text NOT NULL REFERENCES {s}.cif (cif),
            style text NOT NULL CHECK (style IN ('full', 'short', 'nickname')),
            nickname text CHECK (length(nickname) BETWEEN 2 AND 24),
            at bigint NOT NULL,
            CHECK ((style = 'nickname') = (nickname IS NOT NULL))
        );
        CREATE INDEX ON {s}.certificate_names (cif, id);
        CREATE TRIGGER certificate_names_append_only BEFORE UPDATE OR DELETE
            ON {s}.certificate_names FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        """
        + GUARD_DELETES,
    ),
    (
        58,
        """
        -- D-15.89: when a trader last opened the notification bell; the
        -- latest row stands
        CREATE TABLE {s}.notice_reads (
            id bigserial PRIMARY KEY,
            cif text NOT NULL REFERENCES {s}.cif (cif),
            at bigint NOT NULL
        );
        CREATE INDEX ON {s}.notice_reads (cif, id);
        CREATE TRIGGER notice_reads_append_only BEFORE UPDATE OR DELETE
            ON {s}.notice_reads FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        CREATE INDEX IF NOT EXISTS notifications_cif_created ON {s}.notifications (cif, created_at);
        """
        + GUARD_DELETES,
    ),
    (
        59,
        """
        -- D-15.102 (outline M30): incident records; what was known when it
        -- was opened, then every fact as an event, folded in order
        CREATE TABLE {s}.incidents (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            class_ text NOT NULL CHECK (class_ IN ('outage', 'price', 'rules', 'market',
                'payments', 'data_breach', 'ddos', 'vendor', 'regulatory', 'key_person',
                'other')),
            severity text NOT NULL CHECK (severity IN ('sev1', 'sev2', 'sev3')),
            title text NOT NULL CHECK (length(title) BETWEEN 3 AND 200),
            opened_by text NOT NULL,
            opened_at bigint NOT NULL,
            started_at bigint NOT NULL CHECK (started_at <= opened_at)
        );
        CREATE TABLE {s}.incident_events (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            incident bigint NOT NULL REFERENCES {s}.incidents (id),
            kind text NOT NULL CHECK (kind IN ('note', 'status', 'severity', 'commander',
                'account', 'action', 'action_done', 'review')),
            value jsonb NOT NULL,
            author text NOT NULL,
            at bigint NOT NULL
        );
        CREATE INDEX ON {s}.incident_events (incident, id);
        CREATE TRIGGER incidents_append_only BEFORE UPDATE OR DELETE
            ON {s}.incidents FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        CREATE TRIGGER incident_events_append_only BEFORE UPDATE OR DELETE
            ON {s}.incident_events FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        """
        + GUARD_DELETES,
    ),
    (
        60,
        """
        -- D-15.114: two customers on one portal device are linked
        ALTER TABLE {s}.cluster_links DROP CONSTRAINT cluster_links_reason_check;
        ALTER TABLE {s}.cluster_links ADD CONSTRAINT cluster_links_reason_check
            CHECK (reason IN ('identity', 'wallet', 'trades', 'device'));
        """,
    ),
    (
        61,
        """
        -- audit M2, D-15.124: a refund's or chargeback's effects (accounts
        -- ended, commission, alert, email) are recorded as pending with it,
        -- in the same transaction, and finished, idempotently, after it
        ALTER TABLE {s}.refunds ADD COLUMN effects_pending boolean NOT NULL DEFAULT false;
        ALTER TABLE {s}.chargebacks ADD COLUMN effects_pending boolean NOT NULL DEFAULT false;
        CREATE INDEX refunds_effects_pending ON {s}.refunds (rfd) WHERE effects_pending;
        CREATE INDEX chargebacks_effects_pending ON {s}.chargebacks (cbk) WHERE effects_pending;
        """,
    ),
    (
        62,
        """
        -- D-15.145: an identity check a partner opens for commission cash
        -- out, with no funded onboarding; one row per KYC case it opened
        CREATE TABLE {s}.partner_kyc (
            kyc text PRIMARY KEY REFERENCES {s}.kyc_cases (kyc),
            cif text NOT NULL REFERENCES {s}.cif (cif),
            created_at bigint NOT NULL
        );
        CREATE INDEX ON {s}.partner_kyc (cif);
        CREATE TRIGGER partner_kyc_append_only BEFORE UPDATE OR DELETE ON {s}.partner_kyc
            FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        """
        + GUARD_DELETES,
    ),
)


class CodeTakenError(Exception):
    """A discount code with this name exists already."""


class TrialTakenError(Exception):
    """The customer already has a free trial (D-13.17)."""


class RetakeTakenError(Exception):
    """The breach's one retake is already used by another order."""


class AlreadyRegisteredError(Exception):
    """This login identity already has a CIF."""


@dataclass(frozen=True, slots=True)
class CifRecord:
    cif: str
    subject: str
    email: str
    full_name: str
    date_of_birth: date
    residence_country: str
    status: str
    created_at: int


@dataclass(frozen=True, slots=True)
class OrderRecord:
    ord: str
    cif: str
    product_id: str
    size_cents: int
    list_price_cents: int
    discount_kind: str
    discount: Fraction
    discount_code: str | None
    price_cents: int
    rsv_id: str
    status: str
    provider: str
    provider_ref: str
    acc: str | None
    failure: str | None
    created_at: int
    paid_at: int | None
    provisioned_at: int | None


@dataclass(frozen=True, slots=True)
class AccountRecord:
    acc: str
    cif: str
    ord: str
    product_id: str
    rsv_id: str
    size_cents: int
    created_at: int
    stage: str  # s1, s2 or funded
    progression: str | None = None  # the PRG that opened it; None: bought directly
    onboarding: str | None = None  # the ONB that opened it (funded after a progression)


def _check(name: str) -> str:
    return check_schema(name)


async def migrate(conn: Conn, schema: str) -> list[int]:
    """Apply the customer migrations not yet applied; return their numbers."""
    return await _migrate(conn, schema, _MIGRATIONS, _LOCK_CLASS)


def share_of(text: str) -> Fraction:
    """A stored share (\"1/10\") as a Fraction."""
    return _share(text)


def _share(text: str) -> Fraction:
    return Fraction(text)


def _order(row: asyncpg.Record) -> OrderRecord:
    return OrderRecord(
        ord=row["ord"],
        cif=row["cif"],
        product_id=row["product_id"],
        size_cents=row["size_cents"],
        list_price_cents=row["list_price_cents"],
        discount_kind=row["discount_kind"],
        discount=_share(row["discount"]),
        discount_code=row["discount_code"],
        price_cents=row["price_cents"],
        rsv_id=row["rsv_id"],
        status=row["status"],
        provider=row["provider"],
        provider_ref=row["provider_ref"],
        acc=row["acc"],
        failure=row["failure"],
        created_at=row["created_at"],
        paid_at=row["paid_at"],
        provisioned_at=row["provisioned_at"],
    )


def _cif(row: asyncpg.Record) -> CifRecord:
    return CifRecord(
        cif=row["cif"],
        subject=row["subject"],
        email=row["email"],
        full_name=row["full_name"],
        date_of_birth=row["date_of_birth"],
        residence_country=row["residence_country"],
        status=row["status"],
        created_at=row["created_at"],
    )


class CustomerStore:
    def __init__(self, pool: asyncpg.Pool, schema: str) -> None:
        self._pool = pool
        self._notices: NoticeSource | None = None
        self._s = _check(schema)

    @classmethod
    async def open(cls, pool: asyncpg.Pool, schema: str) -> Self:
        async with pool.acquire() as conn:
            await migrate(conn, schema)
        return cls(pool, schema)

    # --- CIF ------------------------------------------------------------------------

    async def register(
        self,
        subject: str,
        email: str,
        full_name: str,
        date_of_birth: date,
        residence_country: str,
        ts: int,
        detail: dict[str, Any],
    ) -> CifRecord:
        s = self._s
        async with self._pool.acquire() as conn, conn.transaction():
            if await conn.fetchval(f"SELECT 1 FROM {s}.cif WHERE subject = $1", subject):
                raise AlreadyRegisteredError(subject)
            number = await conn.fetchval(f"SELECT nextval('{s}.cif_seq')")
            cif = f"CIF{number:08d}"
            try:
                row = await conn.fetchrow(
                    f"INSERT INTO {s}.cif (cif, subject, email, full_name, date_of_birth, "
                    f"residence_country, status, created_at) "
                    f"VALUES ($1, $2, $3, $4, $5, $6, 'registered', $7) RETURNING *",
                    cif,
                    subject,
                    email,
                    full_name,
                    date_of_birth,
                    residence_country,
                    ts,
                )
            except asyncpg.UniqueViolationError as exc:
                raise AlreadyRegisteredError(subject) from exc
            await self._event(conn, cif, subject, ts, "registered", detail)
            assert row is not None
            return _cif(row)

    async def refused(self, subject: str, ts: int, detail: dict[str, Any]) -> None:
        """Record a refused registration (no CIF is created)."""
        async with self._pool.acquire() as conn:
            await self._event(conn, None, subject, ts, "registration_refused", detail)

    async def cif(self, cif: str) -> CifRecord | None:
        row = await self._pool.fetchrow(f"SELECT * FROM {self._s}.cif WHERE cif = $1", cif)
        return None if row is None else _cif(row)

    async def cif_by_subject(self, subject: str) -> CifRecord | None:
        row = await self._pool.fetchrow(f"SELECT * FROM {self._s}.cif WHERE subject = $1", subject)
        return None if row is None else _cif(row)

    def use_notices(self, source: NoticeSource) -> None:
        """The templates for the emails this store writes (rule AC12); the
        built-in wording until one is given."""
        self._notices = source

    async def block(self, cif: str, subject: str, ts: int, detail: dict[str, Any]) -> None:
        """Block the customer. A block decided on a case is emailed (D-14.1);
        a screening hit is not: compliance writes to the customer by hand,
        so nothing is disclosed that a sanctions review must keep back."""
        async with self._pool.acquire() as conn, conn.transaction():
            await conn.execute(f"SELECT 1 FROM {self._s}.cif WHERE cif = $1 FOR UPDATE", cif)
            await self._event(conn, cif, subject, ts, "blocked", detail)
            changed = await self._cache_cif(conn, cif)
            contact = await customer_contact(conn, self._s, cif)
            if changed and detail.get("reason") == "case" and contact is not None:
                notice = block_notice(*contact, ts, await wording(self._notices))
                await insert_notice(conn, self._s, cif, notice, ts, {"case": detail.get("case")})

    async def _cache_cif(self, conn: Conn, cif: str) -> bool:
        """Write `cif.status` from the customer's events; True if it changed."""
        s = self._s
        kinds = [
            r["kind"]
            for r in await conn.fetch(
                f"SELECT kind FROM {s}.cif_events WHERE cif = $1 ORDER BY id", cif
            )
        ]
        result: str = await conn.execute(
            f"UPDATE {s}.cif SET status = $2 WHERE cif = $1 AND status <> $2",
            cif,
            cif_status(cif, kinds),
        )
        return result.endswith(" 1")

    async def events(self, subject: str) -> list[dict[str, Any]]:
        rows = await self._pool.fetch(
            f"SELECT cif, ts, kind, detail::text AS detail FROM {self._s}.cif_events "
            f"WHERE subject = $1 ORDER BY id",
            subject,
        )
        return [
            {"cif": r["cif"], "ts": r["ts"], "kind": r["kind"], "detail": json.loads(r["detail"])}
            for r in rows
        ]

    async def _event(
        self,
        conn: Conn,
        cif: str | None,
        subject: str,
        ts: int,
        kind: str,
        detail: dict[str, Any],
    ) -> None:
        await conn.execute(
            f"INSERT INTO {self._s}.cif_events (cif, subject, ts, kind, detail) "
            f"VALUES ($1, $2, $3, $4, $5::jsonb)",
            cif,
            subject,
            ts,
            kind,
            json.dumps(detail, sort_keys=True),
        )

    # --- screening ------------------------------------------------------------------

    async def record_screening(
        self, cif: str, provider: str, result: str, ts: int, detail: dict[str, Any]
    ) -> None:
        await self._pool.execute(
            f"INSERT INTO {self._s}.screenings (cif, provider, result, ts, detail) "
            f"VALUES ($1, $2, $3, $4, $5::jsonb)",
            cif,
            provider,
            result,
            ts,
            json.dumps(detail, sort_keys=True),
        )

    async def screened_clear(self, cif: str) -> bool:
        found = await self._pool.fetchval(
            f"SELECT 1 FROM {self._s}.screenings WHERE cif = $1 AND result = 'clear'", cif
        )
        return found is not None

    # --- discount codes -------------------------------------------------------------

    async def add_code(self, code: str, discount: Fraction, ts: int) -> None:
        await self._pool.execute(
            f"INSERT INTO {self._s}.discount_codes (code, discount, active, created_at) "
            f"VALUES ($1, $2, true, $3)",
            code,
            str(discount),
            ts,
        )

    async def code_discount(self, code: str, now: int | None = None) -> Fraction | None:
        """The share `code` takes off, or None: unknown, switched off, past
        its end (at `now`), or used up. A use is an order with the code that
        has not failed."""
        s = self._s
        text = await self._pool.fetchval(
            f"SELECT c.discount FROM {s}.discount_codes c WHERE c.code = $1 AND c.active "
            f"AND ($2::bigint IS NULL OR c.expires_at IS NULL OR c.expires_at > $2) "
            f"AND (c.max_uses IS NULL OR c.max_uses > (SELECT count(*) FROM {s}.orders o "
            f"WHERE o.discount_code = c.code AND o.status <> 'failed'))",
            code,
            now,
        )
        return None if text is None else _share(text)

    async def consent_of(self, ord_id: str) -> OrderConsent | None:
        """What the buyer agreed to with this order (D-15.80); None for an
        order placed before it was kept."""
        row = await self._pool.fetchrow(
            f"SELECT pages, ticked FROM {self._s}.order_consents WHERE ord = $1", ord_id
        )
        if row is None:
            return None
        pages = json.loads(row["pages"])
        return OrderConsent(tuple((str(p[0]), int(p[1])) for p in pages), bool(row["ticked"]))

    async def code_used_by(self, cif: str, code: str) -> bool:
        """Whether the customer already has an order with `code` that has not
        failed (D-15.78: a code once per trader; an unpaid order holds it
        until it fails, as a use of a code's limit does)."""
        found = await self._pool.fetchval(
            f"SELECT 1 FROM {self._s}.orders WHERE cif = $1 AND discount_code = $2 "
            f"AND status <> 'failed' LIMIT 1",
            cif,
            code,
        )
        return found is not None

    async def create_code(
        self,
        code: str,
        discount: Fraction,
        expires_at: int | None,
        max_uses: int | None,
        by: str,
        reason: str,
        ts: int,
    ) -> None:
        """A new code, on; CodeTakenError if the code exists."""
        s = self._s
        async with self._pool.acquire() as conn, conn.transaction():
            try:
                await conn.execute(
                    f"INSERT INTO {s}.discount_codes (code, discount, active, created_at, "
                    f"expires_at, max_uses, created_by) VALUES ($1, $2, true, $3, $4, $5, $6)",
                    code,
                    str(discount),
                    ts,
                    expires_at,
                    max_uses,
                    by,
                )
            except asyncpg.UniqueViolationError:
                raise CodeTakenError(code) from None
            await conn.execute(
                f"INSERT INTO {s}.discount_code_changes (code, change, by_login, reason, ts) "
                f"VALUES ($1, 'created', $2, $3, $4)",
                code,
                by,
                reason,
                ts,
            )

    async def switch_code(self, code: str, on: bool, by: str, reason: str, ts: int) -> bool:
        """Switch `code` on or off; False if there is no such code."""
        s = self._s
        async with self._pool.acquire() as conn, conn.transaction():
            found = await conn.fetchval(
                f"UPDATE {s}.discount_codes SET active = $2 WHERE code = $1 RETURNING code",
                code,
                on,
            )
            if found is None:
                return False
            await conn.execute(
                f"INSERT INTO {s}.discount_code_changes (code, change, by_login, reason, ts) "
                f"VALUES ($1, $2, $3, $4, $5)",
                code,
                "on" if on else "off",
                by,
                reason,
                ts,
            )
            return True

    async def codes(self) -> list[dict[str, Any]]:
        """Every code, newest first, with its uses (orders not failed), paid
        uses, and the discount given on paid orders in cents (each order's
        list price times the share, rounded down, as checkout priced it)."""
        s = self._s
        rows = await self._pool.fetch(
            f"SELECT c.code, c.discount, c.active, c.created_at, c.expires_at, c.max_uses, "
            f"c.created_by, count(o.ord) FILTER (WHERE o.status <> 'failed') AS uses, "
            f"count(o.ord) FILTER (WHERE o.status IN ('paid', 'provisioned')) AS paid "
            f"FROM {s}.discount_codes c LEFT JOIN {s}.orders o ON o.discount_code = c.code "
            f"GROUP BY c.code ORDER BY c.created_at DESC, c.code"
        )
        paid = await self._pool.fetch(
            f"SELECT discount_code, list_price_cents, discount FROM {s}.orders "
            f"WHERE discount_code IS NOT NULL AND status IN ('paid', 'provisioned')"
        )
        given: dict[str, int] = {}
        for r in paid:
            share = _share(r["discount"])
            off = r["list_price_cents"] * share.numerator // share.denominator
            given[r["discount_code"]] = given.get(r["discount_code"], 0) + off
        return [{**dict(r), "given_cents": given.get(r["code"], 0)} for r in rows]

    async def code_changes(self, code: str) -> list[dict[str, object]]:
        rows = await self._pool.fetch(
            f"SELECT change, by_login, reason, ts FROM {self._s}.discount_code_changes "
            f"WHERE code = $1 ORDER BY id",
            code,
        )
        return [dict(r) for r in rows]

    # --- orders and accounts --------------------------------------------------------

    async def prior_accounts(self, cif: str, product_id: str) -> int:
        """Earlier paid accounts of this product; a free trial is not one."""
        count: int = await self._pool.fetchval(
            f"SELECT count(*) FROM {self._s}.orders WHERE cif = $1 AND product_id = $2 "
            f"AND status IN ('paid', 'provisioned') AND rsv_id NOT LIKE '%-trial'",
            cif,
            product_id,
        )
        return count

    async def trials_opened(self, since: int, before: int) -> list[str]:
        """Free trial accounts opened in [since, before) (ACC ids, oldest
        first)."""
        rows = await self._pool.fetch(
            f"SELECT acc FROM {self._s}.accounts WHERE rsv_id LIKE '%-trial' "
            f"AND created_at >= $1 AND created_at < $2 ORDER BY created_at, acc",
            since,
            before,
        )
        return [r["acc"] for r in rows]

    async def retakes(self, cif: str, hold_since: int) -> dict[str, str]:
        """The customer's live retake orders: ord -> the breached ord it uses
        (paid, or pending since `hold_since`)."""
        rows = await self._pool.fetch(
            f"SELECT r.ord, r.of_ord FROM {self._s}.retakes r "
            f"JOIN {self._s}.orders o ON o.ord = r.ord WHERE o.cif = $1 AND "
            f"(o.status IN ('paid', 'provisioned') "
            f"OR (o.status = 'pending' AND o.created_at >= $2))",
            cif,
            hold_since,
        )
        return {r["ord"]: r["of_ord"] for r in rows}

    async def create_order(
        self,
        cif: str,
        product_id: str,
        size_cents: int,
        list_price_cents: int,
        discount_kind: str,
        discount: Fraction,
        discount_code: str | None,
        price_cents: int,
        rsv_id: str,
        provider: str,
        ts: int,
        retake_of: str | None = None,
        hold_since: int = 0,
        addon_cents: int = 0,
        terms: Terms | None = None,
        source: OrderSource | None = None,
        consent: OrderConsent | None = None,
    ) -> OrderRecord:
        """With `retake_of`, the order uses that breached order's retake;
        refused (RetakeTakenError) if another order placed since `hold_since`
        or paid already uses it. The breached order's row is locked, so two
        orders cannot take one retake. With `source`, where the order came
        from is kept with it, in the same transaction (D-15.52); so is
        `consent`, what the buyer agreed to (D-15.80)."""
        s = self._s
        async with self._pool.acquire() as conn, conn.transaction():
            if retake_of is not None:
                await conn.execute(f"SELECT 1 FROM {s}.orders WHERE ord = $1 FOR UPDATE", retake_of)
                taken = await conn.fetchval(
                    f"SELECT r.ord FROM {s}.retakes r JOIN {s}.orders o ON o.ord = r.ord "
                    f"WHERE r.of_ord = $1 AND (o.status IN ('paid', 'provisioned') "
                    f"OR (o.status = 'pending' AND o.created_at >= $2))",
                    retake_of,
                    hold_since,
                )
                if taken is not None:
                    raise RetakeTakenError(retake_of)
            number = await conn.fetchval(f"SELECT nextval('{s}.ord_seq')")
            ord_id = f"ORD{number:08d}"
            insert = conn.execute(
                f"INSERT INTO {s}.orders (ord, cif, product_id, size_cents, list_price_cents, "
                f"discount_kind, discount, discount_code, price_cents, rsv_id, status, provider, "
                f"provider_ref, created_at) "
                f"VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, 'pending', $11, $12, $13)",
                ord_id,
                cif,
                product_id,
                size_cents,
                list_price_cents,
                discount_kind,
                str(discount),
                discount_code,
                price_cents,
                rsv_id,
                provider,
                placeholder_ref(ord_id),
                ts,
            )
            try:
                await insert
            except asyncpg.UniqueViolationError as exc:
                if exc.constraint_name == "orders_one_trial":
                    raise TrialTakenError(cif) from None
                raise
            if terms is not None:
                await self._keep_terms(conn, ord_id, terms, ts)
            if consent is not None:
                await conn.execute(
                    f"INSERT INTO {s}.order_consents (ord, pages, ticked, at) "
                    f"VALUES ($1, $2::jsonb, $3, $4)",
                    ord_id,
                    json.dumps([[slug, version] for slug, version in consent.pages]),
                    consent.ticked,
                    ts,
                )
            if source is not None:
                await conn.execute(
                    f"INSERT INTO {s}.order_sources (ord, channel, partner, source, medium, "
                    f"campaign, referrer_host, recorded_at) "
                    f"VALUES ($1, $2, $3, $4, $5, $6, $7, $8)",
                    ord_id,
                    source.channel,
                    source.partner,
                    source.source,
                    source.medium,
                    source.campaign,
                    source.referrer_host,
                    ts,
                )
            facts = {
                "product_id": product_id,
                "size_cents": size_cents,
                "list_price_cents": list_price_cents,
                "discount_kind": discount_kind,
                "discount": str(discount),
                "discount_code": discount_code,
                "price_cents": price_cents,
                "rsv_id": rsv_id,
                "provider": provider,
            }
            if addon_cents:
                facts["addon_cents"] = addon_cents  # the add-ons are in rsv_id
            if retake_of is not None:
                facts["retake_of"] = retake_of
                await conn.execute(
                    f"INSERT INTO {s}.retakes (ord, of_ord, created_at) VALUES ($1, $2, $3)",
                    ord_id,
                    retake_of,
                    ts,
                )
            return await self._append(conn, ord_id, "created", ts, facts)

    async def _keep_terms(self, conn: Conn, ord_id: str, terms: Terms, ts: int) -> None:
        await conn.execute(
            f"INSERT INTO {self._s}.order_terms (ord, terms, recorded_at) "
            f"VALUES ($1, $2::jsonb, $3) ON CONFLICT (ord) DO NOTHING",
            ord_id,
            json.dumps(terms_json(terms)),
            ts,
        )

    async def terms(self, ord_id: str) -> Terms | None:
        """The money terms the order was bought on (rule AC03)."""
        found = await self._pool.fetchval(
            f"SELECT terms FROM {self._s}.order_terms WHERE ord = $1", ord_id
        )
        return None if found is None else terms_from_json(json.loads(found))

    async def backfill_terms(self, policy: Policy, ts: int) -> int:
        """Orders from before the copies were kept take the terms in force
        once, at the first start with them, and keep those."""
        rows = await self._pool.fetch(
            f"SELECT o.ord, o.product_id FROM {self._s}.orders o "
            f"LEFT JOIN {self._s}.order_terms t ON t.ord = o.ord WHERE t.ord IS NULL"
        )
        known = {p.id: p for p in policy.products}
        done = 0
        async with self._pool.acquire() as conn, conn.transaction():
            for row in rows:
                product = known.get(row["product_id"])
                if product is not None:
                    await self._keep_terms(conn, row["ord"], terms_of(policy, product), ts)
                    done += 1
        return done

    async def set_provider_ref(
        self, ord_id: str, provider_ref: str, ts: int, pay_url: str | None = None
    ) -> OrderRecord:
        """The invoice exists: record the provider's reference, and the
        page the buyer pays on when given ("" for a method with no page, a
        bank transfer), so an unpaid order can be paid later (D-15.61)."""
        detail = {"provider_ref": provider_ref}
        if pay_url is not None:
            detail["pay_url"] = pay_url
        async with self._pool.acquire() as conn, conn.transaction():
            await self._locked(conn, ord_id)
            return await self._append(conn, ord_id, "invoiced", ts, detail)

    async def pay_link(self, ord_id: str) -> str | None:
        """Where the order is paid, from its latest invoice: the provider's
        page, "" for a method with no page (a bank transfer), or None when
        no page was kept (orders invoiced before D-15.61)."""
        detail = await self._pool.fetchval(
            f"SELECT detail::text FROM {self._s}.order_events "
            f"WHERE ord = $1 AND kind = 'invoiced' ORDER BY id DESC LIMIT 1",
            ord_id,
        )
        if detail is None:
            return None
        url = json.loads(detail).get("pay_url")
        return url if isinstance(url, str) else None

    async def referred_with(self, cif: str) -> str | None:
        """The referral code the customer registered with (D-14.15), if any."""
        code = await self._pool.fetchval(
            f"SELECT code FROM {self._s}.referrals WHERE cif = $1", cif
        )
        return None if code is None else str(code)

    async def order_source(self, ord_id: str) -> OrderSource | None:
        """Where the order came from; None for orders placed before it was kept."""
        row = await self._pool.fetchrow(
            f"SELECT channel, partner, source, medium, campaign, referrer_host "
            f"FROM {self._s}.order_sources WHERE ord = $1",
            ord_id,
        )
        if row is None:
            return None
        return OrderSource(
            channel=str(row["channel"]),
            partner=row["partner"],
            source=row["source"],
            medium=row["medium"],
            campaign=row["campaign"],
            referrer_host=row["referrer_host"],
        )

    async def sales_by_source(self, start: int, end: int) -> list[SourceLine]:
        """Orders placed from `start` (inclusive) to `end` (exclusive), ms UTC,
        by channel, partner, source and campaign (D-15.52). Free trials are
        left out; orders from before sources were kept count as
        `unrecorded`. Paid: the order was paid, whatever came after."""
        s = self._s
        rows = await self._pool.fetch(
            f"SELECT coalesce(x.channel, 'unrecorded') AS channel, x.partner, x.source, "
            f"x.campaign, count(*) AS placed, "
            f"count(*) FILTER (WHERE o.paid_at IS NOT NULL) AS paid, "
            f"coalesce(sum(o.price_cents) FILTER (WHERE o.paid_at IS NOT NULL), 0) "
            f"  AS paid_cents "
            f"FROM {s}.orders o LEFT JOIN {s}.order_sources x ON x.ord = o.ord "
            f"WHERE o.created_at >= $1 AND o.created_at < $2 "
            f"AND o.rsv_id NOT LIKE '%-trial' "
            f"GROUP BY 1, 2, 3, 4",
            start,
            end,
        )
        return sorted_lines(
            [
                SourceLine(
                    channel=str(r["channel"]),
                    partner=r["partner"],
                    source=r["source"],
                    campaign=r["campaign"],
                    placed=int(r["placed"]),
                    paid=int(r["paid"]),
                    paid_cents=int(r["paid_cents"]),
                )
                for r in rows
            ]
        )

    async def order(self, ord_id: str) -> OrderRecord | None:
        row = await self._pool.fetchrow(f"SELECT * FROM {self._s}.orders WHERE ord = $1", ord_id)
        return None if row is None else _order(row)

    async def order_by_ref(self, provider: str, provider_ref: str) -> OrderRecord | None:
        row = await self._pool.fetchrow(
            f"SELECT * FROM {self._s}.orders WHERE provider = $1 AND provider_ref = $2",
            provider,
            provider_ref,
        )
        return None if row is None else _order(row)

    async def orders_for(self, cif: str) -> list[OrderRecord]:
        rows = await self._pool.fetch(
            f"SELECT * FROM {self._s}.orders WHERE cif = $1 ORDER BY ord", cif
        )
        return [_order(r) for r in rows]

    async def order_history(self, ord_id: str) -> list[OrderEvent]:
        """The order's events, oldest first: the record its status comes from."""
        async with self._pool.acquire() as conn:
            return await self._events(conn, ord_id)

    async def mark_paid(self, ord_id: str, ts: int) -> bool:
        """pending -> paid; False when it was not pending (a repeated notice,
        recorded as payment_repeated)."""
        async with self._pool.acquire() as conn, conn.transaction():
            order = await self._locked(conn, ord_id)
            first = order.status == "pending"
            kind = "paid" if first else "payment_repeated"
            await self._append(conn, ord_id, kind, ts, {"provider_ref": order.provider_ref})
            # D-14.1: a purchase paid is emailed once; a free trial is no purchase
            contact = await customer_contact(conn, self._s, order.cif)
            if first and order.price_cents > 0 and contact is not None:
                notice = purchase_notice(
                    *contact,
                    order.ord,
                    order.product_id,
                    order.size_cents,
                    order.price_cents,
                    ts,
                    await wording(self._notices),
                )
                await insert_notice(conn, self._s, order.cif, notice, ts, {"ord": order.ord})
            return first

    async def assign_account(self, ord_id: str, ts: int) -> str:
        """The order's ACC id, allocated once and kept, so a retried
        provisioning opens the same account."""
        s = self._s
        async with self._pool.acquire() as conn, conn.transaction():
            order = await self._locked(conn, ord_id)
            if order.acc is not None:
                return order.acc
            number = await conn.fetchval(f"SELECT nextval('{s}.acc_seq')")
            acc = f"ACC{number:08d}"
            await self._append(conn, ord_id, "account_assigned", ts, {"acc": acc})
            return acc

    async def provision_attempted(self, ord_id: str, acc: str, entry_id: str, ts: int) -> None:
        """OpenAccount was sent to the engine as stream entry `entry_id`."""
        async with self._pool.acquire() as conn, conn.transaction():
            await self._locked(conn, ord_id)
            await self._append(
                conn, ord_id, "provision_attempted", ts, {"acc": acc, "entry_id": entry_id}
            )

    async def mark_provisioned(
        self, order: OrderRecord, acc: str, ts: int, journal_seq: int | None
    ) -> None:
        """paid -> provisioned, with the account's owner record; nothing
        when the order is no longer paid."""
        s = self._s
        async with self._pool.acquire() as conn, conn.transaction():
            current = await self._locked(conn, order.ord)
            if current.status != "paid":
                return
            await conn.execute(
                f"INSERT INTO {s}.accounts (acc, cif, ord, product_id, rsv_id, size_cents, "
                f"created_at, stage) VALUES ($1, $2, $3, $4, $5, $6, $7, $8)",
                acc,
                current.cif,
                current.ord,
                current.product_id,
                current.rsv_id,
                current.size_cents,
                ts,
                stage_of(current.rsv_id).value,
            )
            await self._append(
                conn, order.ord, "provisioned", ts, {"acc": acc, "journal_seq": journal_seq}
            )

    async def returned(self, ord_id: str) -> str | None:
        """Whether the order is refunded in full or charged back, so no
        account of it may open (customers.returned, D-15.120)."""
        return await order_returned(self._pool, self._s, ord_id)

    async def mark_failed(
        self, ord_id: str, failure: str, ts: int, journal_seq: int | None
    ) -> None:
        """paid -> failed; nothing when the order is no longer paid."""
        async with self._pool.acquire() as conn, conn.transaction():
            if (await self._locked(conn, ord_id)).status != "paid":
                return
            await self._append(
                conn, ord_id, "failed", ts, {"reason": failure, "journal_seq": journal_seq}
            )

    async def rebuild_status(self) -> list[str]:
        """Rewrite every cached status from the records; return the ORD and
        CIF ids whose cache was wrong (none, unless someone edited it)."""
        s = self._s
        fixed: list[str] = []
        ords = [
            r["ord"] for r in await self._pool.fetch(f"SELECT ord FROM {s}.orders ORDER BY ord")
        ]
        for ord_id in ords:
            async with self._pool.acquire() as conn, conn.transaction():
                before = await self._locked(conn, ord_id)
                if await self._write_cache(conn, ord_id) != before:
                    fixed.append(ord_id)
        cifs = [r["cif"] for r in await self._pool.fetch(f"SELECT cif FROM {s}.cif ORDER BY cif")]
        for cif in cifs:
            async with self._pool.acquire() as conn, conn.transaction():
                await conn.execute(f"SELECT 1 FROM {s}.cif WHERE cif = $1 FOR UPDATE", cif)
                if await self._cache_cif(conn, cif):
                    fixed.append(cif)
        return fixed

    async def _locked(self, conn: Conn, ord_id: str) -> OrderRecord:
        row = await conn.fetchrow(
            f"SELECT * FROM {self._s}.orders WHERE ord = $1 FOR UPDATE", ord_id
        )
        if row is None:
            raise KeyError(f"unknown order {ord_id!r}")
        return _order(row)

    async def _events(self, conn: Conn, ord_id: str) -> list[OrderEvent]:
        rows = await conn.fetch(
            f"SELECT kind, ts, detail::text AS detail FROM {self._s}.order_events "
            f"WHERE ord = $1 ORDER BY id",
            ord_id,
        )
        return [OrderEvent(ord_id, r["kind"], r["ts"], json.loads(r["detail"])) for r in rows]

    async def _append(
        self, conn: Conn, ord_id: str, kind: str, ts: int, detail: dict[str, Any]
    ) -> OrderRecord:
        """Record an event, then write the cache from the whole history (one
        transaction): the cache can only ever be what the record says."""
        assert kind in ORDER_KINDS
        await conn.execute(
            f"INSERT INTO {self._s}.order_events (ord, kind, ts, detail) "
            f"VALUES ($1, $2, $3, $4::jsonb)",
            ord_id,
            kind,
            ts,
            json.dumps(detail, sort_keys=True),
        )
        return await self._write_cache(conn, ord_id)

    async def _write_cache(self, conn: Conn, ord_id: str) -> OrderRecord:
        state = order_state(ord_id, await self._events(conn, ord_id))
        row = await conn.fetchrow(
            f"UPDATE {self._s}.orders SET status = $2, provider_ref = $3, acc = $4, "
            f"failure = $5, paid_at = $6, provisioned_at = $7 WHERE ord = $1 RETURNING *",
            ord_id,
            state.status,
            state.provider_ref,
            state.acc,
            state.failure,
            state.paid_at,
            state.provisioned_at,
        )
        assert row is not None
        return _order(row)

    async def spent_unpaid(self) -> list[str]:
        """Orders whose price was spent from commission (D-15.59) and that are
        still pending: a crash came between the spend and the payment."""
        rows = await self._pool.fetch(
            f"SELECT o.ord FROM {self._s}.orders o JOIN {self._s}.commission_spends p "
            f"ON p.ord = o.ord WHERE o.status = 'pending' ORDER BY o.ord"
        )
        return [str(r["ord"]) for r in rows]

    async def unprovisioned(self) -> list[OrderRecord]:
        rows = await self._pool.fetch(
            f"SELECT * FROM {self._s}.orders WHERE status = 'paid' ORDER BY ord"
        )
        return [_order(r) for r in rows]

    async def ended_orders(self, cif: str) -> set[str]:
        """The trader's orders whose passed account will not go on: its
        progression was denied or blocked (the account holds no
        capital any more)."""
        rows = await self._pool.fetch(
            f"SELECT DISTINCT ord FROM {self._s}.progressions "
            "WHERE cif = $1 AND status IN ('denied', 'blocked')",
            cif,
        )
        return {r["ord"] for r in rows}

    async def account_class(self, acc: str) -> tuple[str, str, int] | None:
        """The account's class now (class, reason, since), or None: unclassed."""
        row = await self._pool.fetchrow(
            f"SELECT class, reason, at FROM {self._s}.account_class_changes WHERE acc = $1 "
            f"ORDER BY at DESC LIMIT 1",
            acc,
        )
        return None if row is None else (row["class"], row["reason"], row["at"])

    async def set_account_class(self, acc: str, cls: str, reason: str, by: str, ts: int) -> None:
        """Record a class change (kept: the latest is in force)."""
        if cls not in ("A", "B", "C", "D"):
            raise ValueError(f"no class {cls!r}")
        await self._pool.execute(
            f"INSERT INTO {self._s}.account_class_changes (acc, at, class, reason, set_by) "
            f"VALUES ($1, $2, $3, $4, $5) ON CONFLICT (acc, at) DO NOTHING",
            acc,
            ts,
            cls,
            reason,
            by,
        )

    async def leaderboard_entrants(self) -> list[tuple[AccountRecord, str, str]]:
        """Funded accounts of customers who have not opted out of the
        leaderboard, each with the owner's full name and country."""
        s = self._s
        rows = await self._pool.fetch(
            f"SELECT a.*, c.full_name AS owner_name, c.residence_country AS owner_country "
            f"FROM {s}.accounts a JOIN {s}.cif c USING (cif) WHERE a.stage = 'funded' "
            f"AND {s}.leaderboard_shown(a.cif) "
            f"ORDER BY a.acc"
        )
        out = []
        for r in rows:
            fields = dict(r)
            name, country = fields.pop("owner_name"), fields.pop("owner_country")
            out.append((AccountRecord(**fields), name, country))
        return out

    async def leaderboard_visible(self, cif: str) -> bool:
        shown: bool = await self._pool.fetchval(f"SELECT {self._s}.leaderboard_shown($1)", cif)
        return shown

    async def set_leaderboard_visible(self, cif: str, visible: bool, ts: int) -> None:
        """Record the trader's choice (rule AC27: a record, not a deletion);
        a choice equal to the current one adds nothing."""
        await self._pool.execute(
            f"INSERT INTO {self._s}.leaderboard_choices (cif, visible, ts) "
            f"SELECT $1, $2, $3 WHERE {self._s}.leaderboard_shown($1) <> $2",
            cif,
            visible,
            ts,
        )

    async def accounts_for(self, cif: str) -> list[AccountRecord]:
        rows = await self._pool.fetch(
            f"SELECT * FROM {self._s}.accounts WHERE cif = $1 ORDER BY acc", cif
        )
        return [AccountRecord(**dict(r)) for r in rows]

    async def all_accounts(
        self, stage: str | None = None, ref: str | None = None, limit: int = 2_000
    ) -> list[AccountRecord]:
        """Every account, newest first: of one stage (s1, s2, funded) or all;
        `ref` an ACC, CIF or ORD reference, or the start of one."""
        prefix = None if not ref else ref.upper() + "%"
        rows = await self._pool.fetch(
            f"SELECT * FROM {self._s}.accounts WHERE ($1::text IS NULL OR stage = $1) "
            f"AND ($2::text IS NULL OR acc LIKE $2 OR cif LIKE $2 OR ord LIKE $2) "
            f"ORDER BY created_at DESC, acc DESC LIMIT $3",
            stage,
            prefix,
            limit,
        )
        return [AccountRecord(**dict(r)) for r in rows]

    async def account(self, acc: str) -> AccountRecord | None:
        row = await self._pool.fetchrow(f"SELECT * FROM {self._s}.accounts WHERE acc = $1", acc)
        return None if row is None else AccountRecord(**dict(row))

    async def account_owner(self, acc: str) -> str | None:
        owner: str | None = await self._pool.fetchval(
            f"SELECT cif FROM {self._s}.accounts WHERE acc = $1", acc
        )
        return owner
