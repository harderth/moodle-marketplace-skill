---
name: moodle-marketplace-release
description: Use when preparing a Moodle plugin for submission to the Moodle Marketplace (formerly the Moodle Plugins directory) - checks any plugin against the official submission guidelines, explains findings as blocker, required or recommended, builds a clean release ZIP from Git and drafts the plugin page texts and submission form values. Triggers on Moodle Marketplace, plugins directory, submit, publish or release a Moodle plugin, approval blockers, release ZIP.
---

# Moodle Marketplace release

Prepare a Moodle plugin for the Moodle Marketplace: identify, check, report, package, draft documents. The person submits.

## Ground rules

- Reply in the language the person writes in. Write all Marketplace texts (short description, description, form values) in English.
- Never commit, push, tag, upload or create accounts. Suggest commands; the person runs them.
- Never change plugin files without the person's consent for the specific finding. After a change, run the check again.
- Never write references to Claude, AI tools or co-authorship into files, commit message suggestions or texts unless the person asks for them.
- Cite the source for every rule (`reference/guidelines.md`). Mark advice from `reference/lessons.md` as official or experience.
- Say openly when a result rests on a heuristic of the script.
- Stop after each step: summarise in a few lines, then ask before continuing.

## Workflow

### 1. Identify the plugin

- Read `version.php`: component, version, requires, supported, maturity, release, dependencies.
- Check Git: repository or not, branch, uncommitted changes.
- No `version.php`: stop and explain that this is not a Moodle plugin folder.

### 2. Check the guidelines date

- Read the summary date in `reference/guidelines.md`. If it is older than three months, say so.
- If a browser tool is available, offer to read the live pages listed there and report differences. Do not rely on plain HTTP fetches; the pages need JavaScript.

### 3. Check

- Run `python3 scripts/check_plugin.py <plugin-dir>` from this skill's folder. Add `--moodle <moodle-dir>` if a Moodle source folder is available (enables core string checks). Use `--json` to process the findings.
- Look up each finding in `reference/checks.md` and open the reported line before you pass it on; drop or flag false alarms.
- A folder check also sees files that the release package will leave out. The `--zip` check in step 5 is the one that counts.
- Do the manual checks listed at the end of `reference/checks.md`.
- If `moodle-plugin-ci` is available, suggest running it (phplint, phpcs, phpdoc, validate, savepoints, mustache, grunt, phpunit, behat) and include its results.

### 4. Report

- Group findings: Blocker, Required, Recommended. For each: file and line, why (with source), suggested fix.
- State the limits of the check.
- Ask which findings to fix. Fix only those, one at a time, and re-run the check.

### 5. Build the package

- No Git repository: explain how to build a clean ZIP by hand (copy the plugin into a folder named `<pluginname>`, remove development files, zip that folder from its parent with `zip -r -X`), then check it with `--zip`.
- Uncommitted changes: say so and ask the person to commit first. Do not build from an uncommitted state.
- No `.gitattributes`: show a proposal with `export-ignore` entries (CI files, editor files, developer tools, non-English language folders, tests if wanted) and create it only after consent.
- Build outside the repository: `git archive --format=zip --prefix=<pluginname>/ -o <out-dir>/<pluginname>_<version>.zip HEAD`.
- Check the ZIP: `python3 scripts/check_plugin.py --zip <file>`; if PHP is available, run `php -l` on every PHP file of the unpacked package.
- Recommend a test installation of the ZIP with developer debugging (see "Test-install the ZIP itself" in `reference/lessons.md`).

### 6. Draft the documents

- Ask for an output folder outside the plugin repository.
- Fill `templates/checklist.md`, `templates/form-values.md` and `templates/description.md`.
- Language: write the checklist in the person's language (translate its headings and fixed steps too); write the description and form values in English.
- Documents can be drafted before the package exists. Then, or while blockers, security or privacy problems are open, set the status to not ready.
- Under "Prepared", list only files that exist. Under "Fix before submitting", list the open findings with file and line, security first. Tick or remove fixed steps that are already done.
- Advise the person to report security problems privately, not in a public issue tracker.
- Derive the description from README and code. Mark every statement you could not confirm in the code with [unverified]. Report character counts (short description: 270 max, first 119 visible; description: 7000 max).
- Add open points, known risks and what was not verified to the checklist.

## Common mistakes

- Treating a green CI run as proof of Marketplace readiness. Template strings, privacy texts and package contents are not covered.
- Writing "or later" for Moodle versions that were not tested.
- Building the ZIP with the file manager instead of `git archive`.
- Publishing a repository without checking its history first (see `reference/lessons.md`).
