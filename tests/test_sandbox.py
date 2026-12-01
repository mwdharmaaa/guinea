#!/usr/bin/env python3
"""
Frozen contract suite for the product shell: fixtures, schema and static markup.

This module also hosts the shared contract utilities that the sibling browser
suites import (fixture loading, deep contract lookup, JSON Schema subset
validation, the check runner and the frozen selector map). Every assertion is
derived from the build contract or from tests/fixtures/*.json, never from
invented runtime internals.
"""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
HTML_PATH = os.environ.get("SANDBOX_HTML_PATH") or os.path.join(ROOT, "index.html")
FIXTURE_DIR = os.environ.get("SANDBOX_FIXTURE_DIR") or os.path.join(HERE, "fixtures")

MISSING = object()

# Frozen by the build contract. The fixture must document every literal below.
FROZEN = {
    "dynamic_target_btn": '[data-qa="dynamic-target-btn"]',
    "dynamic_target_input": '[data-qa="dynamic-target-input"]',
    "secret_slot": '[data-qa="secret-target-slot"]',
    "secret_btn": "#secret-target-btn",
    "shadow_host": "sandbox-shadow-card",
    "shadow_inside_btn": '[data-qa="shadow-inside-btn"]',
    "shadow_inside_input": '[data-qa="shadow-inside-input"]',
    "iframe": "#sandbox-iframe",
    "modal": "#demo-modal",
    "modal_title": "#demo-modal-title",
    "profile_form": '[data-qa="profile-form"]',
    "profile_name": '[data-qa="profile-name"]',
    "profile_email": '[data-qa="profile-email"]',
    "profile_submit": '[data-qa="profile-submit"]',
    "form_status": '[data-qa="form-status"]',
    "event_log": "#event-log",
    "event_log_row": '[data-qa="event-log-row"]',
    "log_filter": "#event-log-filter-channel",
    "log_search": "#event-log-search",
    "log_copy": "#event-log-copy",
    "log_size": "#event-log-size-toggle",
    "route_heading": "#route-heading",
    "route_announcer": "#route-announcer",
}

ROUTES = ("dashboard", "analytics", "settings")
UNKNOWN_ROUTE_TITLE = "Page not found - Northstar Workspace"

TRUST_CODES = {
    "SYNTHETIC_VALUE_SETTER": "ERR_TRUST_SYNTHETIC_SETTER",
    "UNTRUSTED_EVENT": "ERR_TRUST_UNTRUSTED_EVENT",
    "CADENCE_VIOLATION": "ERR_TRUST_CADENCE",
    "ACCEPTED": "OK_TRUSTED_INPUT",
}

FORM_CODES = ("ERR_PROFILE_NAME_REQUIRED", "ERR_PROFILE_EMAIL_INVALID", "OK_PROFILE_SAVED")

DEFAULT_FORBIDDEN = (
    "sandbox",
    "challenge",
    "QA playground",
    "punching bag",
    "chaos panel",
    "trap",
    "debug console",
)


class ContractBlocker(RuntimeError):
    """Raised when a contract dependency owned by another builder is missing."""


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------
def load_fixture(name):
    path = os.path.join(FIXTURE_DIR, name)
    if not os.path.isfile(path):
        raise ContractBlocker(
            "missing fixture %s (expected at %s). Owner: agent 19." % (name, path)
        )
    with open(path, "r", encoding="utf-8") as handle:
        raw = handle.read()
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ContractBlocker("fixture %s is not valid JSON: %s" % (name, exc))


def read_html():
    if not os.path.isfile(HTML_PATH):
        raise ContractBlocker("index.html not found at %s. Owner: agent 2." % HTML_PATH)
    with open(HTML_PATH, "r", encoding="utf-8") as handle:
        return handle.read()


def load_bundle():
    """Return (selector_contract, product_content, contract_schema, html)."""
    return (
        load_fixture("selector_contract.json"),
        load_fixture("product_content.json"),
        load_fixture("contract_schema.json"),
        read_html(),
    )


# ---------------------------------------------------------------------------
# Deep lookup helpers (naming-agnostic so fixture key casing never drifts)
# ---------------------------------------------------------------------------
def norm(key):
    return re.sub(r"[^a-z0-9]", "", str(key).lower())


def walk(node, path=()):
    if path:
        yield path, node
    if isinstance(node, dict):
        for key, value in node.items():
            yield from walk(value, path + (str(key),))
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield from walk(value, path + (str(index),))


def find_value(contract, *names):
    wanted = {norm(name) for name in names}
    best = None
    for path, value in walk(contract):
        if path and norm(path[-1]) in wanted:
            if best is None or len(path) < len(best[0]):
                best = (path, value)
    return best if best else (None, MISSING)


def find_dict(contract, *required):
    req = {norm(name) for name in required}
    for path, value in walk(contract):
        if isinstance(value, dict) and req <= {norm(key) for key in value}:
            return path, value
    return None, MISSING


def get_key(mapping, *names):
    wanted = {norm(name) for name in names}
    for key, value in mapping.items():
        if norm(key) in wanted:
            return value
    return MISSING


def all_strings(node):
    for path, value in walk(node):
        if isinstance(value, str):
            yield value
        if path:
            yield path[-1]


def has_string(node, needle, casefold=True):
    for text in all_strings(node):
        left = text.lower() if casefold else text
        right = needle.lower() if casefold else needle
        if left == right or right in left:
            return True
    return False


def find_list(contract, required_any, exact_all=False):
    """Find a list of strings that contains at least one (or all) of required_any."""
    for path, value in walk(contract):
        if isinstance(value, list) and value and all(isinstance(i, str) for i in value):
            haystack = {item.lower() for item in value}
            if exact_all:
                if all(item.lower() in haystack for item in required_any):
                    return path, value
            elif any(item.lower() in haystack for item in required_any):
                return path, value
    return None, MISSING


def forbidden_terms(product_content):
    for path, value in walk(product_content):
        if isinstance(value, list) and value and all(isinstance(i, str) for i in value):
            key = norm(path[-1]) if path else ""
            if any(token in key for token in ("forbidden", "banned", "prohibited")):
                return list(value)
    return list(DEFAULT_FORBIDDEN)


def route_titles(product_content):
    _, titles = find_dict(product_content, "dashboard", "analytics", "settings")
    if titles is MISSING:
        path, value = find_value(product_content, "routeTitles", "route_titles", "titles")
        if value is not MISSING and isinstance(value, dict):
            return value
        raise AssertionError("product_content.json is missing route_titles")
    return titles


def nav_items(product_content):
    _, nav = find_value(product_content, "nav", "navigation")
    if nav is MISSING or not isinstance(nav, dict):
        raise AssertionError("product_content.json is missing nav")
    items = get_key(nav, "items")
    if items is MISSING or not isinstance(items, list):
        raise AssertionError("product_content.json nav.items must be a list")
    return items


def item_title(item):
    if isinstance(item, str):
        return item
    if isinstance(item, dict):
        for key in ("label", "name", "title", "text"):
            value = get_key(item, key)
            if isinstance(value, str):
                return value
    raise AssertionError("nav item has no readable label: %r" % (item,))


# ---------------------------------------------------------------------------
# JSON Schema draft 2020-12 subset validator (no third-party dependency)
# ---------------------------------------------------------------------------
def _resolve_ref(ref, root):
    if not ref.startswith("#/"):
        raise ValueError("unsupported $ref %s" % ref)
    node = root
    for token in ref[2:].split("/"):
        token = token.replace("~1", "/").replace("~0", "~")
        node = node[int(token)] if isinstance(node, list) else node[token]
    return node


def _type_ok(value, name):
    if name == "object":
        return isinstance(value, dict)
    if name == "array":
        return isinstance(value, list)
    if name == "string":
        return isinstance(value, str)
    if name == "boolean":
        return isinstance(value, bool)
    if name == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if name == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if name == "null":
        return value is None
    return True


def schema_errors(instance, schema, root=None, path="$", errors=None):
    root = schema if root is None else root
    errors = [] if errors is None else errors
    if isinstance(schema, bool):
        if not schema:
            errors.append("%s: schema is false" % path)
        return errors
    if not isinstance(schema, dict):
        return errors
    if "$ref" in schema:
        try:
            schema_errors(instance, _resolve_ref(schema["$ref"], root), root, path, errors)
        except (KeyError, IndexError, ValueError) as exc:
            errors.append("%s: unresolvable $ref %s (%s)" % (path, schema["$ref"], exc))
            return errors
    declared = schema.get("type")
    types = declared if isinstance(declared, list) else ([declared] if declared else [])
    if types and not any(_type_ok(instance, name) for name in types):
        errors.append("%s: expected %s, got %s" % (path, types, type(instance).__name__))
        return errors
    if "enum" in schema and instance not in schema["enum"]:
        errors.append("%s: %r not in enum" % (path, instance))
    if "const" in schema and instance != schema["const"]:
        errors.append("%s: %r != const %r" % (path, instance, schema["const"]))
    for keyword in ("allOf", "anyOf", "oneOf"):
        subs = schema.get(keyword)
        if not isinstance(subs, list):
            continue
        results = [schema_errors(instance, sub, root, path, []) for sub in subs]
        if keyword == "allOf":
            for result in results:
                errors.extend(result)
        elif keyword == "anyOf" and all(result for result in results):
            errors.append("%s: no anyOf branch matched" % path)
        elif keyword == "oneOf" and sum(1 for r in results if not r) != 1:
            errors.append("%s: oneOf must match exactly one branch" % path)
    if isinstance(instance, dict):
        required = schema.get("required")
        for name in required if isinstance(required, list) else []:
            if name not in instance:
                errors.append("%s: missing required %r" % (path, name))
        properties = schema.get("properties") if isinstance(schema.get("properties"), dict) else {}
        additional = schema.get("additionalProperties")
        for key, value in instance.items():
            if key in properties:
                schema_errors(value, properties[key], root, "%s.%s" % (path, key), errors)
            elif isinstance(additional, dict):
                schema_errors(value, additional, root, "%s.%s" % (path, key), errors)
    if isinstance(instance, list):
        items = schema.get("items")
        if isinstance(items, dict):
            for index, value in enumerate(instance):
                schema_errors(value, items, root, "%s[%d]" % (path, index), errors)
        minimum = schema.get("minItems")
        if isinstance(minimum, int) and len(instance) < minimum:
            errors.append("%s: fewer than %d items" % (path, minimum))
        if schema.get("uniqueItems") is True:
            seen = [json.dumps(value, sort_keys=True) for value in instance]
            if len(set(seen)) != len(seen):
                errors.append("%s: items are not unique" % path)
    if isinstance(instance, str):
        minimum = schema.get("minLength")
        if isinstance(minimum, int) and len(instance) < minimum:
            errors.append("%s: shorter than %d characters" % (path, minimum))
        pattern = schema.get("pattern")
        if isinstance(pattern, str) and re.search(pattern, instance) is None:
            errors.append("%s: does not match %r" % (path, pattern))
    if isinstance(instance, (int, float)) and not isinstance(instance, bool):
        if isinstance(schema.get("minimum"), (int, float)) and instance < schema["minimum"]:
            errors.append("%s: below minimum %r" % (path, schema["minimum"]))
        if isinstance(schema.get("maximum"), (int, float)) and instance > schema["maximum"]:
            errors.append("%s: above maximum %r" % (path, schema["maximum"]))
    return errors


# ---------------------------------------------------------------------------
# Runner
# ---------------------------------------------------------------------------
class Runner:
    def __init__(self, title):
        self.title = title
        self.passed = 0
        self.failures = []

    def check(self, name, fn, *args):
        try:
            fn(*args)
        except AssertionError as exc:
            self.failures.append((name, str(exc)))
            print("FAIL  %s: %s" % (name, exc))
        except ContractBlocker:
            raise
        except Exception as exc:  # noqa: BLE001 - surfaced as a hard failure
            self.failures.append((name, "%s: %s" % (type(exc).__name__, exc)))
            print("ERROR %s: %s: %s" % (name, type(exc).__name__, exc))
        else:
            self.passed += 1
            print("PASS  %s" % name)

    def finish(self):
        total = self.passed + len(self.failures)
        print("-" * 63)
        print("%s: %d/%d checks passed" % (self.title, self.passed, total))
        if self.failures:
            print("FAILURE SUMMARY")
            for name, error in self.failures:
                print("  - %s: %s" % (name, error))
            print("%s FAILED" % self.title)
            return 1
        print("%s PASSED" % self.title)
        return 0


def require(condition, message):
    if not condition:
        raise AssertionError(message)


# ---------------------------------------------------------------------------
# Static checks
# ---------------------------------------------------------------------------
def strip_markup_sections(html, keep_templates=True):
    body = re.search(r"<body[^>]*>(.*)</body>", html, re.S | re.I)
    body = body.group(1) if body else html
    body = re.sub(r"<script[\s\S]*?</script>", "", body, flags=re.I)
    body = re.sub(r"<style[\s\S]*?</style>", "", body, flags=re.I)
    body = re.sub(r"<!--[\s\S]*?-->", "", body)
    if not keep_templates:
        body = re.sub(r"<template[\s\S]*?</template>", "", body, flags=re.I)
    return body


def embedded_product_content(html):
    match = re.search(
        r"<script[^>]*id=\"product-content\"[^>]*>([\s\S]*?)</script>", html, re.I
    )
    if not match:
        raise AssertionError("missing <script id=\"product-content\" type=\"application/json\">")
    return json.loads(match.group(1))


def check_shell_document(html, product_content):
    require("<!DOCTYPE html>" in html or "<!doctype html>" in html, "missing HTML5 doctype")
    require(re.search(r"<html[^>]*\blang=\"en\"", html, re.I) is not None, "html lang must be en")
    require(re.search(r"<meta[^>]*charset=\"utf-8\"", html, re.I) is not None, "missing utf-8 charset")
    require(re.search(r"name=\"viewport\"", html) is not None, "missing viewport meta")
    titles = route_titles(product_content)
    dashboard_title = get_key(titles, "dashboard")
    require(isinstance(dashboard_title, str), "route_titles.dashboard must be a string")
    require(
        re.search(r"<title>([\s\S]*?)</title>", html, re.I) is not None,
        "missing static <title>",
    )
    require(
        re.search(r"<title>([\s\S]*?)</title>", html, re.I).group(1).strip() == dashboard_title,
        "static <title> must equal route_titles.dashboard",
    )


def check_no_external_references(html):
    urls = re.findall(r"https?://[^\s\"'<>`)]+", html)
    remote = [url for url in urls if not url.startswith("http://www.w3.org")]
    require(not remote, "external references found: %s" % remote[:5])
    for attribute in ("src", "href", "srcset", "action", "formaction", "data"):
        for value in re.findall(r"\b%s=\"([^\"]*)\"" % attribute, html, re.I):
            lowered = value.strip().lower()
            if lowered.startswith(("http://", "https://", "//")):
                raise AssertionError("%s points off-box: %s" % (attribute, value))
    require("<base" not in html.lower(), "forbidden <base> element")
    require(
        re.search(r"<meta[^>]*http-equiv=\"refresh\"", html, re.I) is None,
        "forbidden meta refresh",
    )


def check_embedded_content_parity(html, product_content):
    embedded = embedded_product_content(html)
    require(embedded == product_content, "runtime product-content JSON differs from product_content.json")
    for key in ("brand", "nav", "dashboard", "route_titles"):
        require(key in embedded, "product content missing %r" % key)


def check_frozen_markup_present(html, contract):
    for name, selector in FROZEN.items():
        if selector.startswith("[data-qa=\"") and selector.endswith("\"]"):
            attr_val = selector[len("[data-qa=\""):-2]
            present = (
                selector[1:-1] in html
                or ("'data-qa', '%s'" % attr_val) in html
                or ('"data-qa", "%s"' % attr_val) in html
                or ("data-qa='%s'" % attr_val) in html
            )
            require(present, "index.html is missing frozen selector %s (%s)" % (name, selector))
        else:
            token = selector[1:-1] if selector.startswith("[") else selector.lstrip("#")
            require(token in html, "index.html is missing frozen selector %s (%s)" % (name, selector))
    for literal in (
        "shadow-node-interact",
        "sandbox-form-submit",
        "sandbox-form-ack",
        "__QA_ROUTE_STATE",
        "__QA_LOG",
        "__QA_TRUST_ERROR_CODES",
        "window.chaos",
        "composedPath",
        "history.pushState",
        "popstate",
        "hashchange",
        "qaOverlay",
        "KeyQ",
    ):
        require(literal in html, "index.html is missing frozen runtime token %r" % literal)
    require(
        has_string(contract, "shadow-node-interact"),
        "selector_contract.json must document shadow-node-interact",
    )


def check_frozen_markup_unique(html):
    body = strip_markup_sections(html)
    for selector in (FROZEN["dynamic_target_btn"], FROZEN["dynamic_target_input"], FROZEN["secret_slot"]):
        token = selector[1:-1]
        occurrences = body.count(token)
        require(
            occurrences == 1,
            "%s must appear exactly once in product markup, found %d" % (selector, occurrences),
        )


def check_default_qa_state(html):
    require(
        re.search(r"data-qa-overlay=\"open\"", html, re.I) is None,
        "document must not be marked open before the QA entrypoint runs",
    )
    require(
        re.search(r"qaOverlay\s*=\s*['\"]closed['\"]", html) is not None,
        "runtime must initialise dataset.qaOverlay='closed'",
    )


def check_trust_enum_static(html):
    require("__QA_TRUST_ERROR_CODES" in html, "missing trust error-code enum global")
    require("Object.freeze" in html, "trust error-code enum must be frozen")
    for code in TRUST_CODES.values():
        require(code in html, "trust enum missing code %s" % code)
    require("isTrusted" in html, "trust input must inspect event.isTrusted")
    require(
        re.search(r"HTMLInputElement\.prototype", html) is not None,
        "trust input must trap the HTMLInputElement.prototype value setter",
    )


def check_form_and_modal_contract(html, contract):
    require("demo-modal" in html, "missing #demo-modal")
    require(re.search(r"role=\"dialog\"", html) is not None, "modal must use role=dialog")
    require(re.search(r"aria-modal=\"true\"", html) is not None, "modal must set aria-modal=true")
    require("demo-modal-title" in html, "modal must be labelled by #demo-modal-title")
    for code in FORM_CODES:
        require(code in html, "profile form must expose stable code %s" % code)
    require(
        'data-qa="form-status"' in html and 'role="status"' in html,
        "form status must be a live region",
    )
    require('aria-live="polite"' in html, "missing aria-live=polite live regions")
    require(
        re.search(r"role=\"log\"", html) is not None,
        "event log must expose role=log",
    )


def check_security_static(html):
    for pattern, message in (
        (r"type=\"password\"", "password fields are forbidden"),
        (r"type=\"email\"[^>]*autocomplete=\"cc-", "card autocomplete is forbidden"),
        (r"<form[^>]*\baction=\"(?!\")", "form action is forbidden"),
        (r"localStorage\.setItem|sessionStorage\.setItem", "persistent storage writes are forbidden"),
        (r"document\.cookie\s*=", "cookie writes are forbidden"),
    ):
        require(re.search(pattern, html, re.I) is None, message)


def check_fixture_schema(contract_schema, contract, product_content):
    errors = schema_errors(contract, contract_schema)
    require(not errors, "selector_contract.json violates contract_schema.json: %s" % errors[:5])
    product_errors = schema_errors(product_content, contract_schema)
    require(
        not product_errors,
        "product_content.json violates contract_schema.json: %s" % product_errors[:5],
    )


def check_contract_values(contract):
    _, envelope = find_dict(contract, "inboundTypes", "outboundTypes")
    require(envelope is not MISSING, "selector_contract.json missing postMessage envelope block")
    require(get_key(envelope, "version") == 1, "postMessage envelope version must be 1")
    require(
        sorted(get_key(envelope, "sourceValues") or []) == ["parent", "sandbox-frame"],
        "postMessage sourceValues must be parent|sandbox-frame",
    )
    require(get_key(envelope, "inboundTypes") == ["sandbox-form-submit"], "inbound type drift")
    require(get_key(envelope, "outboundTypes") == ["sandbox-form-ack"], "outbound type drift")
    require(
        sorted(get_key(envelope, "ackReasons") or [])
        == ["accepted", "malformed", "unexpected_source", "validation_error"],
        "ack reason enum drift",
    )
    for key in ("fieldName", "valueLength", "submittedAt"):
        require(has_string(envelope, key), "envelope payloadKeys must document %s" % key)

    _, timing = find_dict(contract, "secretInjectionMs", "modalAutoDismissMs")
    require(timing is not MISSING, "selector_contract.json missing timing constants")
    expected = {
        "secretInjectionMs": 3000,
        "modalAutoDismissMs": 8000,
        "profileSubmitLoadingMs": 300,
        "timingToleranceMs": 250,
    }
    for key, value in expected.items():
        require(get_key(timing, key) == value, "timing %s must be %d" % (key, value))

    _, capacity = find_value(contract, "ringBufferCapacity")
    require(capacity == 250, "ringBufferCapacity must be 250")

    _, channels = find_list(contract, ["dom"], exact_all=True)
    require(channels is not MISSING, "selector_contract.json missing logChannels")
    require(
        {channel.lower() for channel in channels}
        >= {"dom", "shadow", "iframe", "route", "chaos", "error"},
        "logChannels must include dom, shadow, iframe, route, chaos, error",
    )

    _, qa = find_dict(contract, "queryParam", "queryValue", "shortcutKey")
    require(qa is not MISSING, "selector_contract.json missing QA reveal block")
    require(get_key(qa, "queryParam", "query_param") == "qa", "QA query param must be qa")
    require(str(get_key(qa, "queryValue", "query_value")) == "1", "QA query value must be 1")
    require(get_key(qa, "shortcutKey") == "KeyQ", "QA shortcut key must be KeyQ")
    modifiers = get_key(qa, "modifiers")
    require(isinstance(modifiers, dict), "QA modifiers block missing")
    for name, value in (("alt", True), ("shift", True), ("ctrl", False), ("meta", False)):
        require(get_key(modifiers, name) is value, "QA modifier %s must be %s" % (name, value))
    require(get_key(qa, "repeat") is False, "QA repeat must be false")
    require(get_key(qa, "datasetKey") == "qaOverlay", "QA dataset key must be qaOverlay")
    require(
        sorted(get_key(qa, "datasetValues") or []) == ["closed", "open"],
        "QA dataset values must be open|closed",
    )
    require(get_key(qa, "defaultState") == "closed", "QA default state must be closed")

    _, chaos = find_dict(contract, "actions", "defaultEnabled")
    require(chaos is not MISSING, "selector_contract.json missing chaos block")
    require(
        sorted(get_key(chaos, "actions") or []) == ["mutate", "popup", "shield"],
        "chaos actions must be popup|mutate|shield",
    )
    require(get_key(chaos, "defaultEnabled") is False, "chaos defaultEnabled must be false")
    require(get_key(chaos, "enabledFlag") == "enabled", "chaos enabledFlag must be enabled")
    require(get_key(chaos, "global") == "window.chaos", "chaos global must be window.chaos")

    _, trust = find_dict(contract, "cadenceThresholdMs", "codes")
    require(trust is not MISSING, "selector_contract.json missing trust block")
    require(get_key(trust, "cadenceThresholdMs") == 50, "trust cadence threshold must be 50")
    for name, code in TRUST_CODES.items():
        require(has_string(trust, code), "trust fixture must document %s" % code)
        require(has_string(trust, name), "trust fixture must document %s" % name)

    for url in ("#/dashboard", "#/analytics", "#/settings"):
        require(has_string(contract, url), "selector_contract.json must document route %s" % url)
    for selector in FROZEN.values():
        require(has_string(contract, selector), "selector_contract.json must document %s" % selector)
    require(has_string(contract, "shadow-node-interact"), "shadow event name missing")
    require(
        has_string(contract, '"nodeId"') or has_string(contract, "nodeId"),
        "shadow detail must document nodeId",
    )
    require(has_string(contract, "valueLength"), "shadow detail must document valueLength")
    require(has_string(contract, "redaction"), "log redaction policy missing")
    require(
        has_string(contract, "enteredAt"),
        "history state shape must document enteredAt",
    )


def check_product_content_shape(product_content):
    _, brand = find_value(product_content, "brand")
    require(isinstance(brand, dict), "product_content missing brand block")
    require(isinstance(get_key(brand, "name"), str), "brand.name missing")
    require(isinstance(get_key(brand, "tagline"), str), "brand.tagline missing")
    require(len(nav_items(product_content)) >= 3, "nav needs at least three items")
    _, dashboard = find_value(product_content, "dashboard")
    require(isinstance(dashboard, dict), "product_content missing dashboard block")
    kpis = get_key(dashboard, "kpis")
    rows = get_key(dashboard, "rows")
    require(isinstance(kpis, list) and len(kpis) >= 3, "dashboard.kpis needs at least three entries")
    require(isinstance(rows, list) and len(rows) >= 3, "dashboard.rows needs at least three entries")
    _, analytics = find_value(product_content, "analytics")
    require(isinstance(analytics, dict) and isinstance(get_key(analytics, "series"), list),
            "analytics.series missing")
    _, activity = find_value(product_content, "activity")
    require(isinstance(activity, dict) and isinstance(get_key(activity, "events"), list),
            "activity.events missing")
    _, notifications = find_value(product_content, "notifications")
    require(isinstance(notifications, list) and notifications, "notifications missing")
    _, profile = find_value(product_content, "user")
    require(isinstance(profile, dict) and isinstance(get_key(profile, "profile"), dict),
            "user.profile missing")
    for key in ("empty_states", "error_states", "form_states", "qa_surfaces", "modal", "event_log"):
        _, value = find_value(product_content, key)
        require(value is not MISSING and isinstance(value, dict), "product_content missing %s" % key)
    titles = route_titles(product_content)
    for route, expected_title in (
        ("dashboard", "Dashboard - Northstar Workspace"),
        ("analytics", "Analytics - Northstar Workspace"),
        ("settings", "Settings - Northstar Workspace"),
        ("unknown", UNKNOWN_ROUTE_TITLE),
    ):
        require(get_key(titles, route) == expected_title, "route_titles.%s drift" % route)
    require(forbidden_terms(product_content), "forbidden visible copy terms must be declared")
    require(
        has_string(product_content, "state"),
        "product_content form_states must document state names",
    )
    for state in ("idle", "loading", "success", "validation_error"):
        require(has_string(product_content, state), "product_content form_states missing %s" % state)


def main():
    runner = Runner("STATIC CONTRACT SUITE")
    try:
        contract, product_content, contract_schema, html = load_bundle()
    except ContractBlocker as exc:
        print("BLOCKED: %s" % exc)
        return 1
    runner.check("shell document and route title", check_shell_document, html, product_content)
    runner.check("zero external references", check_no_external_references, html)
    runner.check("embedded product content parity", check_embedded_content_parity, html, product_content)
    runner.check("frozen markup present", check_frozen_markup_present, html, contract)
    runner.check("frozen markup unique", check_frozen_markup_unique, html)
    runner.check("default QA overlay closed", check_default_qa_state, html)
    runner.check("trust enum static contract", check_trust_enum_static, html)
    runner.check("form and modal contract", check_form_and_modal_contract, html, contract)
    runner.check("no sensitive capture surfaces", check_security_static, html)
    runner.check("fixtures validate against contract schema", check_fixture_schema,
                 contract_schema, contract, product_content)
    runner.check("selector contract values", check_contract_values, contract)
    runner.check("product content shape", check_product_content_shape, product_content)
    return runner.finish()


if __name__ == "__main__":
    sys.exit(main())
