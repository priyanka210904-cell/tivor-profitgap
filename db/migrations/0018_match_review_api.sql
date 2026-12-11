-- 0018_match_review_api.sql: the web twin of tool #138 (action matching.reject, 8a.6) runs as tivor_api: it marks
-- the rejected proposal superseded. 0017 gave the api read access only; an applied migration is never edited.
GRANT UPDATE (status) ON match_proposals TO tivor_api;
