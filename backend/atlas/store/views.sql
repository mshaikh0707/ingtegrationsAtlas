CREATE VIEW v_integration AS
SELECT i.id AS integration_id, s.platform, i.source_id, i.name, i.version, i.layer, i.url,
       i.categories, i.publisher,
       COALESCE(array_agg(DISTINCT p.canonical_name) FILTER (WHERE p.id IS NOT NULL), '{}') AS products,
       i.evidence_id
FROM integration i JOIN source s ON s.id = i.source_id
LEFT JOIN integration_product ip ON ip.integration_id = i.id
LEFT JOIN product p ON p.id = ip.product_id
WHERE i.status = 'ok'
GROUP BY i.id, s.platform;

CREATE VIEW v_use_case AS          -- one row per (use case, linked product)
SELECT u.id AS use_case_id, u.integration_id, s.platform, i.name AS integration, p.canonical_name AS product,
       u.raw_name, u.name, u.type, u.action, u.category, u.data_objects,
       u.version_added, u.date_added, u.date_source, i.layer, u.evidence_id
FROM use_case u JOIN integration i ON i.id = u.integration_id AND i.status = 'ok'
JOIN source s ON s.id = i.source_id
LEFT JOIN integration_product ip ON ip.integration_id = i.id
LEFT JOIN product p ON p.id = ip.product_id;

CREATE VIEW v_endpoint AS
SELECT e.id AS endpoint_id, e.integration_id, s.platform, i.name AS integration,
       COALESCE(array_agg(DISTINCT p.canonical_name) FILTER (WHERE p.id IS NOT NULL), '{}') AS products,
       e.method, e.host, e.path_template, e.auth, e.pagination, e.rate_limit,
       COALESCE(array_agg(DISTINCT u.raw_name) FILTER (WHERE u.id IS NOT NULL), '{}') AS use_cases,
       eh.has_retry, eh.backoff, eh.handles_429, eh.logs_errors,
       e.evidence_id, eh.evidence_id AS error_handling_evidence_id
FROM api_endpoint e JOIN integration i ON i.id = e.integration_id AND i.status = 'ok'
JOIN source s ON s.id = i.source_id
LEFT JOIN integration_product ip ON ip.integration_id = i.id LEFT JOIN product p ON p.id = ip.product_id
LEFT JOIN use_case_endpoint ue ON ue.endpoint_id = e.id LEFT JOIN use_case u ON u.id = ue.use_case_id
LEFT JOIN error_handling eh ON eh.integration_id = i.id
GROUP BY e.id, s.platform, i.name, eh.integration_id;

CREATE VIEW v_field_mapping AS
SELECT f.id AS mapping_id, s.platform, i.name AS integration, p.canonical_name AS product,
       f.source_field, f.target_field, f.target_schema, f.transform, u.raw_name AS use_case, f.evidence_id
FROM field_mapping f JOIN integration i ON i.id = f.integration_id AND i.status = 'ok'
JOIN source s ON s.id = i.source_id
LEFT JOIN integration_product ip ON ip.integration_id = i.id LEFT JOIN product p ON p.id = ip.product_id
LEFT JOIN use_case u ON u.id = f.use_case_id;

CREATE VIEW v_permission AS
SELECT pm.id AS permission_id, s.platform, i.name AS integration, p.canonical_name AS product,
       u.raw_name AS use_case, pm.scope_or_role, pm.evidence_id
FROM permission pm JOIN integration i ON i.id = pm.integration_id AND i.status = 'ok'
JOIN source s ON s.id = i.source_id
LEFT JOIN integration_product ip ON ip.integration_id = i.id LEFT JOIN product p ON p.id = ip.product_id
LEFT JOIN use_case u ON u.id = pm.use_case_id;

CREATE VIEW v_licence AS
SELECT p.canonical_name AS product, 'feature' AS kind, lf.feature AS name,
       lf.free_trial, lf.nfr, lf.licensed, t.tier_name AS min_tier, NULL::text AS use_case_type,
       NULL::text AS access, lf.evidence_id
FROM licence_feature lf JOIN product p ON p.id = lf.product_id LEFT JOIN licence_tier t ON t.id = lf.min_tier_id
UNION ALL
SELECT p.canonical_name, 'requirement', COALESCE(lr.action, lr.use_case_type),
       NULL, NULL, NULL, t.tier_name, lr.use_case_type, lr.access, lr.evidence_id
FROM licence_requirement lr JOIN product p ON p.id = lr.product_id LEFT JOIN licence_tier t ON t.id = lr.tier_id;

CREATE VIEW v_coverage AS
SELECT p.canonical_name AS product, p.is_focus, s.platform, u.category,
       count(DISTINCT i.id) AS integrations, count(DISTINCT u.id) AS use_cases,
       min(u.evidence_id) AS evidence_id
FROM product p JOIN integration_product ip ON ip.product_id = p.id
JOIN integration i ON i.id = ip.integration_id AND i.status = 'ok'
JOIN source s ON s.id = i.source_id
LEFT JOIN use_case u ON u.integration_id = i.id
GROUP BY p.canonical_name, p.is_focus, s.platform, u.category;

CREATE VIEW v_chronology AS
SELECT product, platform, integration, raw_name, name, type, action, category,
       version_added, date_added, date_source, evidence_id
FROM v_use_case ORDER BY product, platform, date_added NULLS LAST, version_added;

CREATE VIEW v_priority AS
SELECT p.canonical_name AS product, ps.use_case_type, NULLIF(ps.action, '') AS action,
       ps.score, ps.tier, ps.components, ps.computed_at
FROM priority_score ps JOIN product p ON p.id = ps.product_id;

CREATE VIEW v_change AS
SELECT c.at, c.change, c.detail, s.platform, i.name AS integration, c.run_id
FROM integration_change c LEFT JOIN integration i ON i.id = c.integration_id
LEFT JOIN source s ON s.id = i.source_id;

-- agent role
-- Roles are shared by the whole server, so a second database (atlas_test) finds it already there.
DO $$ BEGIN
  CREATE ROLE atlas_agent LOGIN PASSWORD 'atlas_agent';
EXCEPTION WHEN duplicate_object OR unique_violation THEN NULL;
END $$;
GRANT USAGE ON SCHEMA public TO atlas_agent;
GRANT SELECT ON v_integration, v_use_case, v_endpoint, v_field_mapping, v_permission,
  v_licence, v_coverage, v_chronology, v_priority, v_change TO atlas_agent;
GRANT SELECT ON evidence, chunk TO atlas_agent;   -- read_source and search
ALTER ROLE atlas_agent SET statement_timeout = '5s';
