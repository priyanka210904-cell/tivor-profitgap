-- 0028: client_facts.kind += 'payment_terms' (04 section 8; owner 2026-11-24: customer payment terms in days, stated by
-- the owner, tag A). The kind was already read by code (pg.compute.fact_kinds) but this check refused to store it.
-- Additive only; no earlier file is edited (README rule).
ALTER TABLE client_facts DROP CONSTRAINT client_facts_kind_check;
ALTER TABLE client_facts ADD CONSTRAINT client_facts_kind_check CHECK (kind IN (
  'owner_fact','question_answer','classification','alias','rate','unit','formula','routing','exclusion',
  'related_party','goal',
  'known_event','planned_change','business_change','safety_floor','credit_terms','facility','payment_terms'));
