# This file is part of moodle-marketplace-release.
# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for check_plugin.py."""
import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

TESTS = Path(__file__).resolve().parent
SKILL = TESTS.parent / "skills" / "moodle-marketplace-release"
SCRIPT = SKILL / "scripts" / "check_plugin.py"
FIXTURE = TESTS / "fixtures" / "good"
sys.path.insert(0, str(SCRIPT.parent))

import check_plugin as cp  # noqa: E402

HEADER = (
    "<?php\n"
    "// This file is part of Moodle - https://moodle.org/\n"
    "// @copyright 2026 Example Author\n"
    "// @license https://www.gnu.org/copyleft/gpl.html GNU GPL v3 or later\n"
)


def line_with(path, needle):
    """1-based number of the first line containing needle."""
    lines = path.read_text(encoding="utf-8").splitlines()
    return next(number for number, line in enumerate(lines, 1) if needle in line)


class PluginCase(unittest.TestCase):
    """Copies the good fixture into a temporary folder named 'good'."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.dir = self.tmp / "good"
        shutil.copytree(FIXTURE, self.dir)

    def write(self, rel, content):
        path = self.dir / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    def remove(self, rel):
        path = self.dir / rel
        if path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink()

    def replace(self, rel, old, new):
        path = self.dir / rel
        text = path.read_text(encoding="utf-8")
        self.assertIn(old, text)
        path.write_text(text.replace(old, new), encoding="utf-8")

    def findings(self, moodle=None):
        return cp.run_checks(cp.load_plugin(self.dir, moodle))

    def ids(self, moodle=None):
        return sorted({finding.id for finding in self.findings(moodle)})

    def cli(self, *args, cwd=None):
        return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True, cwd=cwd)


class GoodPluginTests(PluginCase):
    def test_good_plugin_has_no_findings(self):
        self.assertEqual(self.findings(), [])

    def test_cli_good_plugin_exits_zero(self):
        result = self.cli(str(self.dir))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Blockers: 0", result.stdout)

    def test_cli_not_a_plugin_exits_two(self):
        result = self.cli(str(self.tmp))
        self.assertEqual(result.returncode, 2)
        self.assertIn("version.php", result.stderr)

    def test_cli_dot_inside_plugin_exits_zero(self):
        result = self.cli(".", cwd=self.dir)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Blockers: 0", result.stdout)

    def test_dot_path_uses_folder_name_as_fallback(self):
        self.replace("version.php", "$plugin->component = 'block_good';\n", "")
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.dir)
        self.assertEqual(cp.load_plugin(Path(".")).name, "good")

    def test_editor_and_assistant_folders_are_not_checked(self):
        for folder in (".claude/skills/x", ".cursor", ".superpowers/sdd", ".idea", ".vscode"):
            self.write(f"{folder}/LICENSE", "MIT\n")
            self.write(f"{folder}/tool.php", "<?php\nfunction helper() {}\n")
        self.assertEqual(self.findings(), [])

    def test_symlinked_plugin_folder_keeps_its_name(self):
        checkout = self.tmp / "checkout"
        self.dir.rename(checkout)
        self.dir.symlink_to(checkout, target_is_directory=True)
        self.assertEqual(self.findings(), [])

    def test_cli_os_error_exits_two(self):
        stderr = io.StringIO()
        with mock.patch.object(cp, "load_plugin", side_effect=PermissionError("denied")):
            with contextlib.redirect_stderr(stderr):
                code = cp.main([str(self.dir)])
        self.assertEqual(code, 2)
        self.assertIn("Error: denied", stderr.getvalue())


class VersionTests(PluginCase):
    def test_missing_requires(self):
        self.replace("version.php", "$plugin->requires = 2024100700;\n", "")
        self.assertEqual(self.ids(), ["VERSION_REQUIRED"])

    def test_clone_folder_may_be_named_like_the_repository(self):
        clone = self.tmp / "moodle-block_good"
        self.dir.rename(clone)
        self.dir = clone
        self.assertEqual(self.findings(), [])

    def test_missing_release(self):
        self.replace("version.php", "$plugin->release = '1.0.0';\n", "")
        self.assertEqual(self.ids(), ["VERSION_RECOMMENDED"])

    def test_no_maintained_branch(self):
        self.replace("version.php", "$plugin->supported = [405, 503];", "$plugin->supported = [401, 404];")
        self.assertEqual(self.ids(), ["VERSION_MAINTAINED"])

    def test_maintained_branches(self):
        source = "$plugin->requires = 2025100600;\n$plugin->incompatible = 503;\n"
        self.assertEqual(cp.maintained_branches(source), [501, 502])

    def test_commented_out_values_are_ignored(self):
        original = (self.dir / "version.php").read_text(encoding="utf-8")
        for comment in (
            "// $plugin->incompatible = 405;",
            "# $plugin->incompatible = 405;",
            "/* $plugin->incompatible = 405; */",
            "/*\n$plugin->incompatible = 405;\n*/",
        ):
            with self.subTest(comment=comment):
                self.write("version.php", original + comment + "\n")
                self.assertEqual(self.findings(), [])

    def test_commented_out_requires_counts_as_missing(self):
        self.replace("version.php", "$plugin->requires = 2024100700;", "// $plugin->requires = 2024100700;")
        self.assertEqual(self.ids(), ["VERSION_REQUIRED"])

    def test_strip_php_comments_keeps_strings_and_line_breaks(self):
        source = (
            "$a = 'http://x # y /* z */'; // gone\n"
            "$b = \"it's // kept \\\" # too\"; # gone\n"
            "/* gone\n it's gone */ $c = 1;\n"
        )
        stripped = cp.strip_php_comments(source)
        self.assertNotIn("gone", stripped)
        self.assertIn("$a = 'http://x # y /* z */';", stripped)
        self.assertIn("$b = \"it's // kept \\\" # too\";", stripped)
        self.assertIn("$c = 1;", stripped)
        self.assertEqual(stripped.count("\n"), source.count("\n"))

    def test_supported_array_syntax(self):
        self.replace("version.php", "[405, 503]", "array(401, 404)")
        self.assertEqual(self.ids(), ["VERSION_MAINTAINED"])
        self.replace("version.php", "array(401, 404)", "array(405, 503)")
        self.assertEqual(self.findings(), [])

    def test_component_without_type_prefix(self):
        original = (self.dir / "version.php").read_text(encoding="utf-8")
        for component in ("good", "_good", "block_", ""):
            with self.subTest(component=component):
                self.write("version.php", original.replace("'block_good'", f"'{component}'"))
                self.assertEqual(
                    [(f.level, f.id) for f in self.findings()], [(cp.BLOCKER, "VERSION_REQUIRED")])

    def test_huge_requires_does_not_crash(self):
        self.replace("version.php", "$plugin->requires = 2024100700;", "$plugin->requires = 1e999;")
        self.assertEqual(self.ids(), ["VERSION_MAINTAINED"])


class NamespaceTests(PluginCase):
    def test_global_function_without_prefix(self):
        self.write("cli/tool.php", HEADER + "function helper() {\n}\n")
        self.assertEqual(self.ids(), ["GLOBAL_NAMES"])

    def test_prefixed_global_function_is_allowed(self):
        self.write("lib.php", HEADER + "function block_good_helper() {\n}\n")
        self.assertEqual(self.ids(), [])

    def test_global_define_without_prefix(self):
        self.write("cli/tool.php", HEADER + "define('CLI_SCRIPT', true);\ndefine('MAX_ITEMS', 5);\n")
        self.assertEqual(self.ids(), ["GLOBAL_NAMES"])
        self.assertEqual(len(self.findings()), 1)

    def test_table_without_prefix(self):
        table = (
            '    <TABLE NAME="goodlog" COMMENT="Log">\n'
            '      <FIELDS>\n'
            '        <FIELD NAME="id" TYPE="int" LENGTH="10" NOTNULL="true" SEQUENCE="true"/>\n'
            '        <FIELD NAME="name" TYPE="char" LENGTH="100" NOTNULL="true" SEQUENCE="false"/>\n'
            '      </FIELDS>\n'
            '    </TABLE>\n'
        )
        self.replace("db/install.xml", "  </TABLES>", table + "  </TABLES>")
        self.assertEqual(self.ids(), ["DB_TABLE_PREFIX"])

    def test_broken_install_xml(self):
        self.write("db/install.xml", "<XMLDB><TABLES>")
        self.assertEqual(self.ids(), ["PARSE_ERROR"])

    def test_cli_blocker_exits_one(self):
        self.write("cli/tool.php", HEADER + "function helper() {\n}\n")
        self.assertEqual(self.cli(str(self.dir)).returncode, 1)


class GlobalNameScanTests(PluginCase):
    def probe(self, source, component="block_good"):
        """(line, name) of each GLOBAL_NAMES finding in a probe file."""
        original = (FIXTURE / "version.php").read_text(encoding="utf-8")
        self.write("version.php", original.replace("'block_good'", f"'{component}'"))
        self.write("probe.php", source)
        findings = cp.check_global_names(cp.load_plugin(self.dir))
        return [(f.line, re.search(r"'(\w+)'", f.message).group(1)) for f in findings if f.file == "probe.php"]

    def test_mod_names_required_by_moodle(self):
        source = (
            "<?php\n"
            "function xmldb_good_upgrade() {}\n"
            "function good_add_instance() {}\n"
            "define('GOOD_MAX', 1);\n"
            "function xmldb_goodx_upgrade() {}\n"
        )
        self.assertEqual(self.probe(source, "mod_good"), [(5, "xmldb_goodx_upgrade")])

    def test_legacy_type_prefixes(self):
        aliases = {
            "auth": "auth_plugin_",
            "gradereport": "grade_report_",
            "message": "message_output_",
            "gradeexport": "grade_export_",
            "gradeimport": "grade_import_",
            "assignsubmission": "assign_submission_",
            "assignfeedback": "assign_feedback_",
            "plagiarism": "plagiarism_plugin_",
            "portfolio": "portfolio_plugin_",
            "profilefield": "profile_field_",
            "datafield": "data_field_",
        }
        for plugintype, prefix in aliases.items():
            with self.subTest(plugintype=plugintype):
                source = (
                    f"<?php\nclass {prefix}good {{}}\nclass {prefix}good_extra {{}}\n"
                    f"define('{prefix.upper()}GOOD_MAX', 1);\nclass {prefix}goodx {{}}\n"
                )
                self.assertEqual(self.probe(source, f"{plugintype}_good"), [(5, f"{prefix}goodx")])

    def test_legacy_prefix_of_another_type_is_flagged(self):
        self.assertEqual(self.probe("<?php\nclass auth_plugin_good {}\n"), [(2, "auth_plugin_good")])

    def test_commented_out_code_is_ignored(self):
        source = (
            "<?php\n"
            "/*\nfunction helper() {}\ndefine('MAX_ITEMS', 5);\n*/\n"
            "// define('MAX_ITEMS', 5);\n"
            "# define('MAX_ITEMS', 5);\n"
            "function real() {}\n"
        )
        self.assertEqual(self.probe(source), [(8, "real")])

    def test_define_method_calls_are_not_constants(self):
        source = (
            "<?php\n"
            "$x->define('a');\n"
            "$x?->define('a');\n"
            "$x\n    -> define('a');\n"
            "Foo::define('a');\n"
            "Foo\\define('a');\n"
            "class block_good_form {\n    public function define($name = 'a') {}\n"
            "    public function & define ('a') {}\n}\n"
        )
        self.assertEqual(self.probe(source), [])

    def test_real_defines_are_found(self):
        source = (
            "<?php\n"
            "define('MAX_A', 1);\n"
            "\\define(\"MAX_B\", 'define(\\'NO\\', 1)');\n"
            "if (!defined('MAX_C')) define (\n    'MAX_C', 1);\n"
        )
        self.assertEqual(self.probe(source), [(2, "MAX_A"), (3, "MAX_B"), (4, "MAX_C")])

    def test_string_bodies_are_not_code(self):
        source = (
            "<?php\n"
            "$string['a'] = 'Choose the\nclass size';\n"
            "$string['b'] = \"Say \\\"hi\\\"\nfunction go()\ndefine('NO', 1)\";\n"
            "function real() {}\n"
        )
        self.assertEqual(self.probe(source), [(7, "real")])

    def test_heredoc_and_nowdoc_bodies_are_not_code(self):
        source = (
            "<?php\n"
            "$a = <<<JS\nfunction go() {}\n// it's /* open\ndefine('NO', 1);\nJS;\n"
            "$b = <<<'TXT'\nclass size isn't known\n    TXT;\n"
            "$c = <<<\"SQL\"\nconst x\n  SQL . 'y';\n"
            "function real() {}\n"
        )
        self.assertEqual(self.probe(source), [(13, "real")])

    def test_namespaced_file_still_defines_global_constants(self):
        for opening in (
            "<?php\nnamespace block_good;\n",
            "<?php namespace block_good;\n\n",
            "<?php\nnamespace block_good\\local {\n",
            "<?php declare(strict_types=1); namespace block_good;\n\n",
        ):
            with self.subTest(opening=opening):
                source = opening + "function helper() {}\ndefine('MAX_ITEMS', 5);\n"
                self.assertEqual(self.probe(source), [(4, "MAX_ITEMS")])

    def test_component_must_be_a_whole_segment(self):
        source = (
            "<?php\n"
            "function block_good() {}\n"
            "function xmldb_block_good_upgrade() {}\n"
            "define('BLOCK_GOOD_MAX', 1);\n"
            "function notblock_goodx() {}\n"
            "function notblock_good() {}\n"
            "function block_goodx() {}\n"
        )
        self.assertEqual(self.probe(source), [(5, "notblock_goodx"), (6, "notblock_good"), (7, "block_goodx")])

    def test_code_keeps_line_numbers_and_is_cached(self):
        self.write("probe.php", "<?php\n/* a\nb */\n$x = '// kept'; // gone\n")
        plugin = cp.load_plugin(self.dir)
        code = plugin.code("probe.php")
        self.assertEqual(code.count("\n"), 4)
        self.assertIn("$x = '// kept';", code)
        self.assertNotIn("gone", code)
        self.assertIs(plugin.code("probe.php"), code)

    def test_table_line_number_points_at_the_table(self):
        self.replace(
            "db/install.xml", '<FIELD NAME="courseid"', '<FIELD NAME="goodlog"')
        self.replace(
            "db/install.xml", "  </TABLES>",
            '    <TABLE NAME="goodlog" COMMENT="Log">\n    </TABLE>\n  </TABLES>')
        text = (self.dir / "db/install.xml").read_text(encoding="utf-8")
        expected = text.splitlines().index('    <TABLE NAME="goodlog" COMMENT="Log">') + 1
        self.assertEqual([(f.id, f.line) for f in self.findings()], [("DB_TABLE_PREFIX", expected)])

    def test_block_backup_classes(self):
        source = (
            "<?php\n"
            "class backup_good_block_task {}\n"
            "class restore_good_block_decode_content {}\n"
            "class backup_goodx_block_task {}\n"
        )
        self.assertEqual(self.probe(source), [(4, "backup_goodx_block_task")])
        self.assertEqual(
            self.probe("<?php\nclass backup_good_block_task {}\n", "local_good"),
            [(2, "backup_good_block_task")])


class SubpluginTests(PluginCase):
    def subplugin(self, folder, component):
        self.write(f"{folder}/version.php", HEADER + f"$plugin->component = '{component}';\n")

    def global_names(self):
        findings = cp.check_global_names(cp.load_plugin(self.dir))
        return sorted((f.file, f.line, f.message) for f in findings)

    def test_files_are_checked_against_the_nearest_component(self):
        self.subplugin("type/alpha", "goodtype_alpha")
        self.write("type/alpha/lib.php", (
            "<?php\n"
            "function goodtype_alpha_helper() {}\n"
            "define('GOODTYPE_ALPHA_MAX', 1);\n"
            "function block_good_helper() {}\n"
        ))
        self.write("type/alpha/classes/deep.php", "<?php\ndefine('MAX_ITEMS', 5);\n")
        self.write("type/outside.php", "<?php\nfunction goodtype_alpha_outside() {}\n")
        self.assertEqual(self.global_names(), [
            ("type/alpha/classes/deep.php", 2, "Global constant 'MAX_ITEMS' has no 'GOODTYPE_ALPHA' prefix."),
            ("type/alpha/lib.php", 4, "Global function 'block_good_helper' has no 'goodtype_alpha' prefix."),
            ("type/outside.php", 2, "Global function 'goodtype_alpha_outside' has no 'block_good' prefix."),
        ])

    def test_type_rules_apply_to_the_subplugin(self):
        self.subplugin("type/alpha", "assignsubmission_alpha")
        self.write("type/alpha/locallib.php", "<?php\nclass assign_submission_alpha {}\n")
        self.assertEqual(self.global_names(), [])

    def test_version_php_without_component_is_not_a_subplugin(self):
        self.write("type/alpha/version.php", HEADER + "// $plugin->component = 'goodtype_alpha';\n")
        self.write("type/alpha/lib.php", "<?php\nfunction block_good_helper() {}\n")
        self.assertEqual(self.global_names(), [])


class SecurityTests(PluginCase):
    PAGE = HEADER + "require(__DIR__ . '/../../config.php');\n"

    def probe(self, source, rel="probe.php"):
        """(id, line) of each security finding in a probe file."""
        self.write(rel, source)
        findings = cp.check_security(cp.load_plugin(self.dir))
        return sorted((f.id, f.line) for f in findings if f.file == rel)

    def test_superglobal(self):
        self.write("classes/local/input.php", HEADER + (
            "namespace block_good\\local;\n\n"
            "class input {\n"
            "    public static function id() {\n"
            "        return $_GET['id'];\n"
            "    }\n"
            "}\n"
        ))
        self.assertEqual(self.ids(), ["SUPERGLOBALS"])

    def test_unserialize_with_variable(self):
        self.write("classes/local/store.php", HEADER + (
            "namespace block_good\\local;\n\n"
            "class store {\n"
            "    public static function load($data) {\n"
            "        return unserialize($data);\n"
            "    }\n"
            "}\n"
        ))
        self.assertEqual(self.ids(), ["DANGEROUS_CALLS"])

    def test_page_without_login(self):
        self.write("view.php", HEADER + (
            "require(__DIR__ . '/../../config.php');\n"
            "$PAGE->set_url('/blocks/good/view.php');\n"
            "echo $OUTPUT->header();\n"
            "echo $OUTPUT->footer();\n"
        ))
        self.assertEqual(self.ids(), ["PAGE_LOGIN"])

    def test_page_with_login(self):
        self.write("view.php", HEADER + (
            "require(__DIR__ . '/../../config.php');\n"
            "require_login();\n"
            "echo $OUTPUT->header();\n"
        ))
        self.assertEqual(self.ids(), [])

    def test_every_superglobal_is_found(self):
        source = (
            "<?php\n"
            "$a = $_GET['a'];\n"
            "$b = $_POST['b'];\n"
            "$c = $_REQUEST['c'];\n"
            "$d = $_COOKIE['d'];\n"
            "$e = $_FILES['e'];\n"
            "$f = $_SERVER['f'] . $_GETTER . self::$_FILES;\n"
        )
        self.assertEqual(self.probe(source), [("SUPERGLOBALS", line) for line in range(2, 7)])

    def test_interpolated_superglobals_are_found(self):
        source = (
            "<?php\n"
            "$a = \"id=$_GET[id]\";\n"
            "$b = \"id={$_POST['id']}\";\n"
            "$c = <<<SQL\n"
            "id = {$_REQUEST['id']}\n"
            "SQL;\n"
            "$d = \"\\\\$_COOKIE[id]\";\n"
        )
        self.assertEqual(self.probe(source), [("SUPERGLOBALS", line) for line in (2, 3, 5, 7)])

    def test_superglobals_in_comments_and_literal_text_are_ignored(self):
        source = (
            "<?php\n"
            "// $a = $_GET['a'];\n"
            "/* $b = $_POST['b']; */\n"
            "# $c = $_REQUEST['c'];\n"
            "$d = 'Never read $_GET directly';\n"
            "$e = \"Never read \\$_POST directly\";\n"
            "$f = <<<'TXT'\n$_COOKIE\nTXT;\n"
            "$g = <<<TXT\n\\$_FILES\nTXT;\n"
        )
        self.assertEqual(self.probe(source), [])

    def test_every_dangerous_call_is_found(self):
        source = (
            "<?php\n"
            "eval($code);\n"
            "$a = unserialize ($data);\n"
            "call_user_func($callback);\n"
            "call_user_func_array(\n    $callback, []);\n"
            "$b = \\unserialize($data);\n"
        )
        self.assertEqual(self.probe(source), [("DANGEROUS_CALLS", line) for line in (2, 3, 4, 5, 7)])

    def test_constant_arguments_are_allowed(self):
        source = (
            "<?php\n"
            "$a = unserialize('a:0:{}');\n"
            "call_user_func('time');\n"
            "call_user_func_array([self::class, 'run'], $args);\n"
        )
        self.assertEqual(self.probe(source), [])

    def test_methods_and_declarations_are_not_dangerous_calls(self):
        source = (
            "<?php\n"
            "$x->unserialize($y);\n"
            "$x?->unserialize($y);\n"
            "$x\n    -> unserialize($y);\n"
            "Foo::eval($y);\n"
            "Foo\\unserialize($y);\n"
            "$eval($y);\n"
            "my_unserialize($y);\n"
            "class block_good_store {\n"
            "    public function unserialize($data) {}\n"
            "    public function & call_user_func($x) {}\n"
            "}\n"
        )
        self.assertEqual(self.probe(source), [])

    def test_dangerous_calls_in_comments_and_strings_are_ignored(self):
        source = (
            "<?php\n"
            "// eval($code);\n"
            "/*\nunserialize($data);\n*/\n"
            "# call_user_func($x);\n"
            "$a = 'eval($code)';\n"
            "$b = \"unserialize($data)\";\n"
            "$c = <<<JS\neval($d);\nJS;\n"
        )
        self.assertEqual(self.probe(source), [])

    def test_tests_folder_is_not_checked(self):
        self.write("tests/probe_test.php", HEADER + "$a = $_GET['a'];\nunserialize($a);\n")
        self.assertEqual(self.findings(), [])
        self.assertNotIn("tests/probe_test.php", cp.code_files(cp.load_plugin(self.dir)))

    def test_access_checks_are_accepted(self):
        for call in (
            "require_login($course);",
            "require_course_login($course);",
            "require_capability('block/good:view', $context);",
            "admin_externalpage_setup('block_good');",
            "require_admin();",
        ):
            with self.subTest(call=call):
                self.assertEqual(self.probe(self.PAGE + call + "\necho 'x';\n"), [])

    def test_commented_or_quoted_access_check_does_not_count(self):
        for text in ("// require_login();", "/* require_login(); */", "$a = 'require_login()';"):
            with self.subTest(text=text):
                self.assertEqual(self.probe(self.PAGE + text + "\necho 'x';\n"), [("PAGE_LOGIN", 1)])

    def test_commented_or_quoted_include_and_output_make_no_page(self):
        for source in (
            "<?php\n// require('../../config.php');\necho 'x';\n",
            "<?php\n$a = \"require('../../config.php');\";\necho 'x';\n",
            self.PAGE + "// echo $OUTPUT->header();\n",
            self.PAGE + "$a = 'echo';\n",
        ):
            with self.subTest(source=source):
                self.assertEqual(self.probe(source), [])

    def test_cli_scripts_and_class_files_are_not_pages(self):
        source = "<?php\ndefine('CLI_SCRIPT', true);\nrequire(__DIR__ . '/../../config.php');\necho 'x';\n"
        self.assertEqual(self.probe(source), [])
        self.assertEqual(self.probe(self.PAGE + "echo 'x';\n", "classes/local/page.php"), [])

    def assert_dangerous(self, *statements):
        for statement in statements:
            with self.subTest(statement=statement):
                self.assertEqual(self.probe(f"<?php\n{statement}\n"), [("DANGEROUS_CALLS", 2)])

    def assert_harmless(self, *statements):
        for statement in statements:
            with self.subTest(statement=statement):
                self.assertEqual(self.probe(f"<?php\n{statement}\n"), [])

    def test_every_non_constant_argument_is_reported(self):
        self.assert_dangerous(
            "unserialize(base64_decode($x));",
            "unserialize((string)$x);",
            "unserialize(base64_decode($this->config), ['allowed_classes' => false]);",
            "unserialize(get_data());",
            "unserialize(SOME_DATA);",
            'eval("return $x;");',
            'eval("return {$x};");',
            "eval('return ' . $x . ';');",
            "eval(\"a\\\\$x\");",
            "call_user_func(CLS::$m);",
            "call_user_func($o::class . '::run');",
            "call_user_func(['a'] + $x);",
            "call_user_func([$this, $method]);",
            "call_user_func([$this, \"run_$x\"]);",
            "call_user_func([$this, 'run', $x]);",
            "call_user_func_array(array($o, $method), []);",
            "call_user_func(...$args);",
            "unserialize([$this, 'm']);",
            "eval(array($o, 'm'));",
        )

    def test_constant_forms_are_accepted(self):
        self.assert_harmless(
            "eval('return 1;');",
            'eval("return 1;");',
            'eval("echo \\$x;");',
            "unserialize( 'a:1:{i:0;s:3:\"),(\";}' , $options);",
            "call_user_func(Foo::class);",
            "call_user_func(['\\\\Foo', 'bar'], $x);",
            "call_user_func([$this, 'm'], $x);",
            "call_user_func(array($o, 'm'));",
            "call_user_func([Foo::class, 'm']);",
            "call_user_func_array([$this->items[0], 'm',], [$a, $b]);",
            "call_user_func_array(array(self::class, \"m\"), $args);",
            "unserialize(['a', 'b' => \\core\\thing::class, array('c')]);",
            "unserialize([['a' => 'b'], 'c' => ['d' => 'e']]);",
            "call_user_func(\n    [\n        $this,\n        'm',\n    ],\n    $x\n);",
        )

    def test_function_names_are_case_insensitive(self):
        self.assert_dangerous("EVAL($x);", "Unserialize($x);", "Call_User_Func($x);")
        self.assert_harmless("$x->EVAL($y);", "class block_good_a { public FUNCTION Unserialize($y) {} }")
        self.assertEqual(self.probe(self.PAGE + "Require_Login();\necho 'x';\n"), [])
        self.assertEqual(self.probe(self.PAGE + "ECHO 'x';\n"), [("PAGE_LOGIN", 1)])

    def test_tests_folders_at_any_depth_are_not_code(self):
        for rel in ("type/alpha/tests/probe_test.php", "classes/tests/fixtures/deep.php"):
            self.write(rel, "<?php\n$a = $_GET['a'];\n")
        self.write("classes/tests.php", "<?php\n")
        files = cp.code_files(cp.load_plugin(self.dir))
        self.assertNotIn("type/alpha/tests/probe_test.php", files)
        self.assertNotIn("classes/tests/fixtures/deep.php", files)
        self.assertIn("classes/tests.php", files)
        self.assertEqual(cp.check_security(cp.load_plugin(self.dir)), [])

    def test_inline_html_does_not_hide_later_code(self):
        for html in ("<p>Don't</p>", '<p>5" wide</p>', "<p>/* open</p>", "<p><<<EOT</p>"):
            for source, line in (
                (f"{html}\n<?php\n$a = $_GET['a'];\n", 3),
                (f"<?php\n$x = 1;\n?>\n{html}\n<?php\n$a = $_GET['a'];\n", 6),
            ):
                with self.subTest(source=source):
                    self.assertEqual(self.probe(source), [("SUPERGLOBALS", line)])

    def test_inline_html_comment_markers_do_not_swallow_php(self):
        source = '<a href="//x"><?php echo $_GET[\'a\']; ?></a>\n# <?= $_POST[\'b\'] ?>\n'
        self.assertEqual(self.probe(source), [("SUPERGLOBALS", 1), ("SUPERGLOBALS", 2)])

    def test_inline_html_is_not_php_code(self):
        source = (
            "<?php\n$x = 1; // done ?>\n"
            "<script>\n"
            "var a = eval($b); var c = '$_GET';\n"
            "</script> $_POST\n"
            "<?php\n$a = '?>';\n$b = $_COOKIE['b']; /* ?> */ eval($b);\n"
        )
        self.assertEqual(self.probe(source), [("DANGEROUS_CALLS", 8), ("SUPERGLOBALS", 8)])
        self.assertIn("<p>// not a # comment</p>", cp.strip_php_comments("<?php ?>\n<p>// not a # comment</p>\n"))

    def test_config_include_with_include_counts_as_page(self):
        for include in (
            "include('../../config.php');",
            "include_once __DIR__ . '/../../config.php';",
            'require_once("$CFG->dirroot/config.php");',
            "REQUIRE 'config.php';",
            'require("config.php");',
        ):
            with self.subTest(include=include):
                self.assertEqual(self.probe(f"<?php\n{include}\necho 'x';\n"), [("PAGE_LOGIN", 1)])

    def test_print_and_short_echo_count_as_output(self):
        for output in ("print 'x';\n", "print('x');\n", "?>\n<p><?= $title ?></p>\n"):
            with self.subTest(output=output):
                self.assertEqual(self.probe(self.PAGE + output), [("PAGE_LOGIN", 1)])
        for other in ("print_object($x);\n", "$print = 1;\n", "$pdf->print();\n", "$a = '<?= 1 ?>';\n"):
            with self.subTest(other=other):
                self.assertEqual(self.probe(self.PAGE + other), [])

    def test_other_config_file_names_are_no_page(self):
        for include in (
            "require_once(__DIR__ . '/lib_config.php');",
            "require('myconfig.php');",
            "require($dir . 'config.php.dist');",
        ):
            with self.subTest(include=include):
                self.assertEqual(self.probe(f"<?php\n{include}\necho 'x';\n"), [])


TABLE_TEMPLATE = (
    '    <TABLE NAME="{name}" COMMENT="Test">\n'
    '      <FIELDS>\n'
    '        <FIELD NAME="id" TYPE="int" LENGTH="10" NOTNULL="true" SEQUENCE="true"/>\n'
    '        <FIELD NAME="{column}" TYPE="int" LENGTH="10" NOTNULL="true" SEQUENCE="false"/>\n'
    '      </FIELDS>\n'
    '    </TABLE>\n'
)


class PrivacyTests(PluginCase):
    PROVIDER = "classes/privacy/provider.php"

    def add_table(self, name, column):
        self.replace("db/install.xml", "  </TABLES>", TABLE_TEMPLATE.format(name=name, column=column) + "  </TABLES>")

    def write_provider(self, body):
        self.write(
            self.PROVIDER,
            HEADER + "namespace block_good\\privacy;\n"
            "class provider {\n"
            "    public static function get_metadata($collection) {\n"
            + body +
            "        return $collection;\n"
            "    }\n"
            "}\n",
        )

    def privacy(self):
        return [(f.id, f.message) for f in self.findings()]

    def test_missing_provider(self):
        self.remove("classes/privacy/provider.php")
        self.assertEqual(self.ids(), ["PRIVACY_PROVIDER"])
        self.assertEqual(self.findings()[0].level, cp.BLOCKER)

    def test_no_provider_needed_without_tables(self):
        self.remove("classes/privacy/provider.php")
        self.remove("db/install.xml")
        self.assertEqual(self.ids(), [])

    def test_missing_column_in_metadata(self):
        self.replace(
            "db/install.xml",
            '        <FIELD NAME="timecreated"',
            '        <FIELD NAME="usermodified" TYPE="int" LENGTH="10" NOTNULL="true" SEQUENCE="false"/>\n'
            '        <FIELD NAME="timecreated"',
        )
        self.assertEqual(self.ids(), ["PRIVACY_METADATA"])
        self.assertIn("usermodified", self.findings()[0].message)

    def test_undeclared_personal_table(self):
        self.add_table("block_good_log", "userid")
        self.assertEqual(self.ids(), ["PRIVACY_METADATA"])

    def test_undeclared_table_without_personal_data(self):
        self.add_table("block_good_cache", "timecreated")
        self.assertEqual(self.ids(), [])

    def add_column(self, column):
        self.replace(
            "db/install.xml",
            '        <FIELD NAME="timecreated"',
            f'        <FIELD NAME="{column}" TYPE="int" LENGTH="10" NOTNULL="true" SEQUENCE="false"/>\n'
            '        <FIELD NAME="timecreated"',
        )

    def test_user_related_columns_are_reported(self):
        for column in (
            "user_id", "UserId", "relateduserid", "useridfrom", "useridto", "user", "usermodified",
            "usercreated", "author", "authorid", "student_id", "teacherid", "grader", "approved_by", "createdby",
            "modifiedby", "updatedby", "gradedby", "gradeoverby", "approvedby",
        ):
            with self.subTest(column=column):
                shutil.rmtree(self.dir)
                shutil.copytree(FIXTURE, self.dir)
                self.add_column(column)
                self.add_table("block_good_log", column)
                findings = self.findings()
                self.assertEqual(
                    [(f.id, f.level) for f in findings], [("PRIVACY_METADATA", cp.REQUIRED)] * 2)
                self.assertEqual(sum(column in f.message for f in findings), 2)

    def test_other_columns_are_not_reported(self):
        for column in (
            "showuserpicture", "instructauthors", "instructauthorsformat", "userlimit", "ltiuserkey", "standby",
            "groupby", "sortorder",
        ):
            with self.subTest(column=column):
                shutil.rmtree(self.dir)
                shutil.copytree(FIXTURE, self.dir)
                self.add_column(column)
                self.add_table("block_good_log", column)
                self.assertEqual(self.findings(), [])

    def test_only_user_related_columns_are_listed(self):
        self.add_column("createdby")
        self.add_column("sortorder")
        self.replace(self.PROVIDER, "'courseid' =>", "'other' =>")
        findings = self.findings()
        self.assertEqual([f.id for f in findings], ["PRIVACY_METADATA"])
        self.assertTrue(findings[0].message.endswith("metadata: createdby."), findings[0].message)

    def test_undeclared_table_points_at_get_metadata(self):
        self.add_table("block_good_log", "userid")
        self.replace(self.PROVIDER, "class provider", "// function get_metadata()\nclass provider")
        expected = line_with(self.dir / self.PROVIDER, "public static function get_metadata(")
        self.assertEqual([f.line for f in self.findings()], [expected])

    def test_undeclared_table_without_get_metadata_points_at_line_one(self):
        self.add_table("block_good_log", "userid")
        self.write(self.PROVIDER, HEADER + "namespace block_good\\privacy;\nclass provider {\n}\n")
        self.assertEqual(
            [f.line for f in self.findings() if "block_good_log" in f.message], [1])

    def test_commented_out_declarations_do_not_count(self):
        call = "$collection->add_database_table('block_good_items', ['userid' => 'a'], 'b');"
        for body in (f"        // {call}\n", f"        /*\n        {call}\n        */\n"):
            with self.subTest(body=body):
                self.write_provider(body)
                findings = self.privacy()
                self.assertEqual([i for i, _ in findings], ["PRIVACY_METADATA"])
                self.assertIn("is not declared", findings[0][1])

    def test_commented_out_column_counts_as_missing(self):
        self.replace(self.PROVIDER, "'userid' =>", "// 'userid' =>")
        findings = self.findings()
        self.assertEqual([f.id for f in findings], ["PRIVACY_METADATA"])
        self.assertTrue(findings[0].message.endswith("metadata: userid."), findings[0].message)
        self.assertEqual(findings[0].line, line_with(self.dir / self.PROVIDER, "add_database_table("))

    def test_long_array_syntax_is_read(self):
        self.write_provider(
            "        $collection->add_database_table('block_good_items', array(\n"
            "            'userid' => 'a',\n"
            "            'courseid' => 'b',\n"
            "            'timecreated' => 'c',\n"
            "        ), 'd');\n"
        )
        self.assertEqual(self.privacy(), [])
        self.replace(self.PROVIDER, "            'userid' => 'a',\n", "")
        findings = self.privacy()
        self.assertEqual([i for i, _ in findings], ["PRIVACY_METADATA"])
        self.assertTrue(findings[0][1].endswith("metadata: userid."), findings[0][1])

    def test_field_list_in_variable_reports_no_columns(self):
        self.write_provider(
            "        $fields = ['userid' => 'a'];\n"
            "        $collection->add_database_table('block_good_items', $fields, 'd');\n"
        )
        self.assertEqual(self.privacy(), [])

    def test_partly_dynamic_field_list_reports_no_columns(self):
        for fields in (
            "array_merge(['courseid' => 'a'], $more)",
            "['courseid' => 'a'] + $more",
            "['courseid' => 'a', ...$more]",
            "['courseid' => 'a', $column => 'b']",
            "['courseid' => 'a', self::COLUMN => 'b']",
            "self::fields()",
        ):
            with self.subTest(fields=fields):
                self.write_provider(f"        $collection->add_database_table('block_good_items', {fields}, 'd');\n")
                self.assertEqual(self.privacy(), [])

    def test_brackets_inside_values_do_not_end_the_field_list(self):
        self.write_provider(
            "        $collection->add_database_table('block_good_items', [\n"
            "            'courseid' => $strings['courseid'],\n"
            "            'timecreated' => 'privacy:[timecreated]',\n"
            "            'userid' => 'c',\n"
            "        ], 'd');\n"
        )
        self.assertEqual(self.privacy(), [])

    def test_dynamic_table_name_covers_only_tables_named_in_provider(self):
        self.add_table("block_good_log", "userid")
        self.add_table("block_good_extra", "userid")
        self.replace(
            self.PROVIDER,
            "        return $collection;",
            "        foreach (['block_good_log'] as $table) {\n"
            "            $collection->add_database_table($table, ['userid' => 'a'], 'd');\n"
            "        }\n"
            "        return $collection;",
        )
        findings = self.privacy()
        self.assertEqual([i for i, _ in findings], ["PRIVACY_METADATA"])
        self.assertIn("block_good_extra", findings[0][1])


def thirdparty_xml(*locations):
    libraries = "".join(
        f"  <library>\n    <location>{location}</location>\n    <name>Acme</name>\n"
        "    <license>MIT</license>\n  </library>\n"
        for location in locations
    )
    return f'<?xml version="1.0"?>\n<libraries>\n{libraries}</libraries>\n'


class LicenceTests(PluginCase):
    def test_missing_licence_file(self):
        self.remove("COPYING.txt")
        self.assertEqual(self.ids(), ["LICENSE_FILE"])

    def test_accepted_licence_file_names(self):
        self.remove("COPYING.txt")
        for name in ("LICENSE", "LICENCE.md", "license.txt", "COPYING"):
            with self.subTest(name=name):
                self.write(name, "GPL\n")
                self.assertEqual(self.ids(), [])
                self.remove(name)

    def test_code_file_named_license_is_not_a_licence_file(self):
        self.remove("COPYING.txt")
        self.write("license.php", HEADER)
        self.assertEqual(self.ids(), ["LICENSE_FILE"])

    def test_code_file_named_license_is_not_third_party_code(self):
        self.write("lang/en/license.php", HEADER)
        self.assertEqual(self.ids(), [])

    def test_missing_copyright(self):
        self.write("styles.css", ".block_good .block_good_x {\n    color: red;\n}\n")
        self.assertEqual(self.ids(), ["COPYRIGHT_TAG"])

    def test_copyright_is_required_for_each_file_type(self):
        for rel in ("a.js", "a.mustache", "a.scss", "tests/behat/a.feature", "tests/a_test.php"):
            with self.subTest(rel=rel):
                self.write(rel, "\n")
                self.assertEqual([(f.id, f.file) for f in self.findings()], [("COPYRIGHT_TAG", rel)])
                self.remove(rel)

    def test_built_javascript_is_ignored(self):
        self.write("amd/build/main.min.js", "define([], function() {});\n")
        self.write("amd/build/main.js", "define([], function() {});\n")
        self.write("js/widget.min.js", "define([], function() {});\n")
        self.assertEqual(self.ids(), [])

    def test_built_javascript_of_a_subplugin_is_ignored(self):
        self.write("addon/one/amd/build/main.js", "define([], function() {});\n")
        self.assertEqual(self.ids(), [])

    def test_vendor_code_without_thirdpartylibs(self):
        self.write("vendor/acme/LICENSE", "MIT\n")
        self.write("vendor/acme/README.txt", "Acme\n")
        self.assertEqual(self.ids(), ["THIRDPARTY"])

    def test_nested_vendor_code_without_thirdpartylibs(self):
        self.write("classes/vendor/acme/README.txt", "Acme\n")
        self.assertEqual(self.ids(), ["THIRDPARTY"])

    def test_library_with_own_licence_without_thirdpartylibs(self):
        self.write("lib/acme/LICENSE.txt", "MIT\n")
        self.assertEqual(self.ids(), ["THIRDPARTY"])

    def test_composer_requirements_without_thirdpartylibs(self):
        self.write("composer.json", '{"require": {"acme/lib": "^1.0"}}\n')
        self.assertEqual([(f.id, f.file) for f in self.findings()], [("THIRDPARTY", "composer.json")])

    def thirdparty(self):
        return [f.file for f in self.findings() if f.id == "THIRDPARTY"]

    def test_composer_platform_requirements_are_not_third_party_code(self):
        self.write("composer.json", json.dumps({
            "require": {"php": ">=8.1", "ext-json": "*", "lib-curl": "*", "composer/installers": "^2"},
        }))
        self.assertEqual(self.findings(), [])

    def test_composer_library_next_to_platform_requirements(self):
        self.write("composer.json", json.dumps({"require": {"php": ">=8.1", "acme/lib": "^1.0"}}))
        self.assertEqual(self.thirdparty(), ["composer.json"])

    def test_composer_development_requirements_are_ignored(self):
        self.write("composer.json", json.dumps({"require-dev": {"acme/lib": "^1.0"}}))
        self.assertEqual(self.findings(), [])

    def test_composer_with_byte_order_mark(self):
        self.write("composer.json", "\ufeff" + json.dumps({"require": {"acme/lib": "^1.0"}}))
        self.assertEqual(self.thirdparty(), ["composer.json"])

    def test_unusable_composer_json_is_ignored(self):
        for content in (
            '{"require": ', "", "[]", '"require"', "null", '{"require": []}', '{"require": "acme/lib"}',
            "[" * 100000,
        ):
            with self.subTest(content=content[:30]):
                self.write("composer.json", content)
                self.assertEqual(self.findings(), [])

    def test_licence_of_a_subplugin_is_not_third_party_code(self):
        self.write("addon/one/version.php", HEADER + "$plugin->component = 'goodaddon_one';\n")
        self.write("addon/one/LICENSE", "GPL\n")
        self.assertEqual(self.findings(), [])

    def test_unlisted_vendor_folder_with_thirdpartylibs(self):
        self.write("thirdpartylibs.xml", thirdparty_xml("extlib"))
        self.write("vendor/acme/README.txt", "Acme\n")
        self.write("classes/local/vendor/other/README.txt", "Other\n")
        self.assertEqual(self.thirdparty(), ["classes/local/vendor", "vendor"])

    def test_composer_own_files_next_to_a_listed_library(self):
        self.write("thirdpartylibs.xml", thirdparty_xml("vendor/acme"))
        self.write("vendor/acme/README.txt", "Acme\n")
        self.write("vendor/autoload.php", "<?php\n")
        self.write("vendor/composer/LICENSE", "MIT\n")
        self.write("vendor/composer/installed.php", "<?php\n")
        self.assertEqual(self.findings(), [])

    def test_vendor_folder_covered_by_a_location(self):
        for location in ("classes/vendor", "classes", "classes/vendor/acme*", "*/vendor"):
            with self.subTest(location=location):
                self.write("thirdpartylibs.xml", thirdparty_xml(location))
                self.write("classes/vendor/acme/README.txt", "Acme\n")
                self.assertEqual(self.findings(), [])

    def test_root_location_does_not_cover_a_nested_vendor_folder(self):
        self.write("thirdpartylibs.xml", thirdparty_xml("vendor"))
        self.write("classes/vendor/acme/README.txt", "Acme\n")
        self.assertEqual(self.thirdparty(), ["classes/vendor"])

    def test_vendor_code_with_thirdpartylibs(self):
        self.write("vendor/acme/LICENSE", "MIT\n")
        self.write("thirdpartylibs.xml", thirdparty_xml("vendor/acme"))
        self.assertEqual(self.ids(), [])

    def test_vendor_code_declared_by_a_subplugin(self):
        self.write("addon/one/version.php", HEADER + "$plugin->component = 'goodaddon_one';\n")
        self.write("addon/one/vendor/acme/LICENSE", "MIT\n")
        self.write("addon/one/thirdpartylibs.xml", thirdparty_xml("vendor/acme"))
        self.assertEqual(self.ids(), [])

    def test_broken_thirdpartylibs(self):
        self.write("thirdpartylibs.xml", "<libraries><library>")
        self.assertEqual(self.ids(), ["PARSE_ERROR"])


class ThirdPartyCodeTests(PluginCase):
    """Bundled code raises no finding meant for the plugin author."""

    # No @copyright, a global class, a superglobal, a dangerous call and a page without access check.
    CODE = (
        "<?php\n"
        "require(__DIR__ . '/config.php');\n"
        "class AcmeThing {}\n"
        "$value = $_GET['x'];\n"
        "eval($value);\n"
        "echo $value;\n"
    )
    ALL_IDS = ["COPYRIGHT_TAG", "DANGEROUS_CALLS", "GLOBAL_NAMES", "PAGE_LOGIN", "SUPERGLOBALS"]

    def assert_skipped(self, rel, *locations):
        if locations:
            self.write("thirdpartylibs.xml", thirdparty_xml(*locations))
        self.write(rel, self.CODE)
        self.assertEqual(self.findings(), [])

    def test_same_code_elsewhere_is_reported(self):
        self.write("thirdpartylibs.xml", thirdparty_xml("extlib/acme"))
        for rel in ("extlib/own/thing.php", "extlib/acme2/thing.php", "vendors/thing.php", "vendor.php"):
            with self.subTest(rel=rel):
                self.write(rel, self.CODE)
                self.assertEqual(self.ids(), self.ALL_IDS)
                self.remove(rel)

    def test_declared_folder(self):
        self.assert_skipped("extlib/acme/src/thing.php", "extlib/acme")

    def test_declared_file(self):
        self.assert_skipped("extlib/thing.php", "extlib/thing.php")

    def test_declared_location_spellings(self):
        self.assert_skipped("extlib/acme/thing.php", "\n      ./extlib/acme/\n    ")

    def test_declared_wildcard(self):
        self.assert_skipped("extlib/mimetex.php", "extlib/mimetex.*")

    def test_wildcard_does_not_cross_folders(self):
        self.write("thirdpartylibs.xml", thirdparty_xml("extlib/*.php"))
        self.write("extlib/own/thing.php", self.CODE)
        self.assertEqual(self.ids(), self.ALL_IDS)

    def test_declared_by_a_subplugin(self):
        self.write("addon/one/version.php", HEADER + "$plugin->component = 'goodaddon_one';\n")
        self.write("addon/one/thirdpartylibs.xml", thirdparty_xml("extlib"))
        self.assert_skipped("addon/one/extlib/thing.php")

    def test_vendor_folder_at_any_depth(self):
        for folder in ("vendor", "classes/local/vendor"):
            rel = f"{folder}/acme/thing.php"
            with self.subTest(rel=rel):
                self.assert_skipped(rel, folder)
                self.remove(rel)

    def test_undeclared_vendor_code_only_reports_thirdparty(self):
        self.write("vendor/acme/thing.php", self.CODE)
        self.assertEqual(self.ids(), ["THIRDPARTY"])


class LangTests(PluginCase):
    LANG = "lang/en/block_good.php"

    def moodle_dir(self, layout="lang"):
        base = self.tmp / "moodle"
        lang = base / ("public/lang/en" if layout == "public" else "lang/en")
        lang.mkdir(parents=True)
        (lang / "moodle.php").write_text(
            "<?php\n$string['closebuttontitle'] = 'Close';\n// $string['gone'] = 'Gone';\n", encoding="utf-8")
        (lang / "grades.php").write_text("<?php\n$string['grade'] = 'Grade';\n", encoding="utf-8")
        return base

    def append(self, rel, content):
        path = self.dir / rel
        path.write_text(path.read_text(encoding="utf-8") + content, encoding="utf-8")

    def reported(self, moodle=None):
        return [(f.id, f.file, f.line) for f in self.findings(moodle)]

    def undefined(self, moodle=None):
        return sorted(
            (f.file, f.line, f.message.split("'")[1], f.message.split("'")[3])
            for f in self.findings(moodle) if f.id == "LANG_UNDEFINED")

    def test_other_language_folder(self):
        self.write("lang/de/block_good.php", HEADER + "$string['pluginname'] = 'Guter Block';\n")
        self.assertEqual(self.ids(), ["LANG_ONLY_EN"])

    def test_concatenation_in_language_file(self):
        self.append(self.LANG, "$string['extra'] = 'a' . 'b';\n")
        line = line_with(self.dir / self.LANG, "'extra'")
        self.assertEqual(self.reported(), [("LANG_DATA_ONLY", self.LANG, line)])

    def test_other_code_in_language_file(self):
        original = (self.dir / self.LANG).read_text(encoding="utf-8")
        for code in (
            "$string['extra'] = 'a' . PHP_EOL;",
            "$string['extra'] = <<<EOT\nText\nEOT;",
            "$string['extra'] = $string['limit'];",
            "$string['extra'] = get_config('block_good', 'limit');",
            "$other = 'a';",
            "require_once('other.php');",
        ):
            with self.subTest(code=code):
                self.write(self.LANG, original + "/* A comment\n   over two lines. */\n" + code + "\n")
                line = line_with(self.dir / self.LANG, code.split("\n")[0])
                self.assertEqual(
                    [r for r in self.reported() if r[0] == "LANG_DATA_ONLY"], [("LANG_DATA_ONLY", self.LANG, line)])

    def test_ordinary_language_file_content(self):
        self.append(self.LANG, (
            "\n"
            "// Section: settings. Paths such as lang/* are only mentioned.\n"
            "# Another comment.\n"
            "$string['escaped'] = 'It\\'s a \\\\ test';\n"
            "$string['double'] = \"Say \\\"hi\\\"\";\n"
            "$string['multiline'] = 'First line.\n"
            "\n"
            "<a href=\"https://example.org/#top\">Link</a> /* kept */ {$a->name};\n"
            "Last line.';\n"
            "$string[\"quoted:key\"] = 'x'; // Trailing comment.\n"
            "$string['spaced']\n    =\n    'y' ;\n"
        ))
        self.assertEqual(self.findings(), [])

    def test_moodle_internal_guard_variants(self):
        guard = "defined('MOODLE_INTERNAL') || die();"
        original = (self.dir / self.LANG).read_text(encoding="utf-8")
        for variant in (
            "defined('MOODLE_INTERNAL') || die;",
            'defined("MOODLE_INTERNAL") or die();',
            "defined( 'MOODLE_INTERNAL' ) || exit;",
        ):
            with self.subTest(variant=variant):
                self.write(self.LANG, original.replace(guard, variant))
                self.assertEqual(self.findings(), [])

    def test_activity_module_language_file_and_component_names(self):
        self.dir = self.tmp / "thing"
        self.write("version.php", HEADER + (
            "$plugin->component = 'mod_thing';\n$plugin->version = 2026120200;\n"
            "$plugin->requires = 2024100700;\n$plugin->release = '1.0.0';\n$plugin->maturity = MATURITY_STABLE;\n"))
        self.write("COPYING.txt", "GPL\n")
        self.write("lang/en/thing.php", HEADER + "$string['pluginname'] = 'Thing';\n")
        self.write("lib.php", HEADER + (
            "function thing_name() {\n"
            "    return get_string('pluginname', 'mod_thing') . get_string('pluginname', 'thing')\n"
            "        . get_string('absent', 'thing') . get_string('missing', 'mod_thing');\n"
            "}\n"))
        self.assertEqual(self.undefined(), [("lib.php", 7, "absent", "thing"), ("lib.php", 7, "missing", "mod_thing")])

    def test_undefined_plugin_string_in_template(self):
        self.replace("templates/main.mustache", "{{#str}}greeting, block_good{{/str}}", "{{#str}}missing, block_good{{/str}}")
        self.assertEqual(self.ids(), ["LANG_UNDEFINED"])

    def test_undefined_plugin_string_in_php_and_javascript(self):
        self.write("classes/local/labels.php", HEADER + (
            "namespace block_good\\local;\n"
            "$a = get_string(\n    'one', 'block_good', 5);\n"
            "$b = new \\lang_string('two', 'block_good');\n"
            "$c = get_string_manager()->get_string(\"three\", \"block_good\");\n"))
        self.write("amd/src/main.js", HEADER.replace("<?php\n", "") + (
            "const url = 'https://example.org/';\n"
            "getString('four', 'block_good');\n"
            "str.get_string('five', 'block_good');\n"
            "getString('greeting', 'block_good');\n"))
        self.write("amd/build/main.min.js", "getString('built', 'block_good');\n")
        self.assertEqual(self.undefined(), [
            ("amd/src/main.js", 5, "four", "block_good"),
            ("amd/src/main.js", 6, "five", "block_good"),
            ("classes/local/labels.php", 6, "one", "block_good"),
            ("classes/local/labels.php", 8, "two", "block_good"),
            ("classes/local/labels.php", 9, "three", "block_good"),
        ])

    def test_commented_out_definition_does_not_count(self):
        self.replace(self.LANG, "$string['greeting']", "// $string['greeting']")
        self.assertEqual(self.undefined(), [("templates/main.mustache", 7, "greeting", "block_good")])

    def test_commented_out_and_quoted_uses_are_ignored(self):
        self.write("classes/local/labels.php", HEADER + (
            "namespace block_good\\local;\n"
            "// get_string('one', 'block_good');\n"
            "/* get_string('two', 'block_good'); */\n"
            "$a = \"get_string('three', 'block_good')\";\n"))
        self.write("amd/src/main.js", "// @copyright 2026 Example Author\n" + (
            "// getString('four', 'block_good');\n"
            "/**\n * getString('five', 'block_good');\n */\n"))
        self.append("templates/main.mustache", "{{!\n    Usage: {{#str}} six, block_good {{/str}\n}}\n")
        self.assertEqual(self.findings(), [])

    def test_dynamic_keys_and_components_are_skipped(self):
        self.write("classes/local/labels.php", HEADER + (
            "namespace block_good\\local;\n"
            "$a = get_string('status_' . $state, 'block_good');\n"
            "$b = get_string($key, 'block_good');\n"
            "$c = get_string(\"status_{$state}\", 'block_good');\n"
            "$d = get_string('missing', $component);\n"
            "$e = get_string('missing', 'block_' . $name);\n"
            "$f = get_string('missing', 'core' . $suffix);\n"))
        self.write("amd/src/main.js", "// @copyright 2026 Example Author\n" + (
            "getString('status_' + state, 'block_good');\n"
            "getString(`status_${state}`, 'block_good');\n"
            "getString('missing', component);\n"))
        self.append("templates/main.mustache", (
            "{{#str}}status_{{state}}, block_good{{/str}}\n"
            "{{#str}}missing, {{component}}{{/str}}\n"
            "{{#str}}missing, block_{{name}}{{/str}}\n"))
        self.assertEqual(self.findings(self.moodle_dir()), [])

    def test_strings_of_unknown_components_are_skipped(self):
        self.write("classes/local/labels.php", HEADER + (
            "namespace block_good\\local;\n"
            "$a = get_string('missing', 'mod_forum');\n"
            "$b = get_string('missing', 'forum');\n"
            "$c = get_string('missing', 'core_unknown');\n"))
        self.assertEqual(self.findings(self.moodle_dir()), [])

    def test_core_string_needs_moodle_dir(self):
        self.replace("templates/main.mustache", "</div>", "<span>{{#str}}close, core{{/str}}</span></div>")
        self.assertEqual(self.ids(), [])
        self.assertEqual(self.ids(self.moodle_dir()), ["LANG_UNDEFINED"])

    def test_core_string_in_public_layout(self):
        self.replace("templates/main.mustache", "</div>", "<span>{{#str}}closebuttontitle, core{{/str}}</span></div>")
        self.assertEqual(self.ids(self.moodle_dir("public")), [])

    def test_all_spellings_of_core_components(self):
        self.write("classes/local/labels.php", HEADER + (
            "namespace block_good\\local;\n"
            "$a = get_string('one');\n"
            "$b = get_string('two', '');\n"
            "$c = get_string('three', 'moodle');\n"
            "$d = new \\lang_string('four');\n"
            "$e = get_string('gone', 'core', 5);\n"
            "$f = get_string('five', 'core_grades');\n"
            "$g = get_string('grade', 'core_grades') . get_string('closebuttontitle');\n"
            "$h = $this->get_string('ownmethod') . self::get_string('staticmethod');\n"
            "function block_good_x() { return 1; }\n"))
        self.write("amd/src/main.js", "// @copyright 2026 Example Author\ngetString('six', 'moodle');\n")
        self.append("templates/main.mustache", "{{#str}}seven{{/str}}\n{{#cleanstr}}eight, core{{/cleanstr}}\n")
        self.assertEqual(self.findings(), [])
        self.assertEqual(self.undefined(self.moodle_dir()), [
            ("amd/src/main.js", 2, "six", "core"),
            ("classes/local/labels.php", 6, "one", "core"),
            ("classes/local/labels.php", 7, "two", "core"),
            ("classes/local/labels.php", 8, "three", "core"),
            ("classes/local/labels.php", 9, "four", "core"),
            ("classes/local/labels.php", 10, "gone", "core"),
            ("classes/local/labels.php", 11, "five", "core_grades"),
            ("templates/main.mustache", 8, "seven", "core"),
            ("templates/main.mustache", 9, "eight", "core"),
        ])

    def test_third_party_vendor_and_test_files_are_not_reported(self):
        use = "<?php\nget_string('missing', 'block_good');\n"
        self.write("thirdpartylibs.xml", thirdparty_xml("lib/acme"))
        self.write("lib/acme/thing.php", use)
        self.write("vendor/acme/thing.php", use)
        self.write("thirdpartylibs.xml", thirdparty_xml("lib/acme", "vendor/acme"))
        self.write("tests/some_test.php", HEADER + "get_string('missing', 'block_good');\n")
        self.write("lib/acme/lang/de/acme.php", "<?php\n")
        self.assertEqual(self.findings(), [])

    def test_strftime_without_component_is_read_from_langconfig(self):
        self.write("classes/local/labels.php", HEADER + (
            "namespace block_good\\local;\n"
            "$a = get_string('strftimedate') . get_string('strftimerecentfull', '');\n"
            "$b = get_string('strftimedate', 'core');\n"))
        self.append("templates/main.mustache", "{{#str}}strftimedatetime {{/str}}\n")
        self.assertEqual(self.undefined(self.moodle_dir()), [("classes/local/labels.php", 7, "strftimedate", "core")])

    def subplugin(self, strings):
        self.write("addon/one/version.php", HEADER + "$plugin->component = 'goodaddon_one';\n")
        self.write("addon/one/lang/en/goodaddon_one.php", HEADER + strings)

    def test_subplugin_strings_come_from_the_subplugin_language_file(self):
        self.subplugin("$string['pluginname'] = 'One';\n")
        self.write("addon/one/lib.php", HEADER + (
            "function goodaddon_one_name() {\n"
            "    return get_string('pluginname', 'goodaddon_one') . get_string('greeting', 'block_good');\n"
            "}\n"))
        self.write("classes/local/labels.php", HEADER + (
            "namespace block_good\\local;\n$a = get_string('pluginname', 'goodaddon_one');\n"))
        self.assertEqual(self.findings(), [])
        self.append("addon/one/lib.php", "get_string('missing', 'goodaddon_one');\n")
        self.assertEqual(self.undefined(), [("addon/one/lib.php", 8, "missing", "goodaddon_one")])

    def test_subplugin_language_folders_are_checked(self):
        self.subplugin("$string['pluginname'] = 'One' . 'Two';\n")
        self.write("addon/one/lang/fr/goodaddon_one.php", HEADER)
        self.assertEqual(self.reported(), [
            ("LANG_DATA_ONLY", "addon/one/lang/en/goodaddon_one.php", 5),
            ("LANG_ONLY_EN", "addon/one/lang/fr", 1),
        ])


def namespaced_class(name, body):
    return HEADER + f"namespace block_good\\local;\n\nclass {name} {{\n{body}}}\n"


class StyleAndSqlTests(PluginCase):
    def append_css(self, css):
        path = self.dir / "styles.css"
        path.write_text(path.read_text(encoding="utf-8") + css, encoding="utf-8")

    def code_file(self, body, name="extra"):
        self.write(f"classes/local/{name}.php", namespaced_class(name, (
            "    public static function run($DB, $x) {\n" + body + "    }\n")))

    def test_css_selector_without_namespace(self):
        self.append_css(".greeting {\n    color: red;\n}\n")
        self.assertEqual(self.ids(), ["CSS_NAMESPACE"])

    def test_css_allowed_forms(self):
        self.append_css(
            "@keyframes block_good_fade {\n    from { opacity: 0; }\n    50% { opacity: .5; }\n}\n"
            "@media (max-width: 600px) {\n    .block_good .x { color: red; }\n}\n"
            "#page-blocks-good-view .x,\n.path-blocks-good .y { color: red; }\n"
            ".good-title:is(.a, .b) { color: red; }\n"
            ".block_good {\n    .nested { color: red; }\n    content: \"}.fake{\";\n}\n"
            "/* .commented { color: red; } */\n"
        )
        self.assertEqual(self.ids(), [])

    def test_css_inside_media_query_is_checked(self):
        self.append_css("@media print {\n    .greeting { color: red; }\n}\n")
        self.assertEqual(self.ids(), ["CSS_NAMESPACE"])

    def test_theme_styles_are_not_checked(self):
        self.replace("version.php", "'block_good'", "'theme_good'")
        self.append_css("body { color: red; }\n")
        self.assertNotIn("CSS_NAMESPACE", self.ids())

    def test_sql_portability_patterns(self):
        for sql in (
            "SELECT id FROM {block_good_items} LIMIT 1",
            "SELECT id FROM {block_good_items} LIMIT $x",
            "SELECT id FROM {block_good_items} WHERE name ILIKE ?",
            "SELECT GROUP_CONCAT(id) FROM {block_good_items}",
            "SELECT IF(id > 1, 1, 0) FROM {block_good_items}",
            "SELECT id FROM {block_good_items} WHERE timecreated < NOW()",
            "SELECT `id` FROM {block_good_items}",
        ):
            with self.subTest(sql=sql):
                self.code_file(f'        return "{sql}";\n')
                self.assertEqual(self.ids(), ["SQL_PORTABILITY"])

    def test_sql_patterns_outside_strings_are_ignored(self):
        self.code_file(
            "        // SELECT id FROM x LIMIT 1\n"
            "        if ($x) {\n            return `ls`;\n        }\n"
            "        return 'The limit is `5` items';\n"
        )
        self.assertEqual(self.ids(), [])

    def test_config_calls_without_component(self):
        for call in ("get_config('limit')", "set_config('limit', 5)"):
            with self.subTest(call=call):
                self.code_file(f"        return {call};\n")
                self.assertEqual(self.ids(), ["CONFIG_COMPONENT"])

    def test_config_calls_that_are_fine(self):
        self.code_file(
            "        get_config('block_good');\n"
            "        get_config('moodle', 'wwwroot');\n"
            "        get_config('block_good', 'limit');\n"
            "        set_config('limit', max(1, 2), 'block_good');\n"
            "        $this->get_config('limit');\n"
            "        self::set_config('limit', 5);\n"
            "        get_config($x);\n"
            "        // get_config('limit');\n"
            "        return \"get_config('limit')\";\n"
        )
        self.assertEqual(self.ids(), [])

    def test_core_config_areas_without_underscore(self):
        self.code_file("        return get_config('moodlecourse') . get_config('backup');\n")
        self.assertEqual(self.ids(), [])

    def test_subplugin_css_may_be_limited_to_the_parent(self):
        self.write("addon/one/version.php", HEADER + "$plugin->component = 'goodaddon_one';\n")
        self.write("addon/one/lang/en/goodaddon_one.php", HEADER + "$string['pluginname'] = 'One';\n")
        self.write("addon/one/styles.css", "/* @copyright 2026 Example Author */\n.path-blocks-good .x { color: red; }\n")
        self.assertEqual(self.ids(), [])

    def test_css_message_quotes_the_original_selector(self):
        self.append_css('pre[class*="language-"] { color: red; }\n')
        self.assertIn('pre[class*="language-"]', self.findings()[0].message)

    def test_setting_name_without_component(self):
        self.replace("settings.php", "'block_good/limit'", "'block_good_limit'")
        self.assertEqual(self.ids(), ["CONFIG_COMPONENT"])

    def test_concatenated_setting_name_is_skipped(self):
        self.replace("settings.php", "'block_good/limit'", "'block_good' . '/limit'")
        self.assertEqual(self.ids(), [])

    def test_undeclared_dependency(self):
        self.code_file('        return "SELECT id FROM {forum_posts}";\n')
        self.assertEqual(self.ids(), ["DEPENDENCIES"])

    def test_undeclared_dependency_through_dml_table_name(self):
        self.code_file("        return $DB->get_records('quiz_attempts');\n")
        self.assertEqual(self.ids(), ["DEPENDENCIES"])

    def test_placeholder_outside_sql_is_no_dependency(self):
        self.code_file("        return str_replace('{url}', $x, '<a href=\"{page}\">');\n")
        self.assertEqual(self.ids(), [])

    def test_declared_dependency(self):
        self.code_file('        return "SELECT id FROM {forum_posts}";\n')
        path = self.dir / "version.php"
        path.write_text(path.read_text(encoding="utf-8") + "$plugin->dependencies = ['mod_forum' => ANY_VERSION];\n",
                        encoding="utf-8")
        self.assertEqual(self.ids(), [])


class ZipTests(PluginCase):
    def make_zip(self, root="good", extra=None):
        path = self.tmp / "package.zip"
        with zipfile.ZipFile(path, "w") as archive:
            for file in sorted(self.dir.rglob("*")):
                if file.is_file():
                    archive.write(file, f"{root}/{file.relative_to(self.dir).as_posix()}")
            for name, content in (extra or {}).items():
                archive.writestr(name, content)
        return path

    def zip_ids(self, path):
        return sorted({finding.id for finding in cp.check_zip(path, None)})

    def test_good_zip(self):
        self.assertEqual(self.zip_ids(self.make_zip()), [])

    def test_wrong_root_folder(self):
        self.assertEqual(self.zip_ids(self.make_zip(root="block_good")), ["PACKAGE_ROOT"])

    def test_tool_folders_in_a_package_are_only_junk(self):
        path = self.make_zip(extra={"good/.claude/skills/x/LICENSE": "MIT"})
        self.assertEqual(self.zip_ids(path), ["PACKAGE_JUNK"])

    def test_two_root_folders(self):
        self.assertEqual(self.zip_ids(self.make_zip(extra={"other/readme.txt": "x"})), ["PACKAGE_ROOT"])

    def test_junk_files(self):
        path = self.make_zip(extra={"__MACOSX/good/._version.php": "x", "good/.DS_Store": "x"})
        self.assertEqual(self.zip_ids(path), ["PACKAGE_JUNK"])
        self.assertEqual(len(cp.check_zip(path, None)), 2)

    def test_cli_zip_with_json(self):
        result = self.cli("--zip", str(self.make_zip()), "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), [])

    def test_cli_json_lists_findings(self):
        self.write("cli/tool.php", HEADER + "function helper() {\n}\n")
        result = self.cli(str(self.dir), "--json")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(json.loads(result.stdout)[0]["id"], "GLOBAL_NAMES")

    def test_package_without_version_php(self):
        path = self.tmp / "package.zip"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("good/readme.txt", "x")
        self.assertEqual(self.zip_ids(path), ["PACKAGE_ROOT"])

    def test_entries_outside_the_package_are_not_written(self):
        outside = self.tmp / "escaped.php"
        path = self.make_zip(extra={"good/../../escaped.php": "x", str(outside): "x"})
        cp.check_zip(path, None)
        self.assertFalse(outside.exists())

    def test_cli_not_a_zip_exits_two(self):
        path = self.tmp / "broken.zip"
        path.write_text("no zip", encoding="utf-8")
        result = self.cli("--zip", str(path))
        self.assertEqual(result.returncode, 2)
        self.assertIn("Not a ZIP file", result.stderr)

    def test_cli_missing_zip_exits_two(self):
        self.assertEqual(self.cli("--zip", str(self.tmp / "none.zip")).returncode, 2)


class ReferenceTests(unittest.TestCase):
    def test_checks_md_documents_every_id(self):
        ids = set(re.findall(r'Finding\(\s*\w+,\s*"([A-Z_]+)"', SCRIPT.read_text(encoding="utf-8")))
        doc = (SKILL / "reference" / "checks.md").read_text(encoding="utf-8")
        missing = sorted(check_id for check_id in ids if f"## {check_id}" not in doc)
        self.assertEqual(missing, [])

    def test_guidelines_date_matches_script(self):
        doc = (SKILL / "reference" / "guidelines.md").read_text(encoding="utf-8")
        self.assertIn(f"Summary date: {cp.GUIDELINES_DATE}", doc)

    def test_lessons_are_labelled(self):
        doc = (SKILL / "reference" / "lessons.md").read_text(encoding="utf-8")
        entries = re.findall(r"^### .+$", doc, re.M)
        self.assertGreaterEqual(len(entries), 20)
        for block in doc.split("\n### ")[1:]:
            self.assertRegex(block, r"Source: (official|experience)")


class TemplateTests(unittest.TestCase):
    def test_templates_exist_and_use_placeholders(self):
        for name in ("checklist.md", "description.md", "form-values.md"):
            text = (SKILL / "templates" / name).read_text(encoding="utf-8")
            self.assertRegex(text, r"\{\{[A-Z_]+\}\}", name)


class ChecklistTests(unittest.TestCase):
    def setUp(self):
        self.template = (SKILL / "templates" / "checklist.md").read_text(encoding="utf-8")
        self.step = (SKILL / "SKILL.md").read_text(encoding="utf-8").split("### 6.")[1].split("## ")[0]

    def test_template_assumes_no_package_or_screenshots(self):
        for fixed in ("{{ZIP_NAME}}", "screenshots/", "Release package built from commit"):
            self.assertNotIn(fixed, self.template)
        for placeholder in ("{{STATUS}}", "{{PREPARED_ROWS}}"):
            self.assertIn(placeholder, self.template)

    def test_template_lists_what_to_fix_before_the_submission_steps(self):
        self.assertIn("{{FIX_BEFORE_SUBMITTING}}", self.template)
        self.assertLess(self.template.index("## Fix before submitting"), self.template.index("## Your steps"))

    def test_step_six_sets_language_status_and_missing_files(self):
        for phrase in ("person's language", "in English", "not ready", "only files that exist"):
            self.assertIn(phrase, self.step)


class SkillFileTests(unittest.TestCase):
    def setUp(self):
        self.text = (SKILL / "SKILL.md").read_text(encoding="utf-8")

    def test_frontmatter(self):
        lines = self.text.splitlines()
        self.assertEqual(lines[0], "---")
        self.assertEqual(lines[1], "name: moodle-marketplace-release")
        self.assertTrue(lines[2].startswith("description: "))
        self.assertLessEqual(len(lines[2]) - len("description: "), 1024)
        self.assertEqual(lines[3], "---")

    def test_length(self):
        self.assertLess(len(self.text.splitlines()), 200)

    def test_referenced_files_exist(self):
        for rel in re.findall(r"`((?:reference|templates|scripts)/[\w.-]+)`", self.text):
            self.assertTrue((SKILL / rel).is_file(), rel)

    def test_ground_rules_present(self):
        for phrase in ("Never commit", "consent", "English", "Claude"):
            self.assertIn(phrase, self.text)


if __name__ == "__main__":
    unittest.main()
