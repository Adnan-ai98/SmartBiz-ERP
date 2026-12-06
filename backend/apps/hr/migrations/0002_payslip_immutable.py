"""Payslips of a posted payroll run can't be updated or deleted (database level),
and a posted run's totals and ledger link can't change."""

from django.db import migrations

FORWARD = """
CREATE OR REPLACE FUNCTION hr_payslip_immutable() RETURNS trigger AS $$
DECLARE run_status varchar;
BEGIN
    SELECT status INTO run_status FROM hr_payrollrun WHERE id = OLD.payroll_run_id;
    IF run_status = 'posted' THEN
        RAISE EXCEPTION 'payslips of a posted payroll run are immutable (% blocked)', TG_OP
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER hr_payslip_no_change_when_posted
    BEFORE UPDATE OR DELETE ON hr_payslip
    FOR EACH ROW EXECUTE FUNCTION hr_payslip_immutable();

CREATE OR REPLACE FUNCTION hr_payrollrun_posted_guard() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'DELETE' AND OLD.status = 'posted' THEN
        RAISE EXCEPTION 'a posted payroll run cannot be deleted'
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF TG_OP = 'UPDATE' AND OLD.status = 'posted' AND (
        NEW.status <> OLD.status
        OR NEW.total_gross <> OLD.total_gross
        OR NEW.total_deductions <> OLD.total_deductions
        OR NEW.total_net <> OLD.total_net
        OR NEW.journal_entry_id IS DISTINCT FROM OLD.journal_entry_id
        OR NEW.period_start <> OLD.period_start
        OR NEW.period_end <> OLD.period_end
    ) THEN
        RAISE EXCEPTION 'a posted payroll run cannot be changed'
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER hr_payrollrun_posted_guard
    BEFORE UPDATE OR DELETE ON hr_payrollrun
    FOR EACH ROW EXECUTE FUNCTION hr_payrollrun_posted_guard();
"""

BACKWARD = """
DROP TRIGGER IF EXISTS hr_payslip_no_change_when_posted ON hr_payslip;
DROP FUNCTION IF EXISTS hr_payslip_immutable();
DROP TRIGGER IF EXISTS hr_payrollrun_posted_guard ON hr_payrollrun;
DROP FUNCTION IF EXISTS hr_payrollrun_posted_guard();
"""


class Migration(migrations.Migration):
    dependencies = [("hr", "0001_initial")]
    operations = [migrations.RunSQL(FORWARD, BACKWARD)]
