#!/usr/bin/env python3
# This file is part of moodle-marketplace-release.
# SPDX-License-Identifier: GPL-3.0-or-later
"""Check a Moodle plugin against the Moodle Marketplace submission guidelines.

Usage:
    check_plugin.py <plugin-dir> [--moodle <moodle-dir>] [--json]
    check_plugin.py --zip <package.zip> [--moodle <moodle-dir>] [--json]

The script only reads files. Exit code 0: no blocker, 1: at least one
blocker, 2: usage error (for example no version.php).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import asdict, dataclass, field
from fnmatch import fnmatchcase
from pathlib import Path, PurePosixPath
from typing import Callable, Dict, List, Optional, Set, Tuple

BLOCKER = "blocker"
REQUIRED = "required"
RECOMMENDED = "recommended"
LEVELS = (BLOCKER, REQUIRED, RECOMMENDED)

# Date of reference/guidelines.md and of the maintained branch list below.
GUIDELINES_DATE = "2026-12-02"
# Maintained Moodle branch -> version.php build of its first release
# (https://moodledev.io/general/releases).
MAINTAINED_BRANCHES: Dict[int, int] = {
    405: 2024100700,
    501: 2025100600,
    502: 2026042000,
    503: 2026100500,
}

# Never part of the plugin. The ZIP check still reports them as PACKAGE_JUNK.
SKIP_DIRS = {".git", "node_modules", ".claude", ".cursor", ".superpowers", ".idea", ".vscode"}

# Heredoc/nowdoc and string literals are matched too, so comment markers inside them are kept.
PHP_TOKEN_RE = re.compile(
    r"""(?P<heredoc>(?P<open><<<[ \t]*(?P<quote>["']?)(?P<label>[A-Za-z_]\w*)(?P=quote)\r?\n)"""
    r"""(?P<body>.*?)(?P<close>^[ \t]*(?P=label)(?!\w)|\Z))"""
    r"""|(?P<string>'(?:[^'\\]|\\.)*'|"(?:[^"\\]|\\.)*")"""
    r"""|(?P<comment>/\*.*?(?:\*/|\Z)|(?://|#)(?:(?!\?>)[^\r\n])*)"""
    r"""|(?P<closetag>\?>)""",
    re.S | re.M,
)
# Where inline HTML ends and PHP starts again.
OPEN_TAG_RE = re.compile(r"<\?(?:php(?!\w)|=)", re.I)


@dataclass
class Finding:
    """One result of a check."""

    level: str
    id: str
    file: str
    line: int
    message: str


class UsageError(Exception):
    """The input is not something the script can check."""


@dataclass
class Plugin:
    """A Moodle plugin on disk."""

    root: Path
    component: str
    plugintype: str
    name: str
    version_php: str
    moodle: Optional[Path] = None
    _cache: Dict[str, str] = field(default_factory=dict, repr=False)
    _code_cache: Dict[str, str] = field(default_factory=dict, repr=False)

    def files(self, *suffixes: str) -> List[str]:
        """Relative POSIX paths of all files, optionally filtered by suffix."""
        result = []
        for path in sorted(self.root.rglob("*")):
            rel = path.relative_to(self.root)
            if not path.is_file() or any(part in SKIP_DIRS for part in rel.parts):
                continue
            if not suffixes or path.name.endswith(suffixes):
                result.append(rel.as_posix())
        return result

    def read(self, rel: str) -> str:
        """Text content of a file, cached."""
        if rel not in self._cache:
            self._cache[rel] = (self.root / rel).read_text(encoding="utf-8", errors="replace")
        return self._cache[rel]

    def code(self, rel: str) -> str:
        """PHP source without comments, cached; line numbers match read()."""
        if rel not in self._code_cache:
            self._code_cache[rel] = strip_php_comments(self.read(rel))
        return self._code_cache[rel]

    def exists(self, rel: str) -> bool:
        """Whether a file or folder exists inside the plugin."""
        return (self.root / rel).exists()


def line_of(text: str, index: int) -> int:
    """1-based line number of a character index."""
    return text.count("\n", 0, max(index, 0)) + 1


def transform_php(source: str, token: Callable[[re.Match], str], html: Callable[[str], str]) -> str:
    """Rebuild a PHP file: token() replaces strings and comments, html() replaces inline HTML.

    A source without any opening tag is treated as a PHP fragment.
    """
    parts = []
    position = 0
    in_php = not OPEN_TAG_RE.search(source)
    while position < len(source):
        if not in_php:
            tag = OPEN_TAG_RE.search(source, position)
            start, end = tag.span() if tag else (len(source), len(source))
            parts += [html(source[position:start]), source[start:end]]
            position, in_php = end, True
            continue
        match = PHP_TOKEN_RE.search(source, position)
        if match is None:
            parts.append(source[position:])
            break
        parts.append(source[position:match.start()])
        if match.group("closetag"):
            parts.append(match.group(0))
            in_php = False
        else:
            parts.append(token(match))
        position = match.end()
    return "".join(parts)


def strip_php_comments(source: str) -> str:
    """PHP source without comments; string literals, inline HTML and line breaks are kept."""
    def replacement(match: re.Match) -> str:
        if match.group("comment") is None:
            return match.group(0)
        return "\n" * match.group(0).count("\n") or " "

    return transform_php(source, replacement, lambda text: text)


def blank_text(text: str) -> str:
    """Spaces instead of text; line breaks are kept."""
    return re.sub(r"[^\n]", " ", text)


def mask_php_strings(code: str) -> str:
    """Blank out string bodies and inline HTML; length, quotes, tags and line breaks are kept."""
    def replacement(match: re.Match) -> str:
        if match.group("heredoc") is not None:
            return match.group("open") + blank_text(match.group("body")) + match.group("close")
        text = match.group("string")
        if text is None:
            return match.group(0)
        return text[0] + blank_text(text[1:-1]) + text[-1]

    return transform_php(code, replacement, blank_text)


def mask_literal_text(code: str) -> str:
    """Blank out text PHP never interpolates; variables in "..." and heredoc strings are kept."""
    def unescaped(text: str) -> str:
        return re.sub(r"\\.", lambda match: blank_text(match.group(0)), text, flags=re.S)

    def replacement(match: re.Match) -> str:
        if match.group("heredoc") is not None:
            body = match.group("body")
            body = blank_text(body) if match.group("quote") == "'" else unescaped(body)
            return match.group("open") + body + match.group("close")
        text = match.group("string")
        if text is None:
            return match.group(0)
        if text[0] == "'":
            return text[0] + blank_text(text[1:-1]) + text[-1]
        return unescaped(text)

    return transform_php(code, replacement, blank_text)


def folder_name(path: Path) -> str:
    """Name of a folder, also for '.'; symlinks keep their own name."""
    return Path(os.path.abspath(path)).name


def php_value(source: str, name: str) -> Optional[str]:
    """Raw right-hand side of `$plugin->name = ...;` in version.php."""
    match = re.search(r"\$plugin->" + name + r"\s*=\s*(.+?);", source, re.S)
    return match.group(1).strip() if match else None


def branch_label(branch: int) -> str:
    """405 -> '4.5'."""
    return f"{branch // 100}.{branch % 100}"


def load_plugin(path: Path, moodle: Optional[Path] = None) -> Plugin:
    """Read version.php and describe the plugin."""
    if not path.is_dir():
        raise UsageError(f"Not a directory: {path}")
    version_file = path / "version.php"
    if not version_file.is_file():
        raise UsageError(f"No version.php in {path}. This does not look like a Moodle plugin.")
    if moodle is not None and not moodle.is_dir():
        raise UsageError(f"Moodle directory not found: {moodle}")
    source = strip_php_comments(version_file.read_text(encoding="utf-8", errors="replace"))
    component = (php_value(source, "component") or "").strip("'\"")
    plugintype, _, name = component.partition("_")
    if not (plugintype and name):
        plugintype, name = "", folder_name(path)
    return Plugin(path, component, plugintype, name, source, moodle)


def maintained_branches(source: str) -> List[int]:
    """Maintained branches allowed by requires, supported and incompatible."""
    try:
        requires = int(float(php_value(source, "requires") or "0"))
    except (ValueError, OverflowError):
        return []
    supported = re.search(
        r"\$plugin->supported\s*=\s*(?:\[|array\s*\()\s*(\d+)\s*,\s*(\d+)\s*[\])]", source)
    incompatible = (php_value(source, "incompatible") or "").strip("'\"")
    allowed = []
    for branch, build in MAINTAINED_BRANCHES.items():
        if requires // 100 > build // 100:
            continue
        if supported and not int(supported.group(1)) <= branch <= int(supported.group(2)):
            continue
        if incompatible.isdigit() and branch >= int(incompatible):
            continue
        allowed.append(branch)
    return allowed


def check_version(plugin: Plugin) -> List[Finding]:
    """VERSION_REQUIRED, VERSION_RECOMMENDED, VERSION_MAINTAINED."""
    source = plugin.version_php
    findings = []
    for name in ("component", "version", "requires"):
        if php_value(source, name) is None:
            findings.append(Finding(BLOCKER, "VERSION_REQUIRED", "version.php", 1, f"$plugin->{name} is missing."))
    # The folder name only matters inside the release package (PACKAGE_ROOT); clones are often named differently.
    if php_value(source, "component") is not None and not plugin.plugintype:
        findings.append(Finding(
            BLOCKER, "VERSION_REQUIRED", "version.php", 1,
            f"Component '{plugin.component}' is not of the form type_name.",
        ))
    for name in ("release", "maturity"):
        if php_value(source, name) is None:
            findings.append(Finding(REQUIRED, "VERSION_RECOMMENDED", "version.php", 1, f"$plugin->{name} is not set."))
    if php_value(source, "requires") is not None and not maintained_branches(source):
        labels = ", ".join(branch_label(branch) for branch in MAINTAINED_BRANCHES)
        findings.append(Finding(
            REQUIRED, "VERSION_MAINTAINED", "version.php", 1,
            f"No maintained Moodle branch ({labels}, as of {GUIDELINES_DATE}) is allowed by "
            "requires/supported/incompatible.",
        ))
    return findings


CORE_DEFINES = {
    "ABORT_AFTER_CONFIG", "AJAX_SCRIPT", "BEHAT_SITE_RUNNING", "CACHE_DISABLE_ALL", "CLI_SCRIPT",
    "IGNORE_COMPONENT_CACHE", "MOODLE_INTERNAL", "NO_DEBUG_DISPLAY", "NO_MOODLE_COOKIES",
    "NO_OUTPUT_BUFFERING", "NO_SITEPOLICY_CHECK", "NO_UPGRADE_CHECK", "PHPUNIT_TEST",
    "READ_ONLY_SESSION", "REQUIRE_CORRECT_ACCESS", "WS_SERVER",
}
DECLARATION_RE = re.compile(
    r"^(?:(?:abstract|final|readonly)\s+)*(function|class|interface|trait|enum|const)\s+&?\s*([A-Za-z_]\w*)",
    re.M,
)
# A define() call: searched in masked code, its first argument is read from the unmasked code.
DEFINE_RE = re.compile(r"""\bdefine\s*\(\s*(?=['"])""", re.I)
CONSTANT_ARGUMENT_RE = re.compile(r"""(['"])([A-Za-z_]\w*)\1""")
# Text before a name that makes it a method, a declaration or another namespace's function.
NOT_GLOBAL_CALL_RE = re.compile(r"(?:->|::|\$|\w\\|\bfunction(?:\s*&)?)$", re.I)
NAMESPACE_RE = re.compile(r"(?:^|<\?php)\s*(?:declare\s*\([^)]*\)\s*;\s*)*namespace\s+[\w\\]+\s*[;{]", re.M)
# Class and function prefixes Moodle requires for some plugin types, followed by the plugin name.
LEGACY_PREFIXES = {
    "assignfeedback": "assign_feedback_",
    "assignsubmission": "assign_submission_",
    "auth": "auth_plugin_",
    "datafield": "data_field_",
    "gradeexport": "grade_export_",
    "gradeimport": "grade_import_",
    "gradereport": "grade_report_",
    "message": "message_output_",
    "plagiarism": "plagiarism_plugin_",
    "portfolio": "portfolio_plugin_",
    "profilefield": "profile_field_",
}


def has_prefix(name: str, prefix: str) -> bool:
    """Whether name is the prefix itself or continues it with '_'."""
    return name == prefix or name.startswith(prefix + "_")


def name_allowed(plugin: Plugin, name: str) -> bool:
    """Frankenstyle rule, plus the names Moodle itself requires for some plugin types."""
    lower = name.lower()
    if plugin.component and re.search(r"(?:^|_)" + re.escape(plugin.component) + r"(?:_|$)", lower):
        return True
    legacy = LEGACY_PREFIXES.get(plugin.plugintype)
    if legacy and has_prefix(lower, legacy + plugin.name):
        return True
    if plugin.plugintype == "block":
        return bool(re.match(r"(backup|restore)_" + re.escape(plugin.name) + r"_block_", lower))
    if plugin.plugintype == "mod":
        return (
            has_prefix(lower, plugin.name)
            or lower.startswith(f"xmldb_{plugin.name}_")
            or bool(re.match(r"(backup|restore)_" + re.escape(plugin.name) + r"_", lower))
        )
    return False


def is_global_call(masked: str, start: int) -> bool:
    """Whether the name at start calls a global function (or language construct)."""
    return not NOT_GLOBAL_CALL_RE.search(masked[:start].rstrip())


def owning_plugin(plugin: Plugin, rel: str) -> Plugin:
    """The subplugin a file belongs to (nearest folder declaring a component), else the plugin."""
    for folder in PurePosixPath(rel).parents:
        if folder.as_posix() == ".":
            break
        version = (folder / "version.php").as_posix()
        if not plugin.exists(version):
            continue
        source = plugin.code(version)
        component = (php_value(source, "component") or "").strip("'\"")
        plugintype, _, name = component.partition("_")
        if plugintype and name:
            return Plugin(plugin.root / folder.as_posix(), component, plugintype, name, source, plugin.moodle)
    return plugin


def thirdparty_paths(plugin: Plugin) -> Tuple[List[str], Optional[Finding]]:
    """Locations listed in thirdpartylibs.xml, plus the first parse error if any.

    Subplugins list their own libraries; all locations are relative to the plugin root.
    """
    paths: List[str] = []
    error = None
    for rel in plugin.files("thirdpartylibs.xml"):
        path = PurePosixPath(rel)
        if path.name != "thirdpartylibs.xml":
            continue
        folder = path.parent
        if folder.as_posix() != "." and not plugin.exists((folder / "version.php").as_posix()):
            continue
        try:
            root = ET.fromstring(plugin.read(rel).encode("utf-8"))
        except ET.ParseError as parse_error:
            error = error or Finding(
                REQUIRED, "PARSE_ERROR", rel, parse_error.position[0], f"Invalid XML: {parse_error}")
            continue
        for location in root.iter("location"):
            text = (location.text or "").strip()
            if text:
                paths.append((folder / text.strip("/")).as_posix())
    return paths, error


def is_listed(rel: str, locations: List[str]) -> bool:
    """Whether rel is a listed file or lies in a listed folder; '*' matches within one name."""
    parts = rel.split("/")
    for location in locations:
        segments = location.split("/")
        if len(segments) <= len(parts) and all(
                fnmatchcase(part, segment) if "*" in segment else part == segment
                for part, segment in zip(parts, segments)):
            return True
    return False


def in_vendor(rel: str) -> bool:
    """Whether a file lies in a vendor/ folder at any depth."""
    return "vendor" in PurePosixPath(rel).parts[:-1]


def own_files(plugin: Plugin, *suffixes: str) -> List[str]:
    """Files written for the plugin: no vendor/ folders, nothing listed in thirdpartylibs.xml."""
    locations, _ = thirdparty_paths(plugin)
    return [rel for rel in plugin.files(*suffixes) if not in_vendor(rel) and not is_listed(rel, locations)]


def check_global_names(plugin: Plugin) -> List[Finding]:
    """GLOBAL_NAMES."""
    findings = []
    for rel in own_files(plugin, ".php"):
        owner = owning_plugin(plugin, rel)
        if not owner.plugintype:
            continue  # No valid prefix; VERSION_REQUIRED reports this.
        code = plugin.code(rel)
        masked = mask_php_strings(code)
        if not NAMESPACE_RE.search(masked):
            for match in DECLARATION_RE.finditer(masked):
                if not name_allowed(owner, match.group(2)):
                    findings.append(Finding(
                        BLOCKER, "GLOBAL_NAMES", rel, line_of(masked, match.start()),
                        f"Global {match.group(1)} '{match.group(2)}' has no '{owner.component}' prefix.",
                    ))
        # Constants created by define() are global in namespaced files too.
        for match in DEFINE_RE.finditer(masked):
            argument = CONSTANT_ARGUMENT_RE.match(code, match.end())
            if not argument or not is_global_call(masked, match.start()):
                continue
            name = argument.group(2)
            if name not in CORE_DEFINES and not name_allowed(owner, name):
                findings.append(Finding(
                    BLOCKER, "GLOBAL_NAMES", rel, line_of(masked, match.start()),
                    f"Global constant '{name}' has no '{owner.component.upper()}' prefix.",
                ))
    return findings


def install_tables(plugin: Plugin) -> Tuple[Dict[str, List[str]], Optional[Finding]]:
    """Tables and their columns from db/install.xml, plus a parse error if any."""
    rel = "db/install.xml"
    if not plugin.exists(rel):
        return {}, None
    try:
        root = ET.fromstring(plugin.read(rel).encode("utf-8"))
    except ET.ParseError as error:
        return {}, Finding(REQUIRED, "PARSE_ERROR", rel, error.position[0], f"Invalid XML: {error}")
    tables: Dict[str, List[str]] = {}
    for table in root.iter("TABLE"):
        tables[table.get("NAME", "")] = [column.get("NAME", "") for column in table.iter("FIELD")]
    return tables, None


def table_allowed(plugin: Plugin, table: str) -> bool:
    """Tables need the component prefix; activity modules use their plain name."""
    prefixes = [plugin.component] + ([plugin.name] if plugin.plugintype == "mod" else [])
    return any(table == prefix or table.startswith(prefix + "_") for prefix in prefixes if prefix)


def check_db_tables(plugin: Plugin) -> List[Finding]:
    """DB_TABLE_PREFIX and PARSE_ERROR for db/install.xml."""
    tables, error = install_tables(plugin)
    findings = [error] if error else []
    text = plugin.read("db/install.xml") if tables else ""
    for table in tables:
        if plugin.plugintype and not table_allowed(plugin, table):
            match = re.search(r'<TABLE\s+NAME="' + re.escape(table) + '"', text)
            findings.append(Finding(
                BLOCKER, "DB_TABLE_PREFIX", "db/install.xml", line_of(text, match.start() if match else 0),
                f"Table '{table}' has no '{plugin.component}_' prefix.",
            ))
    return findings


# Static properties (Foo::$_FILES) are not superglobals.
SUPERGLOBAL_RE = re.compile(r"(?<!::)\$_(GET|POST|REQUEST|COOKIE|FILES)\b")
DANGEROUS_RE = re.compile(r"\b(eval|unserialize|call_user_func_array|call_user_func)\s*\(", re.I)
CALLBACK_CALLS = ("call_user_func", "call_user_func_array")
STRING_LITERAL_RE = re.compile(r"""'(?:[^'\\]|\\.)*'|"(?:[^"\\]|\\.)*\"""", re.S)
CLASS_NAME_RE = re.compile(r"\\?[A-Za-z_][\w\\]*\s*::\s*class", re.I)
ARRAY_OPEN_RE = re.compile(r"\[|array\s*\(", re.I)
# The file name must follow a path separator or a quote, so that lib_config.php does not count.
CONFIG_INCLUDE_RE = re.compile(r"""(?<![$\w])(?i:require|include)(?:_once)?\b[^;\n]*[/'"]config\.php(?![\w.])""")
OUTPUT_RE = re.compile(r"\$OUTPUT->header\(\)|(?<![$>:\w])(?i:echo|print)\b|<\?=")
ACCESS_RE = re.compile(
    r"\b(require_login|require_course_login|require_capability|require_admin|admin_externalpage_setup)\s*\(",
    re.I)
PAGE_SKIP = ("classes/", "db/", "lang/", "cli/", "backup/", "amd/", "templates/")


def code_files(plugin: Plugin) -> List[str]:
    """The plugin's own PHP files that run in production (everything outside any tests folder)."""
    return [rel for rel in own_files(plugin, ".php") if "tests" not in PurePosixPath(rel).parts[:-1]]


def split_list(masked: str, start: int) -> Tuple[List[Tuple[int, int]], int]:
    """Spans of the comma-separated parts from start on, and where the enclosing bracket closes."""
    spans = []
    depth = 0
    part = start
    for index in range(start, len(masked)):
        char = masked[index]
        if char in "([{":
            depth += 1
        elif char in ")]}":
            if not depth:
                return spans + [(part, index)], index
            depth -= 1
        elif char == "," and not depth:
            spans.append((part, index))
            part = index + 1
    return spans + [(part, len(masked))], len(masked)


def trim_span(code: str, start: int, end: int) -> Tuple[int, int]:
    """The span without surrounding whitespace."""
    text = code[start:end]
    return start + len(text) - len(text.lstrip()), start + len(text.rstrip())


def array_elements(code: str, masked: str, start: int, end: int) -> Optional[List[Tuple[int, int]]]:
    """Element spans if code[start:end] is exactly one array literal, else None."""
    opening = ARRAY_OPEN_RE.match(masked, start, end)
    if not opening:
        return None
    spans, close = split_list(masked, opening.end())
    if close != end - 1:
        return None
    elements = [trim_span(code, *span) for span in spans]
    return [(first, last) for first, last in elements if first < last]


def is_string_literal(text: str) -> bool:
    """A quoted string that PHP does not interpolate."""
    if not STRING_LITERAL_RE.fullmatch(text):
        return False
    return text[0] == "'" or "$" not in re.sub(r"\\.", "", text, flags=re.S)


def is_constant(code: str, masked: str, start: int, end: int) -> bool:
    """A literal string, X::class, or an array of those."""
    text = code[start:end]
    if is_string_literal(text) or CLASS_NAME_RE.fullmatch(text):
        return True
    elements = array_elements(code, masked, start, end)
    if elements is None:
        return False
    for first, last in elements:
        # A nested array keeps its own "=>"; otherwise "=>" separates key and value.
        nested = array_elements(code, masked, first, last) is not None
        arrow = None if nested else re.search(r"=>", masked[first:last])
        parts = [(first, first + arrow.start()), (first + arrow.end(), last)] if arrow else [(first, last)]
        if not all(is_constant(code, masked, *trim_span(code, *part)) for part in parts):
            return False
    return True


def is_literal_method_callback(code: str, masked: str, start: int, end: int) -> bool:
    """An array callback such as [$object, 'method'] with a literal method name."""
    elements = array_elements(code, masked, start, end)
    return bool(elements) and len(elements) == 2 and is_string_literal(code[slice(*elements[1])])


def dangerous_calls(code: str, masked: str) -> List[Tuple[str, int]]:
    """(function name, position) of dangerous calls whose first argument is not constant."""
    calls = []
    for match in DANGEROUS_RE.finditer(masked):
        if not is_global_call(masked, match.start()):
            continue
        name = match.group(1).lower()
        spans, _ = split_list(masked, match.end())
        start, end = trim_span(code, *spans[0])
        if start == end or is_constant(code, masked, start, end):
            continue
        if name in CALLBACK_CALLS and is_literal_method_callback(code, masked, start, end):
            continue
        calls.append((name, match.start()))
    return calls


def is_page_without_access_check(rel: str, code: str, masked: str) -> bool:
    """Whether a web script includes config.php and prints output without any access check."""
    if rel.startswith(PAGE_SKIP) or "CLI_SCRIPT" in code:
        return False
    # The include is searched in unmasked code (it needs the file name), but must not sit in a string.
    includes = any(masked[m.start()] != " " for m in CONFIG_INCLUDE_RE.finditer(code))
    return includes and bool(OUTPUT_RE.search(masked)) and not ACCESS_RE.search(masked)


def check_security(plugin: Plugin) -> List[Finding]:
    """SUPERGLOBALS, DANGEROUS_CALLS, PAGE_LOGIN."""
    findings = []
    for rel in code_files(plugin):
        code = plugin.code(rel)
        masked = mask_php_strings(code)
        interpolated = mask_literal_text(code)
        for match in SUPERGLOBAL_RE.finditer(interpolated):
            findings.append(Finding(
                BLOCKER, "SUPERGLOBALS", rel, line_of(interpolated, match.start()),
                f"Direct access to $_{match.group(1)}; use required_param() or optional_param().",
            ))
        for name, position in dangerous_calls(code, masked):
            findings.append(Finding(
                BLOCKER, "DANGEROUS_CALLS", rel, line_of(masked, position),
                f"{name}() is called with a non-constant argument.",
            ))
        if is_page_without_access_check(rel, code, masked):
            findings.append(Finding(
                RECOMMENDED, "PAGE_LOGIN", rel, 1,
                "Page script prints output without require_login(), require_capability() "
                "or admin_externalpage_setup().",
            ))
    return findings


# Column names that refer to a user.
USER_COLUMN_RE = re.compile(
    r"user_?id(from|to)?$|^user(modified|created)?$|^(author|student|teacher|grader)(_?id)?$"
    r"|(_|created|modified|updated|graded|gradeover|approved)by$",
    re.I)
GET_METADATA_RE = re.compile(r"\bfunction\s+&?\s*get_metadata\b", re.I)
ADD_TABLE_RE = re.compile(r"->\s*add_database_table\s*\(", re.I)


def literal_keys(code: str, masked: str, start: int, end: int) -> Optional[Set[str]]:
    """Keys of an array literal if every element has a literal string key, else None."""
    elements = array_elements(code, masked, start, end)
    if elements is None:
        return None
    keys = set()
    for first, last in elements:
        arrow = masked.find("=>", first, last)
        key = code[first:arrow].strip() if arrow >= 0 else ""
        if not is_string_literal(key):
            return None
        keys.add(key[1:-1])
    return keys


def declared_tables(code: str) -> Tuple[Dict[str, Tuple[Optional[Set[str]], int]], bool]:
    """add_database_table() calls: table -> (columns, position), and whether a table name is dynamic.

    The columns are None if the field list cannot be read statically.
    """
    masked = mask_php_strings(code)
    declared: Dict[str, Tuple[Optional[Set[str]], int]] = {}
    dynamic = False
    for match in ADD_TABLE_RE.finditer(masked):
        spans, _ = split_list(masked, match.end())
        arguments = [trim_span(code, *span) for span in spans]
        name = code[slice(*arguments[0])]
        if not is_string_literal(name):
            dynamic = True
            continue
        keys = literal_keys(code, masked, *arguments[1]) if len(arguments) > 1 else None
        table = name[1:-1]
        position = match.start()
        if table in declared:
            earlier, position = declared[table]
            keys = None if earlier is None or keys is None else earlier | keys
        declared[table] = (keys, position)
    return declared, dynamic


def check_privacy(plugin: Plugin) -> List[Finding]:
    """PRIVACY_PROVIDER, PRIVACY_METADATA."""
    provider = "classes/privacy/provider.php"
    tables, _ = install_tables(plugin)
    if tables and not plugin.exists(provider):
        return [Finding(
            BLOCKER, "PRIVACY_PROVIDER", "db/install.xml", 1,
            "The plugin creates database tables but has no classes/privacy/provider.php.",
        )]
    if not plugin.exists(provider):
        return []
    code = plugin.code(provider)
    declared, dynamic = declared_tables(code)
    masked = mask_php_strings(code)
    method = GET_METADATA_RE.search(masked)
    method_line = line_of(masked, method.start()) if method else 1
    findings = []
    for table, columns in tables.items():
        personal = [column for column in columns if USER_COLUMN_RE.search(column)]
        if table not in declared:
            # A call with a computed table name may declare any table the provider names.
            if dynamic and re.search(r"""(['"])""" + re.escape(table) + r"\1", code):
                continue
            if personal:
                findings.append(Finding(
                    REQUIRED, "PRIVACY_METADATA", provider, method_line,
                    f"Table '{table}' stores user-related columns ({', '.join(personal)}) "
                    "but is not declared with add_database_table().",
                ))
            continue
        keys, position = declared[table]
        if keys is None:
            continue
        missing = [column for column in personal if column not in keys]
        if missing:
            findings.append(Finding(
                REQUIRED, "PRIVACY_METADATA", provider, line_of(code, position),
                f"User-related columns of '{table}' missing in the privacy metadata: {', '.join(missing)}.",
            ))
    return findings


# Licence texts; code or images that merely are called "license" do not count.
LICENSE_FILE_RE = re.compile(
    r"^(LICEN[CS]E|COPYING)(\.(txt|md|markdown|rst|html?|lesser|l?gpl|mit|bsd|apache))?$", re.I)
COPYRIGHT_SUFFIXES = (".php", ".js", ".mustache", ".css", ".scss", ".feature")


def unlisted_vendor_folders(plugin: Plugin, locations: List[str]) -> List[str]:
    """vendor/ folders that no location covers or lies inside."""
    folders = set()
    for rel in plugin.files():
        if in_vendor(rel):
            parts = rel.split("/")
            folders.add("/".join(parts[:parts.index("vendor") + 1]))
    result = []
    for folder in sorted(folders):
        depth = folder.count("/") + 1
        inside = ["/".join(location.split("/")[:depth]) for location in locations if location.count("/") >= depth]
        if not is_listed(folder, locations + inside):
            result.append(folder)
    return result


def requires_libraries(plugin: Plugin) -> bool:
    """Whether composer.json requires more than PHP, extensions and the Moodle installer."""
    if not plugin.exists("composer.json"):
        return False
    try:
        data = json.loads(plugin.read("composer.json").lstrip("\ufeff"))
    except (ValueError, RecursionError):
        return False
    require = data.get("require") if isinstance(data, dict) else None
    return isinstance(require, dict) and any(
        name not in ("php", "composer/installers") and not name.startswith(("ext-", "lib-")) for name in require)


def undeclared_libraries(plugin: Plugin, locations: List[str]) -> List[str]:
    """Signs of third-party code outside vendor/ in a plugin without thirdpartylibs.xml."""
    result = ["composer.json"] if requires_libraries(plugin) else []
    for rel in plugin.files():
        path = PurePosixPath(rel)
        folder = path.parent
        if folder.as_posix() == "." or in_vendor(rel) or not LICENSE_FILE_RE.match(path.name):
            continue
        # A folder with its own version.php is a subplugin; its licence is the plugin's own.
        if not plugin.exists((folder / "version.php").as_posix()) and not is_listed(rel, locations):
            result.append(rel)
    return result


def check_licence(plugin: Plugin) -> List[Finding]:
    """LICENSE_FILE, COPYRIGHT_TAG, THIRDPARTY, PARSE_ERROR for thirdpartylibs.xml."""
    findings = []
    if not any(LICENSE_FILE_RE.match(path.name) for path in plugin.root.iterdir() if path.is_file()):
        findings.append(Finding(
            REQUIRED, "LICENSE_FILE", ".", 1, "No licence file (LICENSE, LICENCE or COPYING) in the plugin root.",
        ))
    locations, error = thirdparty_paths(plugin)
    if error:
        findings.append(error)
    for rel in own_files(plugin, *COPYRIGHT_SUFFIXES):
        # Built and minified files are generated from other sources.
        if "/amd/build/" in "/" + rel or rel.endswith(".min.js"):
            continue
        if "@copyright" not in plugin.read(rel):
            findings.append(Finding(REQUIRED, "COPYRIGHT_TAG", rel, 1, "No @copyright tag."))
    for folder in unlisted_vendor_folders(plugin, locations):
        findings.append(Finding(
            REQUIRED, "THIRDPARTY", folder, 1, "thirdpartylibs.xml does not declare the code in this vendor folder.",
        ))
    if not plugin.exists("thirdpartylibs.xml"):
        candidates = undeclared_libraries(plugin, locations)
        if candidates and not any(finding.id == "THIRDPARTY" for finding in findings):
            findings.append(Finding(
                REQUIRED, "THIRDPARTY", candidates[0], 1,
                "Third-party code found but no thirdpartylibs.xml declares it.",
            ))
    return findings


# Applied to comment-stripped code, so commented-out definitions do not count.
STRING_DEF_RE = re.compile(r"\$string\[\s*(['\"])(.+?)\1\s*\]")
STRING_ASSIGN_RE = re.compile(
    r"\$string\[\s*(['\"])(?:(?!\1).)+\1\s*\]\s*=\s*(?:'(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\")\s*;",
    re.S,
)
LANG_HEADER_RE = re.compile(
    r"<\?php|\bdefined\(\s*['\"]MOODLE_INTERNAL['\"]\s*\)\s*(?:\|\||\bor\b)\s*(?:die|exit)\b(?:\s*\(\s*\))?\s*;")
# Literal key with a literal component, or with no component at all (which means core).
STRING_CALL_RE = re.compile(
    r"\b(?:get_string|lang_string|getString)\(\s*(['\"])([\w:.-]+)\1\s*"
    r"(?:,\s*(['\"])(\w*)\3\s*(?=[,)])|(?=\)))")
TEMPLATE_STRING_RE = re.compile(
    r"\{\{#\s*(?:str|cleanstr)\s*\}\}\s*([\w:.-]+)\s*"
    r"(?:,\s*(\w*)\s*(?=,|\{\{/\s*(?:str|cleanstr))|(?=\{\{/\s*(?:str|cleanstr)))")
MUSTACHE_COMMENT_RE = re.compile(r"\{\{!.*?\}\}", re.S)
# String literals are matched too, so comment markers inside them are kept.
JS_TOKEN_RE = re.compile(
    r"""(?P<string>'(?:[^'\\\n]|\\.)*'|"(?:[^"\\\n]|\\.)*"|`(?:[^`\\]|\\.)*`)|(?P<comment>/\*.*?\*/|//[^\n]*)""",
    re.S,
)


# Core reads these from langconfig when no component is given (string_manager_standard).
LANGCONFIG_REDIRECT_PREFIX = "strftime"


def blank(match: re.Match) -> str:
    """Replace matched text by spaces, keeping line breaks."""
    return blank_text(match.group(0))


def strip_js_comments(source: str) -> str:
    """JavaScript source without comments; length and line breaks are kept."""
    return JS_TOKEN_RE.sub(lambda match: blank(match) if match.group("comment") else match.group(0), source)


def plugin_lang_file(plugin: Plugin) -> str:
    """lang/en file of the plugin; activity modules use their plain name."""
    base = plugin.name if plugin.plugintype == "mod" else plugin.component
    return f"lang/en/{base}.php"


def lang_leftover(code: str) -> Optional[int]:
    """Index of the first character of comment-free code that is not part of the header or a string definition."""
    match = re.search(r"\S", LANG_HEADER_RE.sub(blank, STRING_ASSIGN_RE.sub(blank, code)))
    return match.start() if match else None


def defined_strings(code: str) -> Set[str]:
    """String IDs defined in comment-free code of a language file."""
    return {match.group(2) for match in STRING_DEF_RE.finditer(code)}


def plugin_and_subplugins(plugin: Plugin) -> List[Plugin]:
    """The plugin followed by every subplugin it ships."""
    found: Dict[Path, Plugin] = {}
    for rel in code_files(plugin):
        if rel.endswith("/version.php"):
            owner = owning_plugin(plugin, rel)
            if owner is not plugin:
                found[owner.root] = owner
    return [plugin] + list(found.values())


def used_strings(plugin: Plugin) -> List[Tuple[str, str, str, int]]:
    """(key, component, file, line) for every literal string use; '' is a core component."""
    uses = []
    for rel in code_files(plugin):
        if "lang" in PurePosixPath(rel).parts[:-1]:
            continue
        code = plugin.code(rel)
        masked = mask_php_strings(code)
        for match in STRING_CALL_RE.finditer(code):
            if masked[match.start()] == " ":
                continue  # Inside a string or inline HTML.
            # Without a component, a method of the same name may be something else.
            if match.group(4) is None and not is_global_call(masked, match.start()):
                continue
            uses.append((match.group(2), match.group(4) or "", rel, line_of(code, match.start())))
    for rel in own_files(plugin, ".js"):
        if "/amd/src/" not in "/" + rel:
            continue
        code = strip_js_comments(plugin.read(rel))
        for match in STRING_CALL_RE.finditer(code):
            if match.group(4) is not None:
                uses.append((match.group(2), match.group(4), rel, line_of(code, match.start())))
    for rel in own_files(plugin, ".mustache"):
        text = MUSTACHE_COMMENT_RE.sub(blank, plugin.read(rel))
        for match in TEMPLATE_STRING_RE.finditer(text):
            uses.append((match.group(1), match.group(2) or "", rel, line_of(text, match.start())))
    return uses


def core_strings(moodle: Path, component: str) -> Optional[Set[str]]:
    """String IDs of a core component, for Moodle up to 5.0 and 5.1+ (public/); None if unknown."""
    if component != "core" and not component.startswith("core_"):
        return None
    filename = "moodle.php" if component == "core" else component[len("core_"):] + ".php"
    for base in (moodle / "public" / "lang" / "en", moodle / "lang" / "en"):
        path = base / filename
        if path.is_file():
            return defined_strings(strip_php_comments(path.read_text(encoding="utf-8", errors="replace")))
    return None


def check_lang(plugin: Plugin) -> List[Finding]:
    """LANG_ONLY_EN, LANG_DATA_ONLY, LANG_UNDEFINED."""
    findings = []
    known: Dict[str, Optional[Set[str]]] = {}
    for part in plugin_and_subplugins(plugin):
        folder = PurePosixPath(part.root.relative_to(plugin.root).as_posix())
        lang_dir = part.root / "lang"
        if lang_dir.is_dir():
            for sub in sorted(lang_dir.iterdir()):
                if sub.is_dir() and sub.name != "en":
                    findings.append(Finding(
                        REQUIRED, "LANG_ONLY_EN", (folder / "lang" / sub.name).as_posix(), 1,
                        "Ship only English strings; other languages go to AMOS after approval.",
                    ))
        if not part.plugintype:
            continue  # No component; VERSION_REQUIRED reports this.
        rel = plugin_lang_file(part)
        code = part.code(rel) if part.exists(rel) else ""
        index = lang_leftover(code)
        if index is not None:
            findings.append(Finding(
                REQUIRED, "LANG_DATA_ONLY", (folder / rel).as_posix(), line_of(code, index),
                "Language files may only contain $string['id'] = 'value'; lines and comments.",
            ))
        known[part.component] = defined_strings(code)
        if part.plugintype == "mod":
            known[part.name] = known[part.component]
    for key, component, file, line in used_strings(plugin):
        if component == "" and key.startswith(LANGCONFIG_REDIRECT_PREFIX):
            continue
        component = "core" if component in ("", "moodle") else component
        if component not in known:
            known[component] = core_strings(plugin.moodle, component) if plugin.moodle else None
        strings = known[component]
        if strings is not None and key not in strings:
            findings.append(Finding(
                REQUIRED, "LANG_UNDEFINED", file, line, f"String '{key}' of '{component}' is used but not defined.",
            ))
    return findings


def php_strings(code: str) -> List[Tuple[int, str]]:
    """(offset, content) of every string and heredoc in comment-free PHP code."""
    found: List[Tuple[int, str]] = []

    def collect(match: re.Match) -> str:
        if match.group("heredoc") is not None:
            found.append((match.start("body"), match.group("body")))
        elif match.group("string") is not None:
            found.append((match.start("string") + 1, match.group("string")[1:-1]))
        return match.group(0)

    transform_php(code, collect, lambda text: text)
    return found


KEYFRAMES_RE = re.compile(r"@(-\w+-)?keyframes\b", re.I)
# Plugin types whose bare name is the class Moodle puts on the page.
BARE_CLASS_TYPES = {"format", "qbehaviour", "qtype"}


def css_namespaced(owner: Plugin, selector: str) -> bool:
    """Selector mentions the component, a path-*-name class or a class prefixed with the plugin name."""
    lower = selector.lower()
    name = re.escape(owner.name)
    return (
        owner.component in lower
        or bool(re.search("-" + name + r"(?![a-z0-9])", lower))
        or bool(re.search(r"[.#]" + name + r"[-_]", lower))
        or (owner.plugintype in BARE_CLASS_TYPES and bool(re.search(r"\." + name + r"(?![a-z0-9_-])", lower)))
    )


def css_selectors(css: str) -> List[Tuple[int, str]]:
    """(offset, selector list) of rules that are not nested inside another rule or in keyframes."""
    clean = re.sub(r"/\*.*?(?:\*/|\Z)", blank, css, flags=re.S)
    clean = re.sub(r""""(?:[^"\\\n]|\\.)*"|'(?:[^'\\\n]|\\.)*'""", blank, clean)
    found = []
    stack: List[bool] = []  # True for blocks whose children are top-level rules (@media, @supports).
    start = 0
    for index, char in enumerate(clean):
        if char not in "{};":
            continue
        if char == "{":
            prelude = clean[start:index]
            selector = prelude.strip()
            grouping = selector.startswith("@") and not KEYFRAMES_RE.match(selector)
            if selector and not selector.startswith("@") and all(stack):
                found.append((start + len(prelude) - len(prelude.lstrip()), selector))
            stack.append(grouping)
        elif char == "}" and stack:
            stack.pop()
        start = index + 1
    return found


def check_css(plugin: Plugin) -> List[Finding]:
    """CSS_NAMESPACE. Themes style the whole site and are skipped."""
    findings = []
    for rel in own_files(plugin, "styles.css"):
        if PurePosixPath(rel).name != "styles.css":
            continue
        owner = owning_plugin(plugin, rel)
        if not owner.plugintype or owner.plugintype == "theme":
            continue
        text = plugin.read(rel)
        for offset, selector in css_selectors(text):
            spans, _ = split_list(selector, 0)
            for begin, end in spans:
                # Same positions as the masked selector, but with strings intact.
                part = text[offset + begin:offset + end].strip()
                if part and not (css_namespaced(owner, part) or css_namespaced(plugin, part)):
                    findings.append(Finding(
                        REQUIRED, "CSS_NAMESPACE", rel, line_of(text, offset),
                        f"Selector '{part}' is not limited to the plugin.",
                    ))
    return findings


SQL_KEYWORD_RE = re.compile(r"\b(SELECT|UPDATE|DELETE|INSERT|FROM|WHERE|JOIN)\b")
SQL_PATTERNS = [
    (re.compile(r"\bLIMIT\s+[\d$:?{]"), "Raw LIMIT; use the limitfrom/limitnum parameters of the DML API."),
    (re.compile(r"\bILIKE\b"), "ILIKE only exists in PostgreSQL; use $DB->sql_like()."),
    (re.compile(r"\bGROUP_CONCAT\s*\("), "GROUP_CONCAT only exists in MySQL and MariaDB."),
    (re.compile(r"\bIF\s*\("), "IF() only exists in MySQL and MariaDB; use CASE WHEN."),
    (re.compile(r"\bNOW\s*\(\s*\)"), "NOW() depends on the database; pass time() as a parameter."),
]


def check_sql(plugin: Plugin) -> List[Finding]:
    """SQL_PORTABILITY, searched inside PHP strings only."""
    findings = []
    for rel in code_files(plugin):
        if "lang" in PurePosixPath(rel).parts[:-1]:
            continue
        code = plugin.code(rel)
        for offset, text in php_strings(code):
            hits = [(match.start(), message) for pattern, message in SQL_PATTERNS for match in pattern.finditer(text)]
            if "`" in text and SQL_KEYWORD_RE.search(text):
                hits.append((text.index("`"), "Backticks only work in MySQL and MariaDB."))
            findings += [
                Finding(RECOMMENDED, "SQL_PORTABILITY", rel, line_of(code, offset + position), message)
                for position, message in hits
            ]
    return findings


CONFIG_CALL_RE = re.compile(r"\b(get_config|set_config)\s*\(", re.I)
COMPONENT_LITERAL_RE = re.compile(r"""(['"])[a-z]+_[a-z0-9_]+\1""")
# Configuration areas of core that have no frankenstyle name.
CORE_CONFIG_AREAS = {"analytics", "backup", "core", "moodle", "moodlecalendar", "moodlecourse", "question", "restore"}
SETTING_RE = re.compile(r"""new\s+\\?(?:[\w\\]*\\)?(admin_setting_\w+)\s*\(\s*(['"])([^'"$]+)\2\s*(?=[,)])""")


def check_config(plugin: Plugin) -> List[Finding]:
    """CONFIG_COMPONENT."""
    findings = []
    for rel in code_files(plugin):
        code = plugin.code(rel)
        masked = mask_php_strings(code)
        owner = owning_plugin(plugin, rel)
        for match in CONFIG_CALL_RE.finditer(masked):
            if not is_global_call(masked, match.start()):
                continue
            spans, _ = split_list(masked, match.end())
            args = [code[begin:end].strip() for begin, end in spans]
            if not args[0].startswith(("'", '"')):
                continue
            line = line_of(code, match.start())
            if match.group(1).lower() == "get_config":
                own_name = owner.plugintype == "mod" and args[0][1:-1] == owner.name
                known = args[0][1:-1] in CORE_CONFIG_AREAS or COMPONENT_LITERAL_RE.fullmatch(args[0])
                if len(args) == 1 and not own_name and not known:
                    findings.append(Finding(
                        REQUIRED, "CONFIG_COMPONENT", rel, line,
                        "get_config() without a component reads the global configuration.",
                    ))
            elif len(args) == 2:
                findings.append(Finding(
                    REQUIRED, "CONFIG_COMPONENT", rel, line,
                    "set_config() without a component writes to the global configuration.",
                ))
        if PurePosixPath(rel).name != "settings.php" or not (owner.plugintype and owner.name):
            continue
        prefixes = [owner.component + "/"] + ([owner.name + "/"] if owner.plugintype == "mod" else [])
        for match in SETTING_RE.finditer(code):
            if match.group(1).endswith(("_heading", "_description")):
                continue
            if not match.group(3).startswith(tuple(prefixes)):
                findings.append(Finding(
                    REQUIRED, "CONFIG_COMPONENT", rel, line_of(code, match.start()),
                    f"Setting '{match.group(3)}' should be named '{owner.component}/...'.",
                ))
    return findings


CORE_MODULES = (
    "assign", "bigbluebuttonbn", "book", "chat", "choice", "data", "feedback", "folder", "forum", "glossary",
    "h5pactivity", "imscp", "label", "lesson", "lti", "page", "quiz", "resource", "scorm", "survey", "url",
    "wiki", "workshop",
)
# Subplugin types that need no declared dependency on the module they extend.
SUBPLUGIN_PARENTS = {
    "assignfeedback": "mod_assign", "assignsubmission": "mod_assign", "booktool": "mod_book",
    "datafield": "mod_data", "datapreset": "mod_data", "forumreport": "mod_forum", "ltiservice": "mod_lti",
    "ltisource": "mod_lti", "quiz": "mod_quiz", "quizaccess": "mod_quiz", "scormreport": "mod_scorm",
    "workshopallocation": "mod_workshop", "workshopeval": "mod_workshop", "workshopform": "mod_workshop",
}
SQL_CONTEXT_RE = re.compile(r"\b(select|from|join|update|insert|delete|where)\b", re.I)
SQL_TABLE_RE = re.compile(r"\{([a-z][a-z0-9_]*)\}")
DML_TABLE_RE = re.compile(r"""\$DB->\w+\(\s*(['"])([a-z][a-z0-9_]*)\1""")


def table_component(table: str) -> Optional[str]:
    """Component that owns a table, for tables of standard activity modules and the standard log."""
    if table == "logstore_standard_log":
        return "logstore_standard"
    for module in CORE_MODULES:
        if table == module or table.startswith(module + "_"):
            return "mod_" + module
    return None


def declared_dependencies(source: str) -> Set[str]:
    """Components listed in $plugin->dependencies."""
    match = re.search(r"\$plugin->dependencies\s*=\s*(?:\[|array\s*\()(.*?)(?:\]|\))\s*;", source, re.S)
    return set(re.findall(r"""['"](\w+)['"]\s*=>""", match.group(1))) if match else set()


def used_tables(code: str) -> List[Tuple[int, str]]:
    """(offset, table) from {table} placeholders in SQL strings and from $DB->method('table') calls."""
    uses = [(match.start(2), match.group(2)) for match in DML_TABLE_RE.finditer(code)]
    for offset, text in php_strings(code):
        if SQL_CONTEXT_RE.search(text):
            uses += [(offset + match.start(), match.group(1)) for match in SQL_TABLE_RE.finditer(text)]
    return sorted(uses)


def check_dependencies(plugin: Plugin) -> List[Finding]:
    """DEPENDENCIES."""
    satisfied = declared_dependencies(plugin.version_php) | {plugin.component}
    satisfied.add(SUBPLUGIN_PARENTS.get(plugin.plugintype, ""))
    findings = []
    for rel in code_files(plugin):
        code = plugin.code(rel)
        for offset, table in used_tables(code):
            component = table_component(table)
            if component and component not in satisfied and not table_allowed(plugin, table):
                satisfied.add(component)  # Report each missing dependency once.
                findings.append(Finding(
                    RECOMMENDED, "DEPENDENCIES", rel, line_of(code, offset),
                    f"Table '{table}' belongs to {component}; declare it in $plugin->dependencies.",
                ))
    return findings


CHECKS: List[Callable[[Plugin], List[Finding]]] = [
    check_version, check_global_names, check_db_tables, check_security, check_privacy, check_licence,
    check_lang, check_css, check_sql, check_config, check_dependencies,
]


def sort_findings(findings: List[Finding]) -> List[Finding]:
    """Blockers first, then by ID, file and line."""
    return sorted(findings, key=lambda f: (LEVELS.index(f.level), f.id, f.file, f.line))


def run_checks(plugin: Plugin) -> List[Finding]:
    """Run every registered check."""
    findings: List[Finding] = []
    for check in CHECKS:
        findings.extend(check(plugin))
    return sort_findings(findings)


JUNK_RE = re.compile(
    r"(?:^|/)(__MACOSX|\.DS_Store|\.git|\.github|\.gitlab-ci\.yml|\.travis\.yml|\.vscode|\.idea|\.claude"
    r"|CLAUDE\.md|AGENTS\.md|\.cursor|\.superpowers|phpunit\.xml|\.moodle-plugin-ci\.yml|\.phpmd\.xml)(?:/|$)"
)


def check_zip(zip_path: Path, moodle: Optional[Path]) -> List[Finding]:
    """PACKAGE_ROOT, PACKAGE_JUNK and every plugin check on the unpacked package."""
    if not zipfile.is_zipfile(zip_path):
        raise UsageError(f"Not a ZIP file: {zip_path}")
    findings: List[Finding] = []
    with zipfile.ZipFile(zip_path) as archive, tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp).resolve()
        reported: Set[str] = set()
        for name in archive.namelist():
            match = JUNK_RE.search(name)
            if match and match.group(1) not in reported:
                reported.add(match.group(1))
                findings.append(Finding(
                    REQUIRED, "PACKAGE_JUNK", name, 1, f"'{match.group(1)}' does not belong in the release package.",
                ))
        roots = sorted({name.split("/", 1)[0] for name in archive.namelist() if name and not name.startswith("__MACOSX")})
        for info in archive.infolist():
            target = (base / info.filename).resolve()
            if info.is_dir() or not str(target).startswith(str(base) + os.sep):
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(archive.read(info))
        root = base / roots[0] if len(roots) == 1 else None
        if root is None or not root.is_dir():
            findings.append(Finding(
                BLOCKER, "PACKAGE_ROOT", ".", 1,
                f"The package needs exactly one top-level folder named after the plugin; found: {', '.join(roots) or 'nothing'}.",
            ))
            return sort_findings(findings)
        if not (root / "version.php").is_file():
            findings.append(Finding(
                BLOCKER, "PACKAGE_ROOT", ".", 1, f"No version.php in the top-level folder '{root.name}'.",
            ))
            return sort_findings(findings)
        plugin = load_plugin(root, moodle)
        if plugin.component and root.name != plugin.name:
            findings.append(Finding(
                BLOCKER, "PACKAGE_ROOT", ".", 1, f"Top-level folder '{root.name}' must be '{plugin.name}'.",
            ))
        findings.extend(run_checks(plugin))
    return sort_findings(findings)


def limits(moodle: Optional[Path]) -> List[str]:
    """Known limits, printed at the end of every report."""
    notes = [
        "The checks use text patterns. Expect some false alarms and some missed cases.",
        "Access checks, privacy statements and plugin logic need a human review.",
    ]
    if moodle is None:
        notes.append("Without --moodle, only the plugin's own language strings are checked.")
    return notes


def render_markdown(findings: List[Finding], target: str, moodle: Optional[Path]) -> str:
    """Human-readable report."""
    counts = {level: sum(1 for f in findings if f.level == level) for level in LEVELS}
    lines = [
        f"# Marketplace check: {target}",
        "",
        f"Guidelines summary as of {GUIDELINES_DATE}.",
        "",
        f"Blockers: {counts[BLOCKER]} · Required: {counts[REQUIRED]} · Recommended: {counts[RECOMMENDED]}",
    ]
    for level, title in ((BLOCKER, "Blockers"), (REQUIRED, "Required"), (RECOMMENDED, "Recommended")):
        items = [f for f in findings if f.level == level]
        if items:
            lines += ["", f"## {title}", ""]
            lines += [f"- `{f.id}` {f.file}:{f.line} — {f.message}" for f in items]
    lines += ["", "## Limits", ""] + [f"- {note}" for note in limits(moodle)]
    return "\n".join(lines) + "\n"


def main(argv: Optional[List[str]] = None) -> int:
    """Command line entry point."""
    parser = argparse.ArgumentParser(description="Check a Moodle plugin against the Marketplace guidelines.")
    parser.add_argument("plugin", nargs="?", help="plugin directory")
    parser.add_argument("--zip", help="release ZIP to check instead of a directory")
    parser.add_argument("--moodle", help="Moodle source directory, enables core string checks")
    parser.add_argument("--json", action="store_true", help="print findings as JSON")
    args = parser.parse_args(argv)
    moodle = Path(args.moodle) if args.moodle else None
    try:
        if args.zip:
            target = args.zip
            findings = check_zip(Path(args.zip), moodle)
        elif args.plugin:
            target = args.plugin
            findings = run_checks(load_plugin(Path(args.plugin), moodle))
        else:
            raise UsageError("Give a plugin directory or --zip <file>.")
    except (UsageError, OSError, zipfile.BadZipFile, RuntimeError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps([asdict(f) for f in findings], indent=2))
    else:
        print(render_markdown(findings, target, moodle), end="")
    return 1 if any(f.level == BLOCKER for f in findings) else 0


if __name__ == "__main__":
    sys.exit(main())
