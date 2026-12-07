-- Deterministic synthetic data, for disposable schema-only drill DBs ONLY.
BEGIN;
INSERT INTO alembic_version VALUES ('20261002_14');
INSERT INTO village_profile_budgets(id,next_allowed) VALUES('player','1970-01-01T00:00:00Z');
INSERT INTO admin_users(id,telegram_user_id,is_active,is_global_operator)
VALUES(1,9001,true,true);
INSERT INTO clans(id,clan_tag,clan_name,settings,owner_admin_user_id)
VALUES(1,'#P0LYQ2','Synthetic restore clan','{"timezone":"Europe/Minsk"}',1);
INSERT INTO clan_admins(id,clan_id,admin_user_id) VALUES(1,1,1);
INSERT INTO wars(id,clan_id,external_war_id,clan_tag,clan_name,opponent_tag,
opponent_name,team_size,expected_attacks,state,data_completeness)
VALUES(1,1,'restore-war','#P0LYQ2','Synthetic restore clan','#Q2L0Y','Opponent',15,2,'warEnded','PARTIAL');
INSERT INTO outbox_messages(id,clan_id,war_id,kind,idempotency_key,payload,status)
VALUES(1,1,1,'TEST_MESSAGE','restore-frozen','{"text":"synthetic preserve"}','SENT');
UPDATE admin_users SET created_at='2026-01-01T00:00:00Z',updated_at='2026-01-02T00:00:00Z';
UPDATE clans SET created_at='2026-01-03T00:00:00Z',updated_at='2026-01-04T00:00:00Z';
UPDATE wars SET created_at='2026-01-05T00:00:00Z',updated_at='2026-01-06T00:00:00Z';
UPDATE outbox_messages SET created_at='2026-01-07T00:00:00Z',updated_at='2026-01-08T00:00:00Z';
INSERT INTO village_users(telegram_user_id,created_at) VALUES
(711,'2026-01-01T00:00:00Z'),(712,'2026-02-01T00:00:00Z'),
(713,'2026-03-01T00:00:00Z'),(714,'2026-04-01T00:00:00Z');
INSERT INTO village_accounts(id,player_tag,created_at) VALUES
(1,'#P0LYQ2','2026-01-01T00:00:00Z'),(2,'#Q2L0Y','2026-02-01T00:00:00Z');
INSERT INTO village_links(id,account_id,telegram_user_id,generation,linked_at,unlinked_at,preferences) VALUES
(1,1,711,'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa','2026-01-01T00:00:00Z','2026-09-01T00:00:00Z',
'{"timezone":"Europe/Minsk","home":{"builders":6,"cost_discount":"17.5"},"builder":{"builders":3},"labels":["архив","😀"]}'),
(2,1,712,'bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb','2026-09-02T00:00:00Z',NULL,
'{"timezone":"Europe/Berlin","home":{"builders":4},"scenario":{"time_discount":"10.25"}}'),
(3,2,711,'cccccccccccccccccccccccccccccccc','2026-09-03T00:00:00Z',NULL,'{"timezone":"Asia/Tokyo"}');
-- Nontrivial scoped settings must survive byte-for-byte alongside archived
-- legacy fields; Builder never inherits the Home hero scenario.
WITH scopes AS (
  SELECT side, jsonb_object_agg(kind, jsonb_build_object(
    'cost', CASE WHEN side='home' AND kind='hero' THEN 20 ELSE 0 END,
    'time', CASE WHEN side='home' AND kind='hero' THEN 10 ELSE 0 END)) AS value
  FROM (VALUES ('home'),('builder')) villages(side)
  CROSS JOIN (VALUES ('construction'),('research'),('hero'),('pet'),('supercharge'),('crafted_module')) kinds(kind)
  GROUP BY side
)
UPDATE village_links SET preferences=preferences || jsonb_build_object(
  'discount_controls', (SELECT jsonb_object_agg(side,value) FROM scopes) ||
    '{"version":1,"provenance":"owner_manual_scenario","validity":"hypothetical_constant_future_not_past_expenses"}'::jsonb
) WHERE id=2;
INSERT INTO village_verification_flows(telegram_user_id,player_tag,nonce,expires_at,status) VALUES
(711,'#Q2L0Y','11111111111111111111111111111111','2026-10-01T12:05:00Z','PENDING'),
(712,'#P0LYQ2','22222222222222222222222222222222','2026-10-01T12:04:00Z','VERIFYING'),
(713,'#Q2L0Y','33333333333333333333333333333333','2026-10-01T11:00:00Z','CANCELLED'),
(714,'#P0LYQ2','44444444444444444444444444444444','2026-10-01T10:00:00Z','DONE');
INSERT INTO village_verification_limits(bucket,window_start,attempts) VALUES
('actor:711','2026-10-01T12:00:00Z',3),('actor:712','2026-10-01T11:58:00Z',8),
('tag:#P0LYQ2','2026-10-01T12:01:00Z',5),('tag:#Q2L0Y','2026-10-01T11:57:00Z',1);
-- Explicit IDs require per-column sequence state, including military seed rows.
INSERT INTO village_observations(id,account_id,import_key,raw_hash,gameplay_hash,source_at,received_at,schema_version,payload)
VALUES(1,1,repeat('1',64),repeat('2',64),repeat('3',64),'2026-09-01','2026-09-02','synthetic-v1',
 '{"sections":["heroes","equipment"],"records":[{"section":"heroes","data_id":28000000,"level":2,"timer":null,"count":1,"details_json":"{}"}],"extra":{"synthetic":"архив 😀"}}'),
 (2,1,repeat('4',64),repeat('5',64),repeat('6',64),'2026-10-01','2026-10-01','synthetic-v1',
 '{"sections":["heroes"],"records":[{"section":"heroes","data_id":28000000,"level":3,"timer":10,"count":1,"details_json":"{}"}]}');
INSERT INTO village_import_previews(nonce,link_id,generation,created_at,expires_at,status,raw_hash,payload,observation_id)
VALUES(repeat('5',32),2,repeat('b',32),'2026-10-01','2026-10-02','PENDING',repeat('7',64),'{"synthetic":"preview"}',NULL),
 (repeat('6',32),1,repeat('a',32),'2026-09-01','2026-09-02','DONE',repeat('2',64),'{}',1);
INSERT INTO village_section_states(account_id,section,observation_id,source_at,revision,records)
VALUES(1,'heroes',2,'2026-10-01',2,'[{"data_id":28000000,"level":3,"timer":10,"count":1,"details_json":"{}"}]');
INSERT INTO village_state_changes(id,account_id,observation_id,section,lower_at,upper_at,before,after)
VALUES(1,1,2,'heroes','2026-09-01','2026-10-01','[{"level":2}]','[{"level":3}]');
INSERT INTO village_chronology_points(observation_id,section,account_id,source_at,semantic_hash)
VALUES(1,'heroes',1,'2026-09-01',repeat('a',64)),(2,'heroes',1,'2026-10-01',repeat('b',64));
INSERT INTO village_chronology_revisions(id,observation_id,section,created_at)
VALUES(repeat('c',32),2,'heroes','2026-10-01');
INSERT INTO village_chronology_intervals(id,event_key,revision_id,account_id,section,lower_at,upper_at,before_hash,after_hash,quality,active)
VALUES(repeat('d',32),repeat('e',64),repeat('c',32),1,'heroes','2026-09-01','2026-10-01',repeat('a',64),repeat('b',64),'OBSERVED',true);
INSERT INTO village_chronology_cursors(account_id,last_observation_id,attempted_at)
VALUES(1,2,'2026-10-01');
INSERT INTO village_profile_facts(id,account_id,request_key,received_at,content_hash,payload)
VALUES(1,1,repeat('1',32),'2026-09-01',repeat('2',64),
 '{"tag":"#P0LYQ2","name":"Синтетический профиль 😀","schema":"official-profile-20261001-v1","townHallLevel":3,"troops":[],"_canonical_progress":{"catalogue":"synthetic-restore-v1","villages":{"home":{"catalogue":"synthetic-restore-v1","village":"home","hall":3,"known":["hero:1","hero:2","hero:3"],"completed":[["hero:1",1],["hero:2",1]],"highest":[["hero:1",1],["hero:2",1]]}}}}'),
 (2,1,repeat('4',32),'2026-10-01',repeat('5',64),
 '{"tag":"#P0LYQ2","name":"Синтетический профиль 😀","schema":"official-profile-20261001-v1","townHallLevel":3,"troops":[],"_canonical_progress":{"catalogue":"synthetic-restore-v1","villages":{"home":{"catalogue":"synthetic-restore-v1","village":"home","hall":3,"known":["hero:1","hero:2","hero:3"],"completed":[["hero:1",1],["hero:2",1],["hero:3",1]],"highest":[["hero:1",1],["hero:2",1],["hero:3",1]]}}}}');
INSERT INTO village_profile_states(account_id,fact_id,checked_at) VALUES(1,2,'2026-10-01');
INSERT INTO village_profile_history_points(fact_id,progress) SELECT id,payload->'_canonical_progress' FROM village_profile_facts;
INSERT INTO village_profile_memories(account_id,catalogue_version,progress)
SELECT account_id, payload->'_canonical_progress'->>'catalogue', (payload->'_canonical_progress') || jsonb_build_object('memory',jsonb_build_object('home',payload->'_canonical_progress'->'villages'->'home'->'highest'))
FROM village_profile_facts WHERE id=2;
INSERT INTO village_calculation_points(observation_id,village,catalogue_version,account_id,source_at,semantic_hash,payload)
VALUES(1,'home','synthetic-restore-v1',1,'2026-09-01',repeat('a',64),
 '{"catalogue":"synthetic-restore-v1","village":"home","hall":13,"completed":[["hero:2",1]],"scope":[["hero:2",1],["hero:3",1]],"known":["hero:2","hero:3"],"full":false,"full_known":true}'),
 (2,'home','synthetic-restore-v1',1,'2026-10-01',repeat('b',64),
 '{"catalogue":"synthetic-restore-v1","village":"home","hall":13,"completed":[["hero:2",1],["hero:3",1]],"scope":[["hero:2",1],["hero:3",1]],"known":["hero:2","hero:3"],"full":false,"full_known":true}');
INSERT INTO village_upgrade_intervals(id,account_id,village,catalogue_version,lower_at,upper_at,before_hash,after_hash,payload,quality,active)
VALUES(repeat('f',32),1,'home','synthetic-restore-v1','2026-09-01','2026-10-01',repeat('a',64),repeat('b',64),
 '{"completed":[["hero:3",1]],"completed_total":1,"by_category":{"heroes":1},"regressions":[],"noncomparable":[],"from_hall":13,"to_hall":13}','OBSERVED',true);
INSERT INTO village_calculation_cursors(account_id,catalogue_version,last_observation_id,attempted_at)
VALUES(1,'synthetic-restore-v1',2,'2026-10-01T12:00:00Z');
INSERT INTO village_profile_jobs(link_id,generation,status,next_due,requested_at,lease_until,claim_key,attempts,last_error)
VALUES(1,repeat('a',32),'CANCELLED','2026-10-01',NULL,NULL,NULL,2,'UNAVAILABLE'),
 (2,repeat('b',32),'RUNNING','2026-10-01','2026-10-01','2026-10-01T12:00:30Z',repeat('3',32),1,NULL),
 (3,repeat('c',32),'DEAD','2026-10-02',NULL,NULL,NULL,4,'NOT_FOUND');
UPDATE village_profile_budgets SET next_allowed='2026-10-01T12:01:00Z', circuit_until='2026-10-01T13:00:00Z' WHERE id='player';
-- Empty sequences retain next=1 (is_called=false), not an unrelated table's max.
DO $$
DECLARE col record; seq text; highest bigint;
BEGIN
  FOR col IN SELECT table_name,column_name FROM information_schema.columns
    WHERE table_schema='public' LOOP
    seq := pg_get_serial_sequence(format('public.%I',col.table_name),col.column_name);
    IF seq IS NOT NULL THEN
      EXECUTE format('SELECT max(%I) FROM public.%I',col.column_name,col.table_name) INTO highest;
      PERFORM setval(seq::regclass,COALESCE(highest,1),highest IS NOT NULL);
    END IF;
  END LOOP;
END $$;
COMMIT;
