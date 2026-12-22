---
name: integration-expertise
description: Domain knowledge about security and observability integrations (SIEM, SOAR, observability), how each indexed platform packages them, field schemas (CIM, ECS, ASIM, OCSF), use-case types, response actions, API patterns and licensing terms. Use when writing or reviewing source profiles, extraction prompts, taxonomy or glossary entries, licence rules, agent answers, eval gold sets, or any question about what an integration does.
---

# Integration expertise

Use this to reason about integrations the way an integration engineer would. Facts stored by IntegrationAtlas still need evidence from the indexed files: this skill explains where to look and how to read what is there, it is not a source to cite.

## The three categories

- **SIEM**: getting data in. Logs, alerts, threat-intel indicators, asset and vulnerability data are collected from a product's API, a syslog stream, a cloud bucket or a queue, then parsed and mapped to the platform's schema for detection and search.
- **SOAR**: acting on data. Actions an analyst or playbook runs against a product: enrich (look up, get details, detonate), respond (isolate a host, block an IP, disable a user), and manage cases (create a ticket, add a comment). "On poll" or "fetch incidents" actions are SOAR's way of ingesting alerts.
- **Observability**: metrics, service checks, traces and application logs about the health and performance of systems, usually through an agent check or a cloud API.

One integration often spans categories, which is why use cases, not integrations, carry the category.

## How each platform packages an integration

Profiles live in `config/sources/*.yaml`; the roles there map to the files below.

**Microsoft Sentinel** (`Azure/Azure-Sentinel`, `Solutions/<name>/`)
- A solution bundles data connectors, parsers, analytic rules, hunting queries, workbooks and playbooks. Metadata is in `SolutionMetadata.json` and `Data/Solution_*.json`.
- Data connectors are either Azure Functions code (Python or PowerShell) polling an API, or codeless connectors (CCP) that declare the API call (`apiEndpoint`, auth, paging) and a `transformKql` that reshapes events in the data collection rule.
- Parsers are KQL functions. ASIM parsers normalise to the Advanced Security Information Model (`_Im_*`, `_ASim_*`).
- Playbooks are Logic Apps (`azuredeploy.json`) that call a product's API: these are the SOAR use cases.
- Release notes are a Markdown table of version, date and change.

**Elastic** (`elastic/integrations`, `packages/<name>/`)
- `manifest.yml` has the title, version, categories, `policy_templates` and `conditions` (Kibana version, and `conditions.elastic.subscription`: basic, gold, platinum or enterprise; a licensing signal).
- Each `data_stream/<name>/` is one kind of data: its `manifest.yml`, input templates in `agent/stream/*.yml.hbs` (inputs such as `httpjson`, `cel`, `aws-s3`, `gcp-pubsub`, `filestream`, `tcp`/`udp`), an ingest pipeline in `elasticsearch/ingest_pipeline/*.yml` whose `rename`/`set` processors map fields to ECS, and field definitions in `fields/*.yml`.
- `changelog.yml` lists versions with changes and links; `docs/README.md` explains setup, often with API permissions.

**Splunk add-ons** (technology add-ons, from Splunkbase archives in `data/splunk/`)
- `default/app.conf` and `app.manifest` hold the name and version.
- `default/inputs.conf` and `README/inputs.conf.spec` declare modular inputs (the ingestion use cases); Python under `bin/` calls the API.
- `props.conf` and `transforms.conf` extract and rename fields (`EXTRACT-`, `REPORT-`, `FIELDALIAS-`, `EVAL-`, `LOOKUP-`); `eventtypes.conf` and `tags.conf` place events in CIM data models (Authentication, Network Traffic, Endpoint, Malware, Change, ...).

**Splunk SOAR** (`splunk-soar-connectors` GitHub org, one repo per app)
- Older apps have a JSON manifest listing `actions`, each with `action`, `identifier`, `type` (`investigate`, `contain`, `correct`, `generic`, `ingest`, `test`), parameters and output data paths. Newer apps declare actions in Python under `src/`.
- The connector class's `handle_action` dispatches to one handler per action; `on poll` ingests alerts or events.

**Datadog** (`DataDog/integrations-core`, `integrations-extras`)
- `manifest.json` has the display name, classifier tags (`Category::Security`, `Supported OS::Linux`, `Offering::Integration`) and assets.
- Agent checks are Python packages with `conf.yaml.example`; `metadata.csv` lists the metrics; log pipelines under `assets/logs/` remap attributes.
- Many API-based (crawler) integrations are run by Datadog itself and have no code in these repos.

## Schemas

- **CIM**: Splunk's Common Information Model, a set of data models and field names.
- **ECS**: Elastic Common Schema, dotted field names (`source.ip`, `user.name`, `event.action`).
- **ASIM**: Sentinel's normalisation schemas, applied by KQL parsers.
- **OCSF**: an open, vendor-neutral event schema.
- **CEF**: a log format (key=value after a header), not a schema to map into.

Comparing mappings across platforms means comparing which source fields each platform maps to which target field; a field mapped on one platform and missing on another is a gap worth reporting.

## Use cases and actions

Types and their categories are in `config/taxonomy.yaml`: `log_ingestion`, `alert_ingestion`, `threat_intel_ingestion`, `asset_inventory`, `vulnerability_ingestion` (SIEM); `alert_enrichment`, `incident_response`, `case_management`, `identity_management` (SOAR); `metrics_collection` (Observability).

Response actions are canonical: `isolate_host`, `unisolate_host`, `block_ip`, `block_domain`, `block_hash`, `quarantine_file`, `disable_user`, `reset_password`, `kill_process`, `run_scan`. Map a platform's phrasing ("contain host", "network isolate", "lift containment") to one of these; when none fits, leave the action empty rather than stretching one.

The `raw_name` is the real command, action, data stream or input name; keep it exactly as written.

## API patterns to read from code and docs

- **Auth**: API key, basic, bearer token, OAuth2 client credentials or authorization code, JWT, AWS SigV4, Azure AD (Entra) app registration.
- **Pagination**: offset, page number, cursor, `Link` header, `next` URL, or time windows.
- **Rate limits**: honouring `Retry-After`, exponential backoff, fixed sleeps, or nothing found.
- **Polling**: a checkpoint (last timestamp or cursor) stored between runs, and a lookback on first run.
- **Permissions**: OAuth scopes (`okta.logs.read`), Graph API permissions (`AuditLog.Read.All`), API roles. The docs or setup UI usually list them; record the exact string.

## Licensing terms

- **Free trial**: time-limited full or partial access for evaluation.
- **NFR** (not for resale): a free licence vendors give partners and technology alliances to build and test integrations.
- **Tier or edition**: a named plan (Standard, Premium, Enterprise). APIs and log types are often limited to higher tiers or sold as **add-ons**.
- Pricing pages rarely say which API needs which tier. Permission and API reference pages, and integration setup docs ("requires a Premium licence"), are better evidence. When nothing says, the answer is unknown.

## Product names

Products are renamed and spelled differently per platform. Known renames include Azure Active Directory to Microsoft Entra ID, Windows Defender ATP to Microsoft Defender for Endpoint, OpenDNS to Cisco Umbrella, and G Suite to Google Workspace. Add old names as aliases in `config/products.yaml`, never as new products.

## Reading evidence well

- Prefer what the code or manifest declares over what a README says; READMEs go stale.
- An integration may be deprecated or community-supported; the manifest or publisher says which.
- A version's date comes from the changelog, not from the commit date.
- If two files disagree, store both with their evidence or store unknown; never pick one silently.
