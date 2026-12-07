CREATE TEMP TABLE restore_sequences(name text PRIMARY KEY,last_value bigint,is_called boolean);
DO $$
DECLARE col record; seq text; highest bigint; current_value bigint; called boolean;
BEGIN
  FOR col IN SELECT table_name,column_name FROM information_schema.columns
    WHERE table_schema='public' LOOP
    seq := pg_get_serial_sequence(format('public.%I',col.table_name),col.column_name);
    IF seq IS NOT NULL THEN
      EXECUTE format('SELECT max(%I) FROM public.%I',col.column_name,col.table_name) INTO highest;
      EXECUTE format('SELECT last_value,is_called FROM %s',seq::regclass) INTO current_value,called;
      IF highest IS NOT NULL AND (current_value < highest OR (current_value=highest AND NOT called)) THEN
        RAISE EXCEPTION 'Seed sequence cannot allocate a fresh ID: %',seq;
      END IF;
      INSERT INTO restore_sequences VALUES(seq,current_value,called);
    END IF;
  END LOOP;
END $$;
SELECT name,last_value,is_called FROM restore_sequences ORDER BY name;
