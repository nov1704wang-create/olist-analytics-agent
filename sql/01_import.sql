\set ON_ERROR_STOP on
BEGIN;
SELECT pg_advisory_xact_lock(hashtext('olist-ops-lab.import'), 2);
SELECT COALESCE(obj_description(to_regnamespace('olist'), 'pg_namespace') = 'Olist Kaggle dataset v2', false) AS already_loaded \gset
\if :already_loaded
  \echo Olist v2 is already loaded.
\else
  -- A pre-existing unrelated schema with this name causes a clean rollback.
  CREATE SCHEMA olist;
  SET LOCAL search_path = olist, pg_catalog;

  CREATE TABLE customers (
      customer_id text PRIMARY KEY,
      customer_unique_id text NOT NULL,
      customer_zip_code_prefix text,
      customer_city text,
      customer_state text
  );
  CREATE TABLE orders (
      order_id text PRIMARY KEY,
      customer_id text NOT NULL REFERENCES customers,
      order_status text NOT NULL,
      order_purchase_timestamp timestamp NOT NULL,
      order_approved_at timestamp,
      order_delivered_carrier_date timestamp,
      order_delivered_customer_date timestamp,
      order_estimated_delivery_date timestamp
  );
  CREATE TABLE sellers (
      seller_id text PRIMARY KEY,
      seller_zip_code_prefix text,
      seller_city text,
      seller_state text
  );
  CREATE TABLE products (
      product_id text PRIMARY KEY,
      product_category_name text,
      product_name_lenght integer,
      product_description_lenght integer,
      product_photos_qty integer,
      product_weight_g integer,
      product_length_cm integer,
      product_height_cm integer,
      product_width_cm integer
  );
  CREATE TABLE order_items (
      order_id text REFERENCES orders,
      order_item_id integer,
      product_id text NOT NULL REFERENCES products,
      seller_id text NOT NULL REFERENCES sellers,
      shipping_limit_date timestamp,
      price numeric(12,2),
      freight_value numeric(12,2),
      PRIMARY KEY (order_id, order_item_id)
  );
  CREATE TABLE order_payments (
      order_id text REFERENCES orders,
      payment_sequential integer,
      payment_type text,
      payment_installments integer,
      payment_value numeric(12,2),
      PRIMARY KEY (order_id, payment_sequential)
  );
  CREATE TABLE order_reviews (
      review_id text,
      order_id text NOT NULL REFERENCES orders,
      review_score smallint,
      review_comment_title text,
      review_comment_message text,
      review_creation_date timestamp,
      review_answer_timestamp timestamp
  );
  CREATE TABLE geolocation (
      geolocation_zip_code_prefix text,
      geolocation_lat double precision,
      geolocation_lng double precision,
      geolocation_city text,
      geolocation_state text
  );
  CREATE TABLE category_translation (
      product_category_name text PRIMARY KEY,
      product_category_name_english text
  );

  \copy customers FROM '/datasets/olist/olist_customers_dataset.csv' WITH (FORMAT csv, HEADER MATCH, ENCODING 'UTF8')
  \copy orders FROM '/datasets/olist/olist_orders_dataset.csv' WITH (FORMAT csv, HEADER MATCH, ENCODING 'UTF8')
  \copy sellers FROM '/datasets/olist/olist_sellers_dataset.csv' WITH (FORMAT csv, HEADER MATCH, ENCODING 'UTF8')
  \copy products FROM '/datasets/olist/olist_products_dataset.csv' WITH (FORMAT csv, HEADER MATCH, ENCODING 'UTF8')
  \copy order_items FROM '/datasets/olist/olist_order_items_dataset.csv' WITH (FORMAT csv, HEADER MATCH, ENCODING 'UTF8')
  \copy order_payments FROM '/datasets/olist/olist_order_payments_dataset.csv' WITH (FORMAT csv, HEADER MATCH, ENCODING 'UTF8')
  \copy order_reviews FROM '/datasets/olist/olist_order_reviews_dataset.csv' WITH (FORMAT csv, HEADER MATCH, ENCODING 'UTF8')
  \copy geolocation FROM '/datasets/olist/olist_geolocation_dataset.csv' WITH (FORMAT csv, HEADER MATCH, ENCODING 'UTF8')
  \copy category_translation FROM '/datasets/olist/product_category_name_translation.csv' WITH (FORMAT csv, HEADER MATCH, ENCODING 'UTF8')

  COMMENT ON SCHEMA olist IS 'Olist Kaggle dataset v2';
\endif
COMMIT;
