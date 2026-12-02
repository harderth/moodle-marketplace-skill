# Lessons learned

Pitfalls that are easy to miss. Each entry: problem, how to notice, what to do. **Source: official** means the Marketplace documentation says so; **Source: experience** means it was observed in practice and is not an official rule.

## Account and guidelines

### The Marketplace needs its own account
Source: official. A Moodle.org login does not work. Sign up with the same email address as your Moodle.org account so the accounts can be linked.

### The guideline pages need JavaScript
Source: experience. The Confluence pages return an empty shell to plain HTTP fetches. Open them in a browser. The moodledev.io checklist is legacy.

### Free plugins have no review deadline
Source: official. There is no guaranteed review time. The review checks the ZIP against the guidelines and does not test all functionality, so it is no proof that the plugin works.

### Publishing is your step
Source: official. After "Review passed", nothing is public yet. Review the plugin page and publish it yourself.

## Repository and rights

### The issue tracker must be public
Source: official. The code repository may stay private; the issue tracker may not. A public GitHub repository with issues enabled covers both.

### Making a repository public exposes its whole history
Source: experience. All branches, every commit message, author email addresses and old files become visible. Check them before switching the visibility; consider a fresh branch without history for the release.

### Clarify publishing rights
Source: official. You warrant that you may distribute what you submit. If the plugin was written as part of employment, ask your employer first.

### Trademarks
Source: official. "Moodle" in the plugin name, logo or texts can violate the Trademark Policy. Prefer neutral names.

## Package

### Build the ZIP from Git
Source: experience. `git archive --format=zip --prefix=<pluginname>/ -o <file>.zip HEAD` takes the committed state only and honours `export-ignore` in `.gitattributes`. ZIPs made with the macOS Finder contain `__MACOSX` and `.DS_Store`.

### The top-level folder is the plugin name without type
Source: experience. `block_example` ships as `example/`. Moodle's installer expects this folder name.

### Developer tools do not belong in the package
Source: official. Global functions without prefix are a blocker even in helper scripts. Exclude `cli/` test-data tools, CI configuration and editor files with `export-ignore`.

### Ship English only
Source: official. Other languages go through AMOS after approval. Keep your translations in the repository and exclude them from the package.

## Errors that tests often miss

### Undefined strings in templates
Source: experience. `{{#str}}close, core{{/str}}` looks fine but `close` does not exist in core. Moodle reports it only when the template is loaded through AJAX, so PHPUnit and Behat may stay green.

### fullname() with incomplete user records
Source: experience. Loading users with only `firstname, lastname` and calling `fullname()` triggers a debugging message. Load all name fields (`\core_user\fields::get_name_fields()`).

### Non-unique first column in get_records_sql()
Source: experience. The first column becomes the array key. Duplicates trigger a debugging message and drop rows, for example when two activity types share an instance ID.

### resetDebugging() can hide real warnings
Source: experience. Tests that call `$this->resetDebugging()` without asserting the message hide problems. Prefer `assertDebuggingCalled()` or fix the cause.

### Test-install the ZIP itself
Source: experience. Install the release ZIP (not the repository) on a clean Moodle with developer debugging (`$CFG->debug = E_ALL; $CFG->debugdisplay = 1;`), run the plugin's scheduled tasks, open its pages as a student and check the web server log for `Debugging:` lines.

### Check the ZIP, not only the working folder
Source: experience. The working folder contains developer files that `export-ignore` removes. Run the checker on the built ZIP before submitting.

## version.php and versions

### requires is the oldest supported build
Source: official. Use the `version.php` build of the oldest branch you support, for example `2024100700` for Moodle 4.5. `supported` is information only and does not block installation.

### Only claim what you tested
Source: experience. Writing "Moodle 4.5 or later" invites installs on newer branches. Moodle 5.3, for example, removed the old global `external_*` class aliases.

### Declare core plugins you query directly
Source: official. If your SQL reads tables of a standard activity or of `logstore_standard`, declare the plugin in `$plugin->dependencies` and name it in the description.

### Version bumps need fresh test environments
Source: experience. After raising `$plugin->version`, re-initialise PHPUnit and Behat (`admin/tool/phpunit/cli/init.php`, `admin/tool/behat/cli/init.php`).

## Privacy

### Every stored column belongs in the metadata
Source: official. Declare each column except `id`. Often forgotten: `usermodified`. Keep the export consistent with the metadata.

### Moodle logs are visible to teachers
Source: experience. Event data (including the `other` field) shows up in course logs that teachers can read by default. Statements like "nobody sees your data" are then wrong.

## Plugin page and form

### Character limits
Source: official. Short description up to 270 characters, of which cards show the first 119. Description up to 7000 characters.

### Every statement must match the code
Source: experience. Reviewers compare description, README and code. Remove features that do not exist, name all setup steps and dependencies.

### Screenshots
Source: official. 128 to 480 px wide, real screenshots of the current version, no design mock-ups, no personal data. Browser language settings can leak into form fields (for example date placeholders).

### Form fields for the repository
Source: experience. Repository URL, branch, tag (recommended, so the ZIP is traceable) and issue tracker URL are asked for. The description field at submission may be plain text; rich text is available later under "Edit plugin page".
