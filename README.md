<p align="center">
  <img src="assets/logo.svg" alt="A stack of plugin blocks, an arrow and a plugin directory grid" width="300">
</p>

<h1 align="center">moodle-marketplace-release</h1>

<p align="center">
  <strong>Get your Moodle plugin Marketplace-ready.</strong><br>
  A <a href="https://claude.com/claude-code">Claude Code</a> skill that checks, packages and describes your Moodle plugin.
</p>

<p align="center">
  <a href="https://github.com/harderth/moodle-marketplace-skill/actions/workflows/tests.yml"><img src="https://github.com/harderth/moodle-marketplace-skill/actions/workflows/tests.yml/badge.svg" alt="Tests"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/licence-GPL--3.0--or--later-blue.svg" alt="Licence: GPL v3 or later"></a>
  <img src="https://img.shields.io/badge/python-3.9%2B-3776AB.svg" alt="Python 3.9+">
  <a href="https://claude.com/claude-code"><img src="https://img.shields.io/badge/Claude%20Code-skill-F98012.svg" alt="Claude Code skill"></a>
</p>

<p align="center">
  <a href="#installation">Installation</a> ·
  <a href="#usage">Usage</a> ·
  <a href="#what-the-checker-looks-for">Checks</a> ·
  <a href="#limitations">Limitations</a> ·
  <a href="#contributing">Contributing</a>
</p>

---

The skill prepares any Moodle plugin for submission to the [Moodle Marketplace](https://moodle.org/plugins/) (formerly the Moodle Plugins directory). It walks you through the release step by step:

| Step | What happens |
| --- | --- |
| 1. **Identify** | Component, type, versions and supported Moodle branches. |
| 2. **Check** | Compares the plugin with the official submission guidelines and reports each finding as *blocker*, *required* or *recommended*, with the source of the rule. |
| 3. **Fix** | Fixes findings, but only the ones you agree to. |
| 4. **Package** | Builds a clean release ZIP from Git: no `.git`, no dev files, correct top-level folder. |
| 5. **Draft** | Writes the plugin page texts (short description, description) and the values for the submission form. |

> [!NOTE]
> You stay in control. The skill never commits, pushes, tags, uploads or creates accounts. It suggests commands, you run them.

## Requirements

- Claude Code
- Python 3.9 or newer (standard library only)
- Git, and optionally PHP (for `php -l`) and a local Moodle checkout (for core string checks)

## Installation

### Option A: as a Claude Code plugin (recommended)

In Claude Code:

```text
/plugin marketplace add harderth/moodle-marketplace-skill
/plugin install moodle-marketplace-release@moodle-marketplace-skill
```

Updates later with `/plugin marketplace update moodle-marketplace-skill`.

### Option B: copy the skill folder

```bash
git clone https://github.com/harderth/moodle-marketplace-skill.git
```

For all your projects:

```bash
cp -R moodle-marketplace-skill/skills/moodle-marketplace-release ~/.claude/skills/
```

For one plugin project only (run inside the plugin repository):

```bash
mkdir -p .claude/skills && cp -R /path/to/moodle-marketplace-skill/skills/moodle-marketplace-release .claude/skills/
```

## Usage

Open Claude Code in your plugin folder and ask, for example:

> Prepare this plugin for the Moodle Marketplace.

The skill answers in your language; the Marketplace texts are always written in English. After every step it summarises the result and asks before it continues.

### Running the checker without Claude

The checker script works on its own as well:

```bash
python3 skills/moodle-marketplace-release/scripts/check_plugin.py path/to/plugin
```

```bash
python3 skills/moodle-marketplace-release/scripts/check_plugin.py --zip path/to/package.zip --moodle path/to/moodle
```

Add `--json` for machine-readable output. Exit codes: `0` no blocker, `1` blocker found, `2` usage error.

Example output for a plugin with a missing privacy provider and licence file:

```text
# Marketplace check: block_demo

Guidelines summary as of 2026-12-02.

Blockers: 1 · Required: 1 · Recommended: 0

## Blockers

- `PRIVACY_PROVIDER` db/install.xml:1 — The plugin creates database tables but has no classes/privacy/provider.php.

## Required

- `LICENSE_FILE` .:1 — No licence file (LICENSE, LICENCE or COPYING) in the plugin root.
```

## What the checker looks for

A selection; the full catalogue with fixes and known false alarms is in [`reference/checks.md`](skills/moodle-marketplace-release/reference/checks.md).

| Area | Examples | Level |
| --- | --- | --- |
| Metadata | `version.php` fields, at least one maintained Moodle branch | Blocker / Required |
| Naming | Frankenstyle prefixes for global names and database tables | Blocker |
| Security | Superglobals, `eval` / `unserialize` with variable input, pages without login check | Blocker / Recommended |
| Privacy | Privacy provider present, user columns declared in the metadata | Blocker / Required |
| Licensing | Licence file, `@copyright` tags, declared third-party libraries | Required |
| Language | English only in the package, no undefined strings | Required |
| Package | Correct top-level folder, no `.git`, `__MACOSX` or editor folders in the ZIP | Blocker / Required |

## Repository layout

```text
.claude-plugin/              plugin and marketplace manifests
assets/                      logo
skills/moodle-marketplace-release/
  SKILL.md                   workflow and ground rules for Claude
  reference/                 guidelines summary, check list, lessons learned
  scripts/check_plugin.py    the checker
  templates/                 checklist, description and form-value templates
tests/                       unit tests and fixture plugin
```

## Limitations

- The checker uses heuristics (for example for SQL injection or missing capability checks). It points to likely problems; it does not replace a code review.
- The Moodle reviewers have the final say. The skill cites the guidelines it relies on so you can verify each finding.
- The guideline summary and the list of maintained Moodle branches carry a date. If they are out of date, please open an issue.

## Development

Run the tests:

```bash
python3 -m unittest -v tests/test_check_plugin.py
```

`tests/scenarios.md` describes three manual scenarios for the skill text.

When the Marketplace documentation changes or a new Moodle version is released, update `reference/guidelines.md`, the branch list in `reference/checks.md` and `MAINTAINED_BRANCHES` in `scripts/check_plugin.py`. Add new pitfalls to `reference/lessons.md` and mark them as *official* or *experience*.

## Contributing

Issues and pull requests are welcome, especially:

- reports of findings that the Marketplace reviewers raised and the checker missed,
- false positives on real plugins,
- updates when the guidelines change.

Please include a minimal example (or a link to the plugin) and add a test in `tests/test_check_plugin.py` for checker changes.

## Licence

GNU GPL v3 or later, see [LICENSE](LICENSE). This project is not affiliated with Moodle Pty Ltd.
