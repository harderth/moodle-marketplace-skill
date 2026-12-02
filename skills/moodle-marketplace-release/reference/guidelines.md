# Moodle Marketplace submission guidelines (summary)

Summary date: 2026-12-02

Sources (Confluence pages; they need JavaScript, a plain fetch returns an empty page):

- Plugin submission guidelines: https://moodle.atlassian.net/wiki/external/ODRhYjAyNTY4NDVmNGJlNjljN2ViMzkwYzdmYmIwMGI
- Submit a plugin: https://moodle.atlassian.net/wiki/external/MTA2NzQ5NWI0YmVmNDMxMWEzZWEyZjBjM2JmYzcyMDY
- Set up and publish your plugin page: https://moodle.atlassian.net/wiki/external/OTE4YmM3MDlmM2ZjNDczMGFlNzRlZGM0YTlmNGVlNDU
- Quick guide to listing a plugin: https://moodle.atlassian.net/wiki/external/MzFlM2RkYjM3ZDVhNDgyMGJmYjA2ZjIyMzQ1NDRlYmY
- Product Scope Policy: https://moodle.atlassian.net/wiki/external/Mjk2NzgwYjAzY2Q4NDAyNmJlYWY4OTRhOWVmY2ExYjc

The old checklist on moodledev.io (`/general/community/plugincontribution/checklist`) is marked as legacy and does not apply to new submissions.

Levels: **Blocker** = listed as approval blocker. **Required** = demanded by the guidelines. **Recommended** = advice in the guidelines or good practice.

## Metadata

| Rule | Level |
|---|---|
| Short description (one or two sentences) and full description in English; keep them consistent with the README. | Required |
| Support at least one currently maintained Moodle version. | Required |
| Repository name `moodle-{plugintype}_{pluginname}`. | Recommended |
| Source code URL; private repositories are allowed, reviewers may ask for access. | Required |
| Public, accessible issue tracker. | Blocker |
| Documentation URL. | Required |
| Screenshots that show the plugin in use. | Required |

## Licensing and rights

| Rule | Level |
|---|---|
| State the licence on the plugin page and ship a licence file in the package. | Required |
| Code that reproduces or adapts a substantial part of Moodle must be GPL v3. | Required |
| Declare third-party libraries in `thirdpartylibs.xml`. | Required |
| You warrant that you own or may distribute everything you submit. | Required |
| Removing copyright notices of reused code, or using code against its licence. | Blocker |

## Subscriptions and external services

| Rule | Level |
|---|---|
| A plugin that needs a paid service of the provider must be listed as paid. | Required |
| Payments outside the Marketplace, or ads linking to paid products elsewhere. | Blocker |
| Third-party services: name them, explain what depends on them, how to get credentials, and give reviewers demo credentials. | Required |

## Usability

| Rule | Level |
|---|---|
| Installs from the ZIP with Moodle's normal plugin installer. | Required |
| Non-standard post-installation steps are listed in the description and README. | Required |
| Dependencies on other plugins are named in description and README and declared in `version.php`. | Required |
| No Composer or similar tools required from administrators. | Required |
| No PHP warnings, notices or errors with developer debugging. | Required |
| Works with MySQL and PostgreSQL (use the DML API). Failing on PostgreSQL without documented limits. | Blocker |

## Coding

| Rule | Level |
|---|---|
| Moodle coding style; `moodle-plugin-ci` runs during review. | Recommended |
| Comments, variable and function names in English. | Required |
| Licence boilerplate in every file. | Required |
| `@copyright` tag with your name in every file. | Required |
| Namespaced CSS selectors (styles.css files are concatenated site-wide). | Required |
| Frankenstyle names for tables, settings, functions, classes, constants, variables. Collisions or missing prefixes. | Blocker |
| Settings in `config_plugins`, names `plugintype_pluginname/settingname`, read with `get_config()`. | Required |
| Strings via `get_string()`, only English shipped, data-only language files, no capitalised titles in `lang/en`. | Required |

## Privacy and security

| Rule | Level |
|---|---|
| Processing personal data or integrating external systems without a compliant Privacy API (including metadata). | Blocker |
| Document all personal data in the description and the Privacy API. | Required |
| No direct superglobals; use `required_param()`/`optional_param()`. | Required |
| Placeholders in SQL, `sesskey` checks, `require_login()`, capability checks before showing content or acting. | Required |
| Avoid `eval()`, `unserialize()`, `call_user_func()` on user data. | Required |
| Non-compliance with Moodle security guidelines. | Blocker |
| Activity modules without backup and restore. | Blocker |
| Replicating differentiating features of Moodle Workplace (Product Scope Policy). | Blocker |
| Use of Moodle trademarks against the Trademark Policy. | Blocker |
| Non-compliance with the Moodle.org Site Policy. | Blocker |

## Submission and review

- Sign in to Moodle Marketplace, choose *Submit a plugin*, free or paid, upload the ZIP, add details, documentation, screenshots.
- Automated checks: archive validation and `moodle-plugin-ci`. They must pass before manual review.
- Free plugins: reviewed once, no guaranteed timeframe; the review checks the uploaded ZIP against these guidelines but does not test all functionality.
- Review states: submitted, in review, changes needed, review passed. Nothing is published automatically; after passing, the person publishes the page.

## Plugin page

- Short description: up to 270 characters; cards show the first 119.
- Description: up to 7000 characters, rich text.
- Screenshots: at least 128 px and at most 480 px wide; real, current, readable, no personal data.
