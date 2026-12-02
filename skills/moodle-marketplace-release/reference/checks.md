# Check catalogue

Each entry: level, what `scripts/check_plugin.py` looks for, why (see `guidelines.md`), how to fix, known false alarms.
Maintained branches list (as of 2026-12-02): 4.5 LTS (security until 2027-10-04), 5.1 (security until 2027-04-19), 5.2 (until 2027-10-04), 5.3 LTS (until 2029-10-01). Update `MAINTAINED_BRANCHES` in the script together with this list.

The script reads files with text patterns. It skips `vendor/` folders and everything listed in `thirdpartylibs.xml` for code checks, ignores comments, and does not report PHP code inside `tests/` folders in the code checks. Confirm every finding in the file before changing anything. Editor and assistant folders (`.claude`, `.cursor`, `.superpowers`, `.idea`, `.vscode`), `.git` and `node_modules` are not read; the ZIP check reports them if they end up in the package.

When a plugin folder (not a ZIP) is checked, files that `export-ignore` keeps out of the release are checked too. The `--zip` result is the one that counts for the submission.

## VERSION_REQUIRED
- Level: Blocker. `version.php` lacks `component`, `version` or `requires`, or the component has no `type_name` form.
- Why: Moodle cannot install the plugin otherwise.
- Fix: add the field. The folder you work in may have any name (for example the repository name `moodle-block_example`); only the folder inside the ZIP must be the plugin name, see PACKAGE_ROOT.

## VERSION_RECOMMENDED
- Level: Required. `release` or `maturity` is missing.
- Fix: `$plugin->release = '1.0.0';` and `$plugin->maturity = MATURITY_STABLE;` (or `MATURITY_BETA`).

## VERSION_MAINTAINED
- Level: Required. `requires`, `supported` and `incompatible` together exclude every maintained branch.
- Why: new plugins must support at least one maintained Moodle version.
- Fix: lower `requires` to the build of the oldest branch you support; widen `supported`.

## GLOBAL_NAMES
- Level: Blocker. Functions, classes, interfaces, traits, enums, constants or `define()` outside a namespace without the frankenstyle prefix.
- Fix: put code into `classes/` with a namespace, or prefix the name with the component. Developer scripts in `cli/` count too; exclude them from the package if they are not for users.
- Accepted: core constants (`CLI_SCRIPT` etc.), names Moodle itself requires (activity module `modname_` and `xmldb_modname_`, block backup classes, legacy type prefixes such as `auth_plugin_`), and subplugins with their own component.
- Limits: indented declarations (inside `if` blocks) are not seen; an apostrophe in unusual inline markup can hide later code.

## DB_TABLE_PREFIX
- Level: Blocker. A table in `db/install.xml` does not start with the component (activity modules: plugin name).
- Fix: rename the table with an upgrade step.
- Limit: `db/install.xml` of subplugins is not checked.

## PARSE_ERROR
- Level: Required. `db/install.xml` or `thirdpartylibs.xml` is not valid XML.
- Fix: repair the file, ideally with the XMLDB editor.

## SUPERGLOBALS
- Level: Blocker. `$_GET`, `$_POST`, `$_REQUEST`, `$_COOKIE` or `$_FILES` in production code.
- Fix: `required_param()` / `optional_param()` with the right `PARAM_*` type.

## DANGEROUS_CALLS
- Level: Blocker. `eval`, `unserialize`, `call_user_func` or `call_user_func_array` whose first argument is not constant.
- Fix: use JSON, explicit method calls or an allow-list.
- Accepted: literals, `X::class`, and for the `call_user_func` functions an array callback with a literal method name such as `[$this, 'method']` (the object or class may still be a variable; check it).
- False alarms: variables that never contain user data, `unserialize($x, ['allowed_classes' => false])`, ordinary `call_user_func($callback)`, numbers, class constants and concatenated literals. Explain this to the reviewer if you keep the call.

## PAGE_LOGIN
- Level: Recommended. A page script includes `config.php` and prints output without `require_login()`, `require_course_login()`, `require_capability()` or `admin_externalpage_setup()`.
- Fix: add the access check before any output.
- False alarms: public pages by design.
- Limits: a login check anywhere in the file counts; pages whose only output is inline HTML are not detected.

## PRIVACY_PROVIDER
- Level: Blocker. Tables exist but `classes/privacy/provider.php` does not.
- Fix: implement the Privacy API; use `null_provider` only if no personal data is stored.

## PRIVACY_METADATA
- Level: Required. A user-related column (`userid`, `usermodified`, `createdby`, `authorid` and similar) is missing in `add_database_table()`, or a table with such columns is not declared.
- Fix: declare the column with a language string. Often forgotten: `usermodified`.
- Not covered: other columns can hold personal data too (answers, grades, free text); check them by hand and declare them. Field lists built in variables are not checked, declarations inside traits or parent classes look undeclared, and subplugins are not checked.

## LICENSE_FILE
- Level: Required. No `LICENSE`, `LICENCE` or `COPYING` file in the plugin root.
- Fix: add the full GPL v3 text (for example a copy of Moodle's `COPYING.txt`).

## COPYRIGHT_TAG
- Level: Required. A PHP, JS (except built files), Mustache, CSS, SCSS or Behat feature file has no `@copyright`.
- Fix: add the Moodle boilerplate with `@copyright  YEAR Your Name`.
- Note: the guidelines ask for this in every file. Moodle core itself often omits it in Mustache, CSS and Behat files, so expect many findings in older code.

## THIRDPARTY
- Level: Required. A `vendor/` folder that no `thirdpartylibs.xml` location covers, or (without `thirdpartylibs.xml`) nested licence files or a `composer.json` that requires packages other than `php`, `ext-*` and `composer/installers`.
- Fix: list each library with location, name, version and licence.
- Limits: one listed library makes its whole `vendor/` folder count as declared; undeclared minified libraries are not detected.

## LANG_ONLY_EN
- Level: Required. Language folders other than `lang/en`.
- Fix: remove them from the package (for example with `export-ignore`); contribute translations through AMOS after approval.

## LANG_DATA_ONLY
- Level: Required. A language file contains more than `$string['id'] = 'value';` lines and comments.
- Fix: no concatenation, heredoc, nowdoc or logic.

## LANG_UNDEFINED
- Level: Required. A string used in PHP, AMD JavaScript or a Mustache template is not defined. With `--moodle`, core strings are checked too (for example `close, core` does not exist; `closebuttontitle, core` does).
- Why: undefined strings cause developer debugging messages; they often appear only when a template is loaded through AJAX.
- Fix: define the string or use an existing core string.
- Limits: strings with dynamic keys or components and strings of other plugins are not checked.

## CSS_NAMESPACE
- Level: Required. A selector in `styles.css` does not mention the component, a `path-…-pluginname` class or a class starting with the plugin name.
- Fix: prefix selectors, for example `.block_example .title` or `.path-mod-example .title`.
- Skipped: themes. Only `styles.css` is checked.

## SQL_PORTABILITY
- Level: Recommended. Raw `LIMIT`, backticks, `ILIKE`, `GROUP_CONCAT`, `IF(` or `NOW()` in SQL.
- Why: MySQL and PostgreSQL are required; other databases supported by Moodle (SQL Server) break.
- Fix: limitfrom/limitnum parameters, `$DB->sql_like()`, `CASE WHEN`, `time()` as parameter.

## CONFIG_COMPONENT
- Level: Required. `get_config('name')` or `set_config('name', value)` without component, or a setting in `settings.php` not named `component/name`.
- Fix: `get_config('block_example', 'name')`, `set_config('name', value, 'block_example')`, `'block_example/name'`.
- Note: older activity modules use global settings such as `forum_maxbytes`; renaming them needs an upgrade step.
- False alarms: deliberate changes of core settings with `set_config()`.

## DEPENDENCIES
- Level: Recommended. SQL uses tables of a standard activity module or of `logstore_standard` that is not in `$plugin->dependencies`.
- Fix: declare it, for example `$plugin->dependencies = ['mod_forum' => ANY_VERSION];`, and name it in description and README.
- Limits: only table names in SQL strings and `$DB` calls are seen; optional integrations may be intentional.

## PACKAGE_ROOT
- Level: Blocker. The ZIP does not contain exactly one top-level folder named after the plugin, or that folder has no `version.php`.
- Fix: `git archive --prefix=<pluginname>/ ...`.

## PACKAGE_JUNK
- Level: Required. `__MACOSX`, `.DS_Store`, `.git`, CI, editor or AI tool files, or generated `phpunit.xml` in the ZIP.
- Fix: build with `git archive` and `export-ignore` entries in `.gitattributes`.

## Manual checks (not automated)

1. Privacy statements in README, description and language strings match what is stored and what lands in the Moodle logs.
2. Every web service and page checks login, capability and `sesskey` before acting; content is only shown to users who may see it.
3. README and description match the code: features, supported versions, dependencies, setup steps.
4. The plugin does not replicate differentiating Moodle Workplace features (Product Scope Policy).
5. No Moodle trademark problems in name, logo or texts.
