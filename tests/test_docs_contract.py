#!/usr/bin/env python3
"""Documentation contract gate.

Verifies three things stay in lockstep:
1. tests/fixtures/selector_contract.json still carries every frozen value.
2. Every documentation file documents those frozen values and no stale ones.
3. index.html actually implements the documented frozen values.

Exit code 0 only when all three agree. Any drift, stale value, or missing
documentation value fails loudly with a specific message.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONTRACT_PATH = ROOT / "tests" / "fixtures" / "selector_contract.json"
RUNTIME_PATH = ROOT / "index.html"

DOC_FILES = (
    "README.md",
    "NOTES.md",
    "RELEASE_STATUS.md",
    "docs/API_REFERENCE.md",
    "docs/ARCHITECTURE.md",
    "docs/CHANGELOG.md",
    "docs/CHAOS_ENGINE.md",
    "docs/CONTRIBUTING.md",
    "docs/DATA_MODEL.md",
    "docs/EXTENSION_DEVELOPERS.md",
    "docs/FAQ.md",
    "docs/RELEASE_CHECKLIST.md",
    "docs/SECURITY_DEFENSE.md",
    "docs/SELECTORS_GUIDE.md",
    "docs/SHORTCUTS.md",
    "docs/TESTING_STRATEGIES.md",
    "docs/VERIFICATION.md",
)

DATA_QA_VALUES = (
    "dynamic-target-btn",
    "dynamic-target-input",
    "secret-target-slot",
    "profile-form",
    "profile-name",
    "profile-email",
    "profile-submit",
    "form-status",
    "event-log",
    "event-log-row",
    "event-log-filter-channel",
    "event-log-search",
    "event-log-copy",
    "event-log-size-toggle",
)

ELEMENT_IDS = (
    "secret-target-btn",
    "demo-modal",
    "demo-modal-title",
    "event-log",
    "event-log-filter-channel",
    "event-log-search",
    "event-log-copy",
    "event-log-size-toggle",
    "route-heading",
    "route-announcer",
)

EVENT_NAMES = ("shadow-node-interact", "sandbox-form-submit", "sandbox-form-ack")
SHADOW_DETAIL_KEYS = ("nodeId", "action", "valueLength", "trusted")
ENVELOPE_SOURCES = ("parent", "sandbox-frame")
PAYLOAD_KEYS = ("fieldName", "valueLength", "submittedAt", "requestId", "accepted", "reason")
ACK_REASONS = ("accepted", "validation_error", "malformed", "unexpected_source")

ROUTES = ("dashboard", "analytics", "settings", "unknown")
HASH_URLS = ("#/dashboard", "#/analytics", "#/settings")
UNKNOWN_HASH_URLS = ("#/<unknown>", "#/<route>", "#/{route}", "#/unknown")
ROUTE_TITLES = (
    "Dashboard - Northstar Workspace",
    "Analytics - Northstar Workspace",
    "Settings - Northstar Workspace",
    "Page not found - Northstar Workspace",
)

TRUST_CODES = (
    "ERR_TRUST_SYNTHETIC_SETTER",
    "ERR_TRUST_UNTRUSTED_EVENT",
    "ERR_TRUST_CADENCE",
    "OK_TRUSTED_INPUT",
)
FORM_CODES = ("ERR_PROFILE_NAME_REQUIRED", "ERR_PROFILE_EMAIL_INVALID", "OK_PROFILE_SAVED")
FORM_STATES = ("idle", "loading", "success", "validation_error")
LOG_CHANNELS = ("dom", "shadow", "iframe", "route", "chaos", "error")
LOG_ENTRY_KEYS = ("seq", "ts", "channel", "type", "target", "detail", "trusted")
CHAOS_ACTIONS = ("popup", "mutate", "shield")
GLOBALS = (
    "window.__QA_LOG",
    "window.__QA_ROUTE_STATE",
    "window.__QA_TRUST_ERROR_CODES",
    "window.chaos",
)

TIMING_ASSERTIONS = (
    (3000, ("secret", "inject"), "secret button injection timing"),
    (8000, ("modal", "dismiss"), "modal auto-dismiss timing"),
    (300, ("profile", "submit", "loading"), "profile submit loading timing"),
    (250, ("buffer", "capacity", "entries", "log"), "event log ring buffer capacity"),
    (50, ("cadence", "trust"), "trust input cadence threshold"),
)

TIMING_KEYS = {
    "secretinjectionms": 3000,
    "modalautodismissms": 8000,
    "profilesubmitloadingms": 300,
    "timingtolerancems": 250,
    "cadencethresholdms": 50,
    "ringbuffercapacity": 250,
}

ARIA_TOKENS = (
    "combobox",
    "listbox",
    "option",
    "dialog",
    "aria-expanded",
    "aria-activedescendant",
    "aria-selected",
    "aria-modal",
    "aria-labelledby",
    "aria-live",
)

FORBIDDEN_DOC_CHARS = ("\u2014", "\u2013")
LEGACY_DOC_MARKERS = ("lab rabbit", "Cara Menjalankan", "Daftar Tantangan")
INDONESIAN_MARKERS = (
    "yang",
    "untuk",
    "dengan",
    "adalah",
    "tombol",
    "halaman",
    "pengujian",
    "tantangan",
    "jalankan",
)

STALE_HASH_ROUTE = re.compile(r"#/(<[a-z]+>|\{[a-z]+\}|[A-Za-z0-9_.\-]+)")
DOCUMENTED_DATA_QA = re.compile(r"data-qa\s*=\s*['\"]?([A-Za-z0-9_-]+)")
DOCUMENTED_CODE = re.compile(r"\b(?:ERR|OK)_[A-Z0-9_]+\b")
DOCUMENTED_REPO_PATH = re.compile(r"(?:docs|tests)/[A-Za-z0-9_./-]+\.(?:md|py|sh|json)")
EMOJI_RANGES = ((0x1F000, 0x1FAFF), (0xFE0F, 0xFE0F))


class Report:
    def __init__(self) -> None:
        self.checks = 0
        self.failures: list[str] = []

    def check(self, label: str, condition: bool, message: str = "") -> None:
        self.checks += 1
        if not condition:
            self.failures.append(f"{label}: {message}" if message else label)

    def equal(self, label: str, found, expected) -> None:
        self.check(label, found == expected, f"expected {expected!r}, found {found!r}")


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text)


def normalize_key(key: str) -> str:
    return re.sub(r"[^a-z0-9]", "", key.lower())


def number_pattern(number: int) -> re.Pattern:
    digits = str(number)
    grouped = "{:,}".format(number)
    return re.compile(r"(?<![\d.])(?:%s|%s)(?![\d])" % (re.escape(digits), re.escape(grouped)))


def has_number(text: str, number: int) -> bool:
    return bool(number_pattern(number).search(text))


def number_near(text: str, number: int, keywords: tuple, window: int = 400) -> bool:
    for match in number_pattern(number).finditer(text):
        segment = text[max(0, match.start() - window): match.end() + window].lower()
        if any(keyword.lower() in segment for keyword in keywords):
            return True
    return False


def title_pattern(title: str) -> re.Pattern:
    parts = [re.escape(part) for part in title.split(" - ")]
    return re.compile(r"\s*-\s*".join(parts))


def attr_pattern(attr: str, value: str) -> re.Pattern:
    escaped = re.escape(value)
    return re.compile(
        r"%s\s*=\s*\\?[\"']%s\\?[\"']" % (re.escape(attr), escaped)
        + r"|setAttribute\(\s*[\"']%s[\"']\s*,\s*[\"']%s[\"']" % (re.escape(attr), escaped)
        + r"|getElementById\(\s*[\"']%s[\"']" % escaped
        + r"|querySelector(?:All)?\(\s*[\"']#%s[\"']" % escaped
    )


def walk(node, path=()):
    if isinstance(node, dict):
        for key, value in node.items():
            yield from walk(value, path + (str(key),))
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield from walk(value, path + (str(index),))
    else:
        yield path, node


def walk_mappings(node):
    if isinstance(node, dict):
        yield node
        for value in node.values():
            yield from walk_mappings(value)
    elif isinstance(node, list):
        for value in node:
            yield from walk_mappings(value)


def find_named(contract, names: set):
    values = []
    for mapping in walk_mappings(contract):
        for key, value in mapping.items():
            if normalize_key(key) in names:
                values.append(value)
    return values


def contract_scalars(contract):
    paths = list(walk(contract))
    strings = {value for _, value in paths if isinstance(value, str)}
    numbers = {value for _, value in paths if isinstance(value, (int, float)) and not isinstance(value, bool)}
    return strings, numbers


def documented_commands(docs: dict) -> str:
    return "\n".join(docs.values())


def check_contract(contract, report: Report) -> None:
    strings, numbers = contract_scalars(contract)
    required_strings = (
        DATA_QA_VALUES
        + ELEMENT_IDS
        + EVENT_NAMES
        + SHADOW_DETAIL_KEYS
        + ENVELOPE_SOURCES
        + PAYLOAD_KEYS
        + ACK_REASONS
        + ROUTES
        + HASH_URLS
        + ROUTE_TITLES
        + TRUST_CODES
        + FORM_CODES
        + FORM_STATES
        + LOG_CHANNELS
        + LOG_ENTRY_KEYS
        + CHAOS_ACTIONS
        + GLOBALS
        + ("Alt+Shift+Q", "KeyQ", "qaOverlay", "qa", "open", "closed")
        + ARIA_TOKENS
    )
    for value in required_strings:
        report.check(
            f"contract value {value!r}",
            value in strings,
            "selector_contract.json is missing this frozen value",
        )

    for value in (1, 3000, 8000, 300, 250, 50):
        report.check(
            f"contract number {value}",
            value in numbers,
            "selector_contract.json is missing this frozen numeric constant",
        )

    for key, expected in TIMING_KEYS.items():
        found = find_named(contract, {key})
        if found:
            flat = [item for item in found if isinstance(item, (int, float)) and not isinstance(item, bool)]
            report.check(
                f"contract timing {key}",
                any(int(item) == expected for item in flat),
                f"expected {expected} under {key}, found {found!r}",
            )
        else:
            report.check(
                f"contract timing {key}",
                expected in numbers,
                f"no {key} entry and {expected} is absent from the contract",
            )

    enabled_values = find_named(contract, {"enabled", "defaultenabled", "defaultstate"})
    report.check(
        "contract chaos default",
        bool(enabled_values) and any(value is False for value in enabled_values if isinstance(value, bool)),
        "chaos enabled flag must default to false",
    )

    repeat_values = find_named(contract, {"repeat"})
    report.check(
        "contract QA repeat",
        bool(repeat_values) and all(value is False for value in repeat_values if isinstance(value, bool)),
        "shortcut repeat must be false",
    )


def check_docs(docs: dict, report: Report) -> None:
    corpus = "\n".join(docs.values())
    normalized = normalize(corpus)
    lowered = normalized.lower()

    for value in DATA_QA_VALUES:
        report.check(f"docs data-qa {value}", value in normalized, "data-qa value is not documented")
    for value in ELEMENT_IDS:
        report.check(f"docs id {value}", value in normalized, "element id is not documented")
    for value in EVENT_NAMES:
        report.check(f"docs event {value}", value in normalized, "event name is not documented")
    for value in SHADOW_DETAIL_KEYS:
        report.check(f"docs shadow detail key {value}", value in normalized, "shadow detail key is not documented")
    for value in ENVELOPE_SOURCES:
        report.check(f"docs envelope source {value}", value in normalized, "postMessage source is not documented")
    for value in PAYLOAD_KEYS:
        report.check(f"docs payload key {value}", value in normalized, "postMessage payload key is not documented")
    for value in ACK_REASONS:
        report.check(f"docs ack reason {value}", value in normalized, "acknowledgement reason is not documented")
    for value in ROUTES:
        report.check(f"docs route name {value}", value in normalized, "route name is not documented")
    for value in HASH_URLS:
        report.check(f"docs hash url {value}", value in normalized, "hash route url is not documented")
    report.check(
        "docs unknown hash url",
        any(item in normalized for item in UNKNOWN_HASH_URLS),
        "unknown-route fallback url is not documented",
    )
    for title in ROUTE_TITLES:
        report.check(
            f"docs route title {title!r}",
            bool(title_pattern(title).search(normalized)),
            "document title is not documented",
        )
    for value in TRUST_CODES + FORM_CODES:
        report.check(f"docs error code {value}", value in normalized, "machine error code is not documented")
    for value in FORM_STATES:
        report.check(f"docs form state {value}", value in normalized, "form state is not documented")
    for value in LOG_CHANNELS:
        report.check(f"docs log channel {value}", value in normalized, "log channel is not documented")
    for value in LOG_ENTRY_KEYS:
        report.check(f"docs log entry key {value}", value in normalized, "log entry key is not documented")
    for value in CHAOS_ACTIONS:
        report.check(f"docs chaos action {value}", value in normalized, "chaos action is not documented")
    for value in GLOBALS:
        report.check(f"docs global {value}", value in normalized, "runtime global is not documented")
    for value in ARIA_TOKENS:
        report.check(f"docs aria {value}", value in normalized, "ARIA contract token is not documented")

    report.check("docs public log global", "__QA_LOG" in normalized, "window.__QA_LOG is not documented")
    report.check("docs route state global", "__QA_ROUTE_STATE" in normalized, "route state mirror is not documented")
    report.check("docs trust global", "__QA_TRUST_ERROR_CODES" in normalized, "trust error enum is not documented")

    for number, keywords, label in TIMING_ASSERTIONS:
        report.check(
            f"docs timing {label}",
            number_near(normalized, number, keywords),
            f"{number} is not documented near any of {keywords}",
        )

    report.check("docs QA query reveal", "qa=1" in normalized, "?qa=1 reveal mechanism is not documented")
    report.check("docs QA shortcut", "Alt+Shift+Q" in normalized, "QA shortcut is not documented")
    report.check("docs QA shortcut key code", "KeyQ" in normalized, "shortcut key code is not documented")
    report.check("docs QA dataset key", "qaOverlay" in normalized, "qaOverlay dataset key is not documented")
    report.check("docs QA dataset values", "open" in normalized and "closed" in normalized, "open and closed states are not documented")
    report.check(
        "docs chaos enabled default",
        bool(re.search(r"enabled[^.\n]{0,120}(false|disabled)", lowered)) or bool(re.search(r"(false|disabled)[^.\n]{0,120}enabled", lowered)),
        "chaos enabled flag default is not documented as false",
    )
    report.check(
        "docs event log role",
        bool(re.search(r"role[^.\n]{0,60}log", lowered)),
        "event log role is not documented",
    )
    report.check(
        "docs redaction policy",
        bool(re.search(r"redact|mask", lowered)),
        "event log redaction policy is not documented",
    )
    report.check("docs file protocol", "file://" in normalized, "file:// launch is not documented")
    report.check("docs pushState", "pushState" in normalized, "pushState routing is not documented")
    report.check("docs popstate", "popstate" in normalized, "popstate routing is not documented")
    report.check("docs hashchange", "hashchange" in normalized, "hashchange routing is not documented")

    readme = normalize(docs.get("README.md", ""))
    report.check("README test command", "bash tests/run_tests.sh" in readme, "README must document bash tests/run_tests.sh")
    report.check(
        "README docs contract command",
        "python3 tests/test_docs_contract.py" in readme,
        "README must document the documentation contract test command",
    )
    report.check(
        "README brand",
        "Northstar Workspace" in readme,
        "README must describe the product brand",
    )
    report.check(
        "docs contract command present",
        "python3 tests/test_docs_contract.py" in normalized,
        "the documentation contract command is not documented anywhere",
    )

    seen_paths = set()
    for token in DOCUMENTED_REPO_PATH.findall(corpus):
        cleaned = token.rstrip(".,;)")
        if cleaned in seen_paths:
            continue
        seen_paths.add(cleaned)
        report.check(
            f"docs referenced path {cleaned}",
            (ROOT / cleaned).exists(),
            "documented repository path does not exist",
        )

    documented_data_qa = set(DOCUMENTED_DATA_QA.findall(corpus))
    stale_data_qa = sorted(documented_data_qa - set(DATA_QA_VALUES))
    report.check(
        "docs stale data-qa values",
        not stale_data_qa,
        f"documented data-qa values are not in the frozen contract: {stale_data_qa}",
    )

    documented_codes = set(DOCUMENTED_CODE.findall(corpus))
    stale_codes = sorted(documented_codes - set(TRUST_CODES + FORM_CODES))
    report.check(
        "docs stale error codes",
        not stale_codes,
        f"documented machine codes are not in the frozen contract: {stale_codes}",
    )

    allowed_routes = {"dashboard", "analytics", "settings", "unknown", "<unknown>", "<route>", "{route}"}
    documented_routes = {match.group(1) for match in STALE_HASH_ROUTE.finditer(corpus)}
    stale_routes = sorted(documented_routes - allowed_routes)
    report.check(
        "docs stale hash routes",
        not stale_routes,
        f"documented hash routes are not in the frozen contract: {stale_routes}",
    )

    forbidden_chars = [char for char in FORBIDDEN_DOC_CHARS if char in corpus]
    report.check(
        "docs forbidden dash characters",
        not forbidden_chars,
        "documentation contains em dash or en dash characters",
    )

    emoji_hits = sorted({
        char for char in corpus
        if any(low <= ord(char) <= high for low, high in EMOJI_RANGES)
    })
    report.check("docs emoji free", not emoji_hits, f"documentation contains emoji characters: {emoji_hits}")

    legacy_hits = [marker for marker in LEGACY_DOC_MARKERS if marker in corpus]
    report.check("docs legacy markers", not legacy_hits, f"documentation still contains legacy markers: {legacy_hits}")

    indonesian_hits = [
        marker for marker in INDONESIAN_MARKERS
        if re.search(r"\b%s\b" % re.escape(marker), lowered)
    ]
    report.check(
        "docs english only",
        not indonesian_hits,
        f"documentation contains non-English tier words: {indonesian_hits}",
    )


def check_runtime(runtime: str, report: Report) -> None:
    report.check("runtime index.html present", bool(runtime), "index.html is missing or empty")
    if not runtime:
        return

    for value in DATA_QA_VALUES:
        report.check(
            f"runtime data-qa {value}",
            bool(attr_pattern("data-qa", value).search(runtime)),
            "data-qa value is not implemented in index.html",
        )
    for value in ELEMENT_IDS:
        report.check(
            f"runtime id {value}",
            bool(attr_pattern("id", value).search(runtime)),
            "element id is not implemented in index.html",
        )
    for value in EVENT_NAMES:
        report.check(f"runtime event {value}", value in runtime, "event name is not dispatched in index.html")
    for value in ENVELOPE_SOURCES:
        report.check(f"runtime envelope source {value}", value in runtime, "postMessage source value is absent")
    for value in PAYLOAD_KEYS:
        report.check(f"runtime payload key {value}", value in runtime, "postMessage payload key is absent")
    for value in ACK_REASONS:
        report.check(
            f"runtime ack reason {value}",
            bool(re.search(r"[\"']%s[\"']" % re.escape(value), runtime)),
            "ack reason enum value is not a machine string in index.html",
        )
    for value in TRUST_CODES + FORM_CODES:
        report.check(
            f"runtime error code {value}",
            bool(re.search(r"[\"']%s[\"']" % re.escape(value), runtime)),
            "machine error code is not exposed by index.html",
        )
    for value in FORM_STATES:
        report.check(
            f"runtime form state {value}",
            bool(re.search(r"[\"']%s[\"']" % re.escape(value), runtime)),
            "form state value is not implemented in index.html",
        )
    for value in LOG_CHANNELS:
        report.check(
            f"runtime log channel {value}",
            bool(re.search(r"[\"']%s[\"']" % re.escape(value), runtime)),
            "log channel value is not implemented in index.html",
        )
    for value in LOG_ENTRY_KEYS:
        report.check(f"runtime log entry key {value}", value in runtime, "log entry field is absent")
    for value in CHAOS_ACTIONS:
        report.check(
            f"runtime chaos action {value}",
            bool(re.search(r"[\"']%s[\"']" % re.escape(value), runtime)),
            "chaos action is not exposed in index.html",
        )
    for value in HASH_URLS:
        report.check(f"runtime hash url {value}", value in runtime, "hash route is not implemented")
    report.check(
        "runtime unknown route",
        "Page not found" in runtime and "unknown" in runtime,
        "unknown-route fallback view is not implemented",
    )
    for title in ROUTE_TITLES:
        prefix = title.split(" - ")[0]
        report.check(
            f"runtime route title {title!r}",
            title in runtime or (prefix in runtime and "Northstar Workspace" in runtime),
            "document title is not implemented for this route",
        )

    report.check(
        "runtime log global",
        "__QA_LOG" in runtime,
        "window.__QA_LOG is not exposed",
    )
    report.check(
        "runtime route state global",
        "__QA_ROUTE_STATE" in runtime,
        "window.__QA_ROUTE_STATE is not exposed",
    )
    report.check(
        "runtime trust global",
        "__QA_TRUST_ERROR_CODES" in runtime,
        "window.__QA_TRUST_ERROR_CODES is not exposed",
    )
    report.check(
        "runtime chaos global",
        bool(re.search(r"window\.chaos|window\[[\"']chaos[\"']\]", runtime)),
        "window.chaos is not exposed",
    )

    report.check("runtime pushState", "pushState" in runtime, "pushState routing is not implemented")
    report.check("runtime popstate", "popstate" in runtime, "popstate listener is not implemented")
    report.check("runtime hashchange", "hashchange" in runtime, "hashchange listener is not implemented")
    report.check(
        "runtime QA overlay dataset",
        bool(re.search(r"qaOverlay|data-qa-overlay|qa-overlay", runtime)),
        "qaOverlay dataset state is not implemented",
    )
    report.check(
        "runtime QA overlay states",
        bool(re.search(r"[\"']open[\"']", runtime)) and bool(re.search(r"[\"']closed[\"']", runtime)),
        "qaOverlay open and closed states are not implemented",
    )
    report.check(
        "runtime QA query reveal",
        "qa=1" in runtime
        or bool(re.search(r"searchParams\.get\(\s*[\"']qa[\"']", runtime))
        or bool(re.search(r"URLSearchParams", runtime)),
        "the ?qa=1 reveal mechanism is not implemented",
    )
    report.check("runtime QA shortcut", "Alt+Shift+Q" in runtime, "QA shortcut label is not implemented")
    report.check("runtime QA shortcut key", "KeyQ" in runtime, "shortcut key code is not implemented")
    for modifier in ("altKey", "shiftKey", "ctrlKey", "metaKey"):
        report.check(f"runtime shortcut modifier {modifier}", modifier in runtime, "shortcut modifier guard is absent")
    report.check(
        "runtime shortcut repeat guard",
        bool(re.search(r"repeat", runtime)),
        "shortcut repeat guard is absent",
    )
    report.check(
        "runtime document element dataset",
        "documentElement" in runtime,
        "documentElement dataset toggling is not implemented",
    )

    for attr, value in (
        ("role", "combobox"),
        ("role", "listbox"),
        ("role", "option"),
        ("role", "dialog"),
        ("role", "log"),
        ("aria-labelledby", "demo-modal-title"),
    ):
        report.check(
            f"runtime attribute {attr}={value}",
            bool(attr_pattern(attr, value).search(runtime)),
            "ARIA attribute is not implemented",
        )
    for attr in ("aria-expanded", "aria-activedescendant", "aria-selected", "aria-live"):
        report.check(
            f"runtime attribute {attr}",
            attr in runtime,
            "ARIA state attribute is not implemented",
        )
    report.check(
        "runtime modal aria-modal",
        bool(re.search(r"aria-modal\s*=\s*\\?[\"']true", runtime)),
        "aria-modal true is not implemented on the modal",
    )
    report.check(
        "runtime form status live region",
        bool(re.search(r"form-status", runtime)) and "aria-live" in runtime,
        "profile form status live region is not implemented",
    )

    for number, keywords, label in TIMING_ASSERTIONS[:2]:
        report.check(
            f"runtime timing {label}",
            has_number(runtime, number),
            f"{number} is not present in index.html",
        )
    report.check(
        "runtime timing tolerance",
        has_number(runtime, 250),
        "ring buffer capacity 250 is not present in index.html",
    )
    report.check(
        "runtime cadence threshold",
        has_number(runtime, 50),
        "cadence threshold 50 is not present in index.html",
    )
    report.check(
        "runtime profile loading window",
        has_number(runtime, 300),
        "profile submit loading 300 is not present in index.html",
    )


def check_runner(report: Report) -> None:
    runner = ROOT / "tests" / "run_tests.sh"
    if not runner.exists():
        report.check("test runner present", False, "tests/run_tests.sh is missing")
        return
    content = runner.read_text(encoding="utf-8")
    report.check(
        "test runner includes documentation contract",
        "test_docs_contract.py" in content,
        "tests/run_tests.sh must execute the documentation contract suite",
    )
    report.check(
        "test runner includes offline audit",
        "audit_offline.py" in content,
        "tests/run_tests.sh must execute the offline audit",
    )


def main() -> int:
    report = Report()

    print("=======================================================")
    print("   DOCUMENTATION CONTRACT GATE                          ")
    print("=======================================================")
    print(f"Project root: {ROOT}")
    print(f"Contract:     {CONTRACT_PATH.relative_to(ROOT)}")
    print(f"Runtime:      {RUNTIME_PATH.relative_to(ROOT)}")
    print("-------------------------------------------------------")

    if not CONTRACT_PATH.exists():
        print(f"FAIL contract fixture missing: {CONTRACT_PATH.relative_to(ROOT)}")
        print("BLOCKED: documentation contract requires tests/fixtures/selector_contract.json")
        return 1

    try:
        contract = json.loads(CONTRACT_PATH.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        print(f"FAIL contract fixture is not valid JSON: {error}")
        return 1
    if not isinstance(contract, dict):
        print("FAIL contract fixture must be a JSON object")
        return 1

    docs = {}
    for relative in DOC_FILES:
        path = ROOT / relative
        if not path.exists():
            report.check(f"doc file {relative}", False, "documentation file is missing")
            docs[relative] = ""
            continue
        text = path.read_text(encoding="utf-8")
        report.check(f"doc file {relative}", bool(text.strip()), "documentation file is empty")
        docs[relative] = text

    runtime = RUNTIME_PATH.read_text(encoding="utf-8") if RUNTIME_PATH.exists() else ""

    check_contract(contract, report)
    check_docs(docs, report)
    check_runtime(runtime, report)
    check_runner(report)

    print(f"Executed {report.checks} documentation contract assertions")
    print("-------------------------------------------------------")
    if report.failures:
        print(f"FAILURES ({len(report.failures)}):")
        for failure in report.failures[:60]:
            print(f"  - {failure}")
        if len(report.failures) > 60:
            print(f"  - ... and {len(report.failures) - 60} more failures")
        print("-------------------------------------------------------")
        print("DOCUMENTATION CONTRACT GATE FAILED")
        return 1

    print("ALL DOCUMENTATION CONTRACT ASSERTIONS PASSED")
    print("=======================================================")
    return 0


if __name__ == "__main__":
    sys.exit(main())
