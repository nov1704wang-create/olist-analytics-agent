\set ON_ERROR_STOP on
BEGIN;
SELECT pg_advisory_xact_lock(hashtext('olist-ops-lab.experiment-reader'));
DO $setup$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'olist_eval_reader') THEN
        CREATE ROLE olist_eval_reader LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE
            NOINHERIT NOREPLICATION NOBYPASSRLS PASSWORD NULL;
        COMMENT ON ROLE olist_eval_reader IS 'Olist local NL2SQL experiment';
    ELSIF NOT EXISTS (
        SELECT 1 FROM pg_roles
        WHERE rolname = 'olist_eval_reader'
          AND shobj_description(oid, 'pg_authid') = 'Olist local NL2SQL experiment'
          AND NOT (rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls)
          AND NOT EXISTS (SELECT 1 FROM pg_auth_members WHERE member = pg_roles.oid)
    ) THEN
        RAISE EXCEPTION 'Role name already used outside this experiment';
    END IF;
END
$setup$;
GRANT USAGE ON SCHEMA olist TO olist_eval_reader;
GRANT SELECT (order_id, customer_id, order_status, order_purchase_timestamp)
    ON olist.orders TO olist_eval_reader;
GRANT SELECT (customer_id, customer_unique_id, customer_state)
    ON olist.customers TO olist_eval_reader;
GRANT SELECT (order_id, payment_sequential, payment_type, payment_value)
    ON olist.order_payments TO olist_eval_reader;
GRANT SELECT (order_id, order_item_id, product_id, price, freight_value)
    ON olist.order_items TO olist_eval_reader;
ALTER ROLE olist_eval_reader IN DATABASE olist SET default_transaction_read_only = on;
ALTER ROLE olist_eval_reader IN DATABASE olist SET statement_timeout = '8s';
ALTER ROLE olist_eval_reader IN DATABASE olist SET search_path = pg_catalog, olist;
COMMIT;
