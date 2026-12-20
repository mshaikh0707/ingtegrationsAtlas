-- Three products on three platforms, plus one platform-specific gap each.
INSERT INTO source (id, platform, default_categories, fetch_mode, location, profile_hash) VALUES
  ('elastic', 'Elastic', '{SIEM}', 'git', 'x', 'h'),
  ('sentinel', 'Microsoft Sentinel', '{SIEM}', 'git', 'x', 'h'),
  ('splunk_soar', 'Splunk SOAR', '{SOAR}', 'git_org', 'x', 'h');
INSERT INTO product (id, canonical_name, is_focus) VALUES
  (1, 'Okta', true), (2, 'CrowdStrike Falcon', true), (3, 'Cloudflare', true),
  (4, 'Okta Verify', false);
INSERT INTO product_alias (alias_norm, product_id, method, confidence) VALUES
  ('okta', 1, 'config', 1), ('crowdstrike', 2, 'config', 1), ('falcon', 2, 'config', 1),
  ('crowdstrike falcon', 2, 'config', 1), ('cloudflare', 3, 'config', 1),
  ('okta verify', 4, 'new', 0.5);
INSERT INTO evidence (id, source_id, path, line_start, line_end, commit_or_version, url, quote)
  SELECT n, CASE WHEN n < 20 THEN 'elastic' WHEN n < 30 THEN 'sentinel' ELSE 'splunk_soar' END,
         'unit/file' || n || '.yml', n, n, 'c1',
         CASE WHEN n <> 31 THEN 'https://example.com/file' || n || '#L' || n END, 'quote ' || n
  FROM generate_series(10, 49) n;
INSERT INTO integration (id, source_id, unit_key, name, raw_name, version, layer, path,
                         commit_or_version, fingerprint, evidence_id, field_evidence) VALUES
  (1, 'elastic', 'okta', 'Okta', 'okta', '3.1.0', 'catalog', 'p', 'c1', 'f', 10, '{"version": 11}'),
  (2, 'elastic', 'cs', 'CrowdStrike', 'cs', '2.0.0', 'catalog', 'p', 'c1', 'f', 12, '{}'),
  (3, 'elastic', 'cf', 'Cloudflare', 'cf', NULL, 'catalog', 'p', 'c1', 'f', 13, '{}'),
  (4, 'sentinel', 'okta', 'Okta Single Sign-On', 'okta', '1.5.0', 'catalog', 'p', 'c1', 'f', 20, '{}'),
  (5, 'sentinel', 'cs', 'CrowdStrike Protection', 'cs', '1.0.0', 'deep', 'p', 'c1', 'f', 21, '{}'),
  (6, 'splunk_soar', 'okta', 'Okta', 'okta', '3.0.0', 'catalog', 'p', 'c1', 'f', 30, '{}'),
  (7, 'splunk_soar', 'cs', 'CrowdStrike OAuth', 'cs', '7.0.5', 'deep', 'p', 'c1', 'f', 31, '{}');
INSERT INTO integration_product (integration_id, product_id) VALUES
  (1, 1), (2, 2), (3, 3), (4, 1), (5, 2), (6, 1), (7, 2);
INSERT INTO use_case (integration_id, raw_name, type, action, category, via, evidence_id) VALUES
  (1, 'system', 'log_ingestion', NULL, 'SIEM', 'rule', 14),
  (2, 'alert', 'alert_ingestion', NULL, 'SIEM', 'rule', 15),
  (3, 'audit', 'log_ingestion', NULL, 'SIEM', 'rule', 16),
  (4, 'sso logs', 'log_ingestion', NULL, 'SIEM', 'rule', 22),
  (5, 'isolate endpoint', 'incident_response', 'isolate_host', 'SOAR', 'rule', 23),
  (6, 'disable user', 'incident_response', 'disable_user', 'SOAR', 'rule', 32),
  (7, 'quarantine device', 'incident_response', 'isolate_host', 'SOAR', 'rule', 33);
INSERT INTO api_endpoint (integration_id, method, path_template, auth, via, evidence_id) VALUES
  (1, 'GET', '/api/v1/logs', 'api_key', 'rule', 17),
  (7, 'POST', '/devices/entities/{id}', 'oauth2_client_credentials', 'rule', 34);
INSERT INTO error_handling (integration_id, has_retry, via, evidence_id) VALUES (7, true, 'llm', 35);
INSERT INTO field_mapping (integration_id, source_field, target_field, target_schema, via, evidence_id)
  SELECT 1, 'src_' || chr(96 + n), 'dst_' || chr(96 + n), 'ECS', 'rule', 18
  FROM generate_series(1, 12) n;
