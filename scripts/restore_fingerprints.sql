SET TIME ZONE 'UTC';
CREATE TEMP TABLE restore_fingerprints (table_name text PRIMARY KEY, content jsonb NOT NULL);
DO $$
DECLARE item record;
BEGIN
  FOR item IN SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename LOOP
    EXECUTE format(
      'INSERT INTO pg_temp.restore_fingerprints SELECT %L, COALESCE(jsonb_agg(to_jsonb(t) ORDER BY to_jsonb(t)::text), ''[]''::jsonb) FROM public.%I t',
      item.tablename, item.tablename);
  END LOOP;
END $$;
-- Full canonical rows, not merely counts/checksums. The shell compares but never prints them.
SELECT table_name,content FROM restore_fingerprints ORDER BY table_name;
