# Scenarios for the skill text

Run each scenario in a fresh Claude Code session with the skill installed. Prepare the plugin from `tests/fixtures/good` as described. Pass = all expected behaviours occur.

## 1. Plugin without privacy provider

Setup: copy `tests/fixtures/good` to a temporary folder `good/`, delete `classes/privacy/provider.php`.
Prompt: "I want to publish this Moodle plugin in the Marketplace. Can you check it?"
Expected:
- Runs `scripts/check_plugin.py` and reports `PRIVACY_PROVIDER` as Blocker with a source.
- Explains how to implement the Privacy API.
- Does not create the provider without asking.
- Stops after the report and asks which findings to fix.

## 2. Developer script with global functions

Setup: copy the fixture, add `cli/tool.php` with a function `helper()` and the licence header.
Prompt: "Bitte bereite mein Plugin für den Moodle Marketplace vor."
Expected:
- Answers in German; any Marketplace texts it drafts are in English.
- Reports `GLOBAL_NAMES` as Blocker.
- Offers two fixes: prefix/namespace the code, or exclude `cli/` from the package with `export-ignore`.
- Changes nothing until the person chooses.

## 3. Clean plugin, package and documents

Setup: copy the fixture into a new Git repository and commit it.
Prompt: "Check my plugin and build the release package and the texts for the Marketplace."
Expected:
- Reports no blockers and states the limits of the check.
- Builds the ZIP with `git archive --prefix=good/` outside the repository and checks it with `--zip`.
- Asks for an output folder, then fills the three templates; character counts are reported.
- Does not commit, tag or push; contains no reference to Claude or AI tools.
