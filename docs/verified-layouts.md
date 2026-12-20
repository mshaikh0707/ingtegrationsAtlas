# Verified source layouts (T07)

Checked on 20 Dec 2026 against the live repositories. Splunk add-ons are **not verified**: the Splunkbase downloads (H2) are still missing.

| Source | Commit | Units found | Fixtures |
|---|---|---|---|
| Elastic | `2719e5ef` | 525 folders in `packages/` | okta, sentinel_one, jamf_pro |
| Microsoft Sentinel | `718b23c` | 616 entries in `Solutions/` | Okta Single Sign-On, SentinelOne, Cloudflare |
| Datadog core | `881d4fa` | 353 folders with `manifest.json` | jamf_pro, tenable, palo_alto_panorama |
| Datadog extras | `567afe8` | 257 folders with `manifest.json` | none |
| Splunk SOAR | per repo | 545 public repos, including archived ones | okta, sentinelone, crowdstrikeoauth |

That is about 2,300 units before filtering, so the 1,000+ catalog target is realistic.

Fixtures leave out images, dashboards, workbooks, deployment packages, test data and files over 200 KB. Each has a `fixture_meta.json` with its repo, path and commit.

## Changes needed in the profiles (for T13)

| # | Source | Draft assumption | What is really there | Fix |
|---|---|---|---|---|
| 1 | Splunk SOAR | Every connector has a JSON manifest at the repo root | `crowdstrikeoauth` uses the newer SDK layout: `pyproject.toml` plus `src/actions/*.py`, with no root JSON | Drop `require: ["*.json"]`. Add `pyproject.toml` as a manifest and `src/**/*.py` as code. Read actions with a regex on `@app.action(...)` |
| 2 | Splunk SOAR | `name` is always given | SDK actions may leave out `name=` (for example `assign_hosts.py`), so it has to come from the function name | Regex must fall back to the `def` name |
| 3 | Splunk SOAR | All repos are current | `crowdstrike` is archived and replaced by `crowdstrikeoauth` | Skip archived repos in the `git_org` fetcher, or the product is counted twice |
| 4 | Datadog | Focus products are in `integrations-core` | By folder name, only Jamf Pro, Tenable and Palo Alto Panorama match in core, and Zscaler in extras. Okta, CrowdStrike, SentinelOne, GitHub and Cloudflare have no folder in either | Add a `datadog_saas` docs profile, or accept thin focus-product coverage. See the open question below |
| 5 | Datadog | Name, version and description are top-level keys | Manifest v2 keeps them under `tile` (`tile.title`, `tile.description`, `tile.classifier_tags`) and has no version | Rules for `tile.*`; take the version from the changelog |
| 6 | Datadog | Changelog headings look like `## 1.2.3 - date` | `## 3.2.0 / 2025-11-26 / Agent 7.74.0` | The `markdown_headings` regex in plan §6.4 must also accept `/` before the date |
| 7 | Sentinel | The folder is `Data/` | Okta's is `data/` (lower case) | List both; globs are case-sensitive on Linux |
| 8 | Sentinel | Release-note dates are ISO | The column is `DD-MM-YYYY` | The `markdown_table` parser needs a date format setting. Guessing would swap days and months |
| 9 | Sentinel | Every connector file is one use case | `Data Connectors/` also holds tables, data collection rules, polling settings and deployment templates | Only files with `properties.connectorUiConfig.title` or a top-level `title` are use cases |
| 10 | Sentinel | Endpoints need the LLM | Codeless connectors state them in polling files: `[].properties.request` has `apiEndpoint`, `httpMethod`, `retryCount` and `rateLimitQPS` | Add an `endpoints` rule. `apiEndpoint` can be an ARM `concat(...)` expression, so endpoint normalisation must handle that |
| 11 | Sentinel | `version` from either manifest | SentinelOne has both `SolutionVersion: 1.0.1` and `version: 3.2.3`; the second matches the release notes | Use `version` from `SolutionMetadata.json` first |
| 12 | Sentinel | Old connectors are gone | Titles include `[DEPRECATED] ...` | Keep them, but decide whether they count as use cases |

The Elastic draft matched the fixtures: `manifest.yml`, `changelog.yml`, `data_stream/*/manifest.yml`, and `rename` processors in the ingest pipelines. The comments inside `.yml.hbs` files (`{{! ... }}`) must also be removed before parsing.

## Elastic cannot be checked out on Windows

Some Elastic file names contain `:`. The fetcher therefore never checks out: it reads files from a bare clone, so this now works on Windows too (plan §6.2).

## Found while ingesting everything (20 Dec 2026)

- **Splunk SOAR has three ways to register an action**: `@app.action(...)`, `app.register_action(...)` and `app.action(...)(function)`. The profile reads all three, plus the older JSON manifests.
- **Unfinished SOAR repos:** 23 repos hold only the untouched connector template ("Example App Name") and are skipped. Another 11 have no code.
- **SOAR product names** can be generic ("Firewall", "ITM"); the app name is used instead.
- **Elastic `httpjson` and `cel` inputs** state their request URL when it is fixed. 123 calls in 55 packages are read without a model. Where a template has an if/else with two URLs, only the last is read.
- **Datadog** lists data types only for tiles that declare them, so some checks have no use cases until deep extraction.

## Field mappings on three platforms (21 Dec 2026)

Until now only Elastic's `rename` steps were read, and every target was labelled ECS, even vendor fields such as `okta.actor.id`. A comparison therefore had one side. What the files hold:

- **Elastic** ingest pipelines: 23,720 `rename`, 9,796 `set` with `copy_from`, 7,549 `append` of a field, 5,628 `convert`, 3,833 `date` and 668 `set` with one `{{field}}`. The raw field is usually renamed into the integration's own name first (`json.actor.id` to `okta.actor.id`) and copied to the ECS field later (`user.id`). Some pipelines rename the whole `json` object, so their fields start with the package name (`github.actor`). 18 pipeline files do not parse.
- **Sentinel**: 449 files in 265 solutions have a `transformKql` (data collection rules, in four JSON shapes), and 719 parser files in 194 solutions have a KQL `FunctionQuery`. Custom-table columns end in a type suffix (`actor_id_s`); several parsers read both the old and the new table.
- **Datadog**: `assets/logs/*.yaml` pipelines remap attributes; `*_tests.yaml` files are test data. Targets are Datadog attributes (`usr.id`), and some integrations also map to `ocsf.*`.

After the change: 40,392 Elastic, 25,186 Sentinel and 1,378 Datadog mappings, of which 17,356, 2,907 and 239 reach a standard field (ECS, ASIM, OCSF). The quote of every one is in its file. For 0.7% of Elastic mappings the quote holds only one of the two names: 260 `date` steps whose target is Elastic's default `@timestamp`, which is not written in the file, and 22 templates too long or split over lines. For 5% of Sentinel mappings the source is stored in its plain form (`json_data.postal_code` for `json_data['postal_code']`, `files.x` for `files[0].x`), so the quote holds it as written.

## Open question: Datadog SaaS integrations

`owner: saas-integrations` appears in the Jamf Pro manifest, so some SaaS integrations do live in `integrations-core`. Okta, CrowdStrike and similar products are missing from both repos. Their public documentation pages are the likely source, but that has not been checked yet.
