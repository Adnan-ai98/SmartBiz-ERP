"""
Database-level ledger guarantees (DATABASE_SCHEMA §8.2):

1. Posted entries and their lines cannot be updated or deleted. The only
   change allowed on a posted entry is setting reversed_by_entry_id once.
2. Lines cannot be added to a posted entry.
3. A posted entry must have >= 2 lines and balance. Checked by a DEFERRED
   constraint trigger, i.e. at COMMIT, after all lines are in.
4. Journal lines reference accounts of the same organization (composite FK).
"""

from django.db import migrations, models

FORWARD = r"""
CREATE OR REPLACE FUNCTION finance_entry_immutable() RETURNS trigger AS $$
DECLARE
    probe finance_journalentry%ROWTYPE;
BEGIN
    IF OLD.status = 'posted' THEN
        IF TG_OP = 'DELETE' THEN
            RAISE EXCEPTION 'entry_immutable: posted journal entry % cannot be deleted', OLD.number
                USING ERRCODE = 'restrict_violation';
        END IF;
        probe := NEW;
        IF OLD.reversed_by_entry_id IS NULL THEN
            probe.reversed_by_entry_id := NULL;  -- allowed: link the reversal once
        END IF;
        probe.updated_at := OLD.updated_at;
        probe.updated_by_id := OLD.updated_by_id;
        IF probe IS DISTINCT FROM OLD THEN
            RAISE EXCEPTION 'entry_immutable: posted journal entry % cannot be changed', OLD.number
                USING ERRCODE = 'restrict_violation';
        END IF;
    END IF;
    IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER finance_journalentry_immutable
    BEFORE UPDATE OR DELETE ON finance_journalentry
    FOR EACH ROW EXECUTE FUNCTION finance_entry_immutable();

CREATE OR REPLACE FUNCTION finance_line_immutable() RETURNS trigger AS $$
DECLARE
    parent_status varchar;
BEGIN
    SELECT status INTO parent_status FROM finance_journalentry
        WHERE id = COALESCE(NEW.entry_id, OLD.entry_id);
    IF parent_status = 'posted' THEN
        RAISE EXCEPTION 'entry_immutable: lines of a posted journal entry cannot be %', lower(TG_OP)
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER finance_journalline_immutable
    BEFORE INSERT OR UPDATE OR DELETE ON finance_journalline
    FOR EACH ROW EXECUTE FUNCTION finance_line_immutable();

CREATE OR REPLACE FUNCTION finance_entry_balanced() RETURNS trigger AS $$
DECLARE
    d numeric; c numeric; n integer;
BEGIN
    IF NEW.status <> 'posted' THEN RETURN NULL; END IF;
    SELECT COALESCE(SUM(debit), 0), COALESCE(SUM(credit), 0), COUNT(*)
        INTO d, c, n FROM finance_journalline WHERE entry_id = NEW.id;
    IF n < 2 OR d <> c OR d = 0 THEN
        RAISE EXCEPTION 'unbalanced_entry: journal entry % has % lines, debit %, credit %', NEW.number, n, d, c
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

CREATE CONSTRAINT TRIGGER finance_journalentry_balanced
    AFTER INSERT OR UPDATE ON finance_journalentry
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION finance_entry_balanced();

ALTER TABLE finance_journalline
    ADD CONSTRAINT finance_journalline_account_same_org
    FOREIGN KEY (organization_id, account_id)
    REFERENCES finance_account (organization_id, id) DEFERRABLE INITIALLY DEFERRED;
ALTER TABLE finance_journalline
    ADD CONSTRAINT finance_journalline_entry_same_org
    FOREIGN KEY (organization_id, entry_id)
    REFERENCES finance_journalentry (organization_id, id) DEFERRABLE INITIALLY DEFERRED;
"""

BACKWARD = r"""
ALTER TABLE finance_journalline DROP CONSTRAINT IF EXISTS finance_journalline_entry_same_org;
ALTER TABLE finance_journalline DROP CONSTRAINT IF EXISTS finance_journalline_account_same_org;
DROP TRIGGER IF EXISTS finance_journalentry_balanced ON finance_journalentry;
DROP FUNCTION IF EXISTS finance_entry_balanced();
DROP TRIGGER IF EXISTS finance_journalline_immutable ON finance_journalline;
DROP FUNCTION IF EXISTS finance_line_immutable();
DROP TRIGGER IF EXISTS finance_journalentry_immutable ON finance_journalentry;
DROP FUNCTION IF EXISTS finance_entry_immutable();
"""


class Migration(migrations.Migration):
    dependencies = [("finance", "0001_initial")]
    operations = [
        migrations.AddConstraint(
            model_name="journalentry",
            constraint=models.UniqueConstraint(fields=["organization", "id"], name="je_org_id_uniq"),
        ),
        migrations.RunSQL(FORWARD, BACKWARD),
    ]
