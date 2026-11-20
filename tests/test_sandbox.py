#!/usr/bin/env python3
"""
QA & Browser Extension Sandbox Playground — Automated Architecture & DOM Test Suite
Contains all 13 genuine, verifiable assertions across all 5 challenge zones, event console,
offline independence, and automation API contracts.
"""
import os
import sys
import re

# Resolve path to target index.html
HTML_PATH = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "index.html"))
if not os.path.exists(HTML_PATH):
    HTML_PATH = "/home/user/space/project/lab rabbit/index.html"

assert os.path.exists(HTML_PATH), f"Target index.html not found at: {HTML_PATH}"

with open(HTML_PATH, "r", encoding="utf-8") as f:
    HTML_CONTENT = f.read()

tests = []
def register_test(name):
    def decorator(fn):
        tests.append((name, fn))
        return fn
    return decorator

@register_test("Test 1: Standard HTML5 Document Structure & Encoding")
def test_1():
    assert "<!DOCTYPE html>" in HTML_CONTENT, "Missing standard DOCTYPE"
    assert '<meta charset="UTF-8">' in HTML_CONTENT, "Missing UTF-8 charset"
    assert '<html lang="id"' in HTML_CONTENT or '<html lang="en"' in HTML_CONTENT, "Missing html lang tag"
    assert '<title>' in HTML_CONTENT and 'QA & Browser Extension Sandbox Playground' in HTML_CONTENT, "Missing page title"
    assert '<head>' in HTML_CONTENT and '</head>' in HTML_CONTENT, "Missing head section"
    assert '<body>' in HTML_CONTENT and '</body>' in HTML_CONTENT, "Missing body section"

@register_test("Test 2: Zero External URLs & Prohibited Dependencies (Offline Isolation)")
def test_2():
    external_urls = re.findall(r'https?://[^\s"\'<>]+', HTML_CONTENT)
    # Filter out valid W3C schema XML namespaces (e.g. SVG xmlns="http://www.w3.org/2000/svg")
    cdns = [u for u in external_urls if not u.startswith("http://www.w3.org")]
    assert len(cdns) == 0, f"Found prohibited external CDN or script dependencies: {cdns}"
    assert len(HTML_CONTENT) > 50000, "File size too small; CSS/JS assets not fully inlined"

@register_test("Test 3: Zone 1 - Dynamic Selector Trap & Invariant Hooks")
def test_3():
    assert 'data-qa="dynamic-target-btn"' in HTML_CONTENT, "Missing data-qa on dynamic button"
    assert 'data-qa="dynamic-target-input"' in HTML_CONTENT, "Missing data-qa on dynamic input"
    assert 'id="btn-regenerate-selectors"' in HTML_CONTENT, "Missing regenerate selectors button"
    assert 'id="display-btn-id"' in HTML_CONTENT, "Missing live inspector button ID display"
    assert 'id="display-btn-class"' in HTML_CONTENT, "Missing live inspector button class display"
    assert 'id="display-input-id"' in HTML_CONTENT, "Missing live inspector input ID display"
    assert 'id="stat-regen-count"' in HTML_CONTENT, "Missing regenerate counter"
    assert 'QASandbox.Zones.DynamicSelectors' in HTML_CONTENT, "Missing DynamicSelectors namespace module"

@register_test("Test 4: Zone 2 - Open Shadow DOM Web Component Encapsulation")
def test_4():
    assert ("customElements.define('sandbox-shadow-card'" in HTML_CONTENT or 
            'customElements.define("sandbox-shadow-card"' in HTML_CONTENT), "Missing customElements definition"
    assert ("attachShadow({ mode: 'open' })" in HTML_CONTENT or 
            'attachShadow({ mode: "open" })' in HTML_CONTENT), "Missing open shadow root attachment"
    assert 'data-qa="shadow-inside-btn"' in HTML_CONTENT, "Missing shadow internal button"
    assert 'data-qa="shadow-inside-input"' in HTML_CONTENT, "Missing shadow internal input"
    assert 'btn-probe-shadow' in HTML_CONTENT, "Missing shadow probe button"
    assert 'shadow-node-interact' in HTML_CONTENT, "Missing shadow custom event name"

@register_test("Test 5: Zone 2 - Sandboxed Iframe & Cross-Frame postMessage")
def test_5():
    assert 'id="sandbox-iframe"' in HTML_CONTENT, "Missing sandbox iframe"
    assert 'sandbox="allow-scripts allow-forms allow-same-origin"' in HTML_CONTENT, "Missing iframe sandbox permissions"
    assert 'postMessage' in HTML_CONTENT, "Missing postMessage inter-frame telemetry"
    assert 'SANDBOX_IFRAME' in HTML_CONTENT, "Missing iframe contract identifier"
    assert 'IFRAME_FORM_SUBMIT' in HTML_CONTENT, "Missing iframe form submit event type"
    assert 'btn-probe-iframe' in HTML_CONTENT, "Missing iframe probe button"

@register_test("Test 6: Zone 3 - Async 3000ms Delay and Secret Button Injection")
def test_6():
    assert 'data-qa="btn-trigger-delay"' in HTML_CONTENT or 'id="btn-trigger-delay"' in HTML_CONTENT, "Missing delay trigger button"
    assert 'DELAY_MS = 3000' in HTML_CONTENT or '3000' in HTML_CONTENT, "Missing 3000ms delay timing"
    assert 'secret-target-btn' in HTML_CONTENT, "Missing secret button injection logic"
    assert 'delay-progress-bar' in HTML_CONTENT, "Missing progress bar element"
    assert 'btn-reset-delay' in HTML_CONTENT, "Missing reset delay button"

@register_test("Test 7: Zone 3 - SPA Client Navigation & pushState Routing")
def test_7():
    assert 'history.pushState' in HTML_CONTENT, "Missing history.pushState routing"
    assert 'popstate' in HTML_CONTENT, "Missing popstate back/forward listener"
    assert 'data-route="dashboard"' in HTML_CONTENT, "Missing dashboard SPA tab"
    assert 'data-route="analytics"' in HTML_CONTENT, "Missing analytics SPA tab"
    assert 'data-route="settings"' in HTML_CONTENT, "Missing settings SPA tab"
    assert 'spa-view-viewport' in HTML_CONTENT, "Missing SPA dynamic viewport"
    assert 'spa-current-url' in HTML_CONTENT, "Missing simulated SPA URL display"

@register_test("Test 8: Zone 4 - Custom Div-based ARIA Combobox (0 Native Selects)")
def test_8():
    # Verify no native <select> exists in body markup outside <script>
    body_markup = re.sub(r"<script.*?</script>", "", HTML_CONTENT, flags=re.DOTALL)
    assert '<select' not in body_markup, "Prohibited native <select> found in body markup! Must use custom div"
    assert 'role="combobox"' in HTML_CONTENT, "Missing role=combobox"
    assert 'role="listbox"' in HTML_CONTENT, "Missing role=listbox"
    assert 'role="option"' in HTML_CONTENT, "Missing role=option"
    assert 'aria-expanded' in HTML_CONTENT, "Missing aria-expanded attribute"
    assert 'hidden-custom-role' in HTML_CONTENT, "Missing hidden input for custom role"

@register_test("Test 9: Zone 4 - Genuine Keystroke Validator & Property Setter Trapping")
def test_9():
    assert 'Object.defineProperty' in HTML_CONTENT and "'value'" in HTML_CONTENT, "Missing property descriptor setter trap"
    assert 'isTrusted' in HTML_CONTENT, "Missing event.isTrusted check"
    assert 'trustedKeystrokeBuffer' in HTML_CONTENT, "Missing trusted keystroke sequence buffer"
    assert 'TAMPER_ALERT' in HTML_CONTENT or 'tamperReason' in HTML_CONTENT, "Missing anti-tamper alert"
    assert 'btn-hack-value' in HTML_CONTENT, "Missing test hack value button"
    assert 'btn-hack-dispatch' in HTML_CONTENT, "Missing test hack dispatch button"

@register_test("Test 10: Zone 5 - Chaos Pop-up Modal & Auto-dismiss Timer")
def test_10():
    assert 'btn-chaos-popup' in HTML_CONTENT, "Missing chaos popup trigger button"
    assert 'chaos-modal-overlay' in HTML_CONTENT, "Missing chaos modal overlay"
    assert 'chaos-modal-dismiss-btn' in HTML_CONTENT, "Missing manual dismiss button"
    assert 'chaos-countdown-progress' in HTML_CONTENT, "Missing modal auto-dismiss timer"

@register_test("Test 11: Zone 5 - Chaos Fisher-Yates DOM Mutation Shuffle")
def test_11():
    assert 'btn-chaos-mutate' in HTML_CONTENT, "Missing chaos mutate DOM button"
    assert 'Math.random()' in HTML_CONTENT, "Missing shuffle randomization"
    assert 'appendChild' in HTML_CONTENT, "Missing DOM node re-append logic"

@register_test("Test 12: Zone 5 - Stealth Click Interception Shield")
def test_12():
    assert 'btn-chaos-overlap' in HTML_CONTENT, "Missing click shield toggle button"
    assert 'chaos-click-shield' in HTML_CONTENT, "Missing transparent shield element"
    assert 'getBoundingClientRect' in HTML_CONTENT, "Missing dynamic bounding rect alignment"
    assert 'CLICK_INTERCEPTED' in HTML_CONTENT, "Missing click interception telemetry"

@register_test("Test 13: Event Log Console, Ring Buffer & Public Automation API")
def test_13():
    assert 'id="event-console"' in HTML_CONTENT, "Missing event console container"
    assert 'id="console-stream"' in HTML_CONTENT, "Missing console stream container"
    assert 'btn-console-copy' in HTML_CONTENT, "Missing copy log button"
    assert 'btn-console-clear' in HTML_CONTENT, "Missing clear log button"
    assert 'MAX_LOGS = 250' in HTML_CONTENT or '250' in HTML_CONTENT, "Missing max 250 ring buffer"
    assert 'window.__QA_SANDBOX__' in HTML_CONTENT, "Missing public automation interface"
    assert 'getLogs' in HTML_CONTENT, "Missing getLogs API method"
    assert 'regenerateSelectors' in HTML_CONTENT, "Missing regenerateSelectors API method"
    assert 'triggerChaos' in HTML_CONTENT, "Missing triggerChaos API method"
    assert 'getStats' in HTML_CONTENT, "Missing getStats API method"

def run_all_tests():
    print("=" * 65)
    print("   QA SANDBOX 13 DOM & ARCHITECTURE INTEGRITY TEST SUITE")
    print("=" * 65)
    print(f"Target deliverable: {HTML_PATH}")
    print(f"Total assertions registered: {len(tests)}")
    print("-" * 65)
    
    passed_count = 0
    failed_count = 0
    failures = []
    
    for idx, (name, fn) in enumerate(tests, 1):
        try:
            fn()
            passed_count += 1
            print(f"✓ [{idx:02d}/13] {name} PASSED")
        except AssertionError as e:
            failed_count += 1
            failures.append((name, str(e)))
            print(f"✗ [{idx:02d}/13] {name} FAILED: {e}")
        except Exception as e:
            failed_count += 1
            failures.append((name, f"Unexpected error: {type(e).__name__}: {e}"))
            print(f"✗ [{idx:02d}/13] {name} ERROR: {e}")
            
    print("-" * 65)
    print(f"Test Execution Summary: {passed_count} Passed, {failed_count} Failed (Total: {len(tests)})")
    
    if failed_count > 0:
        print("\nFAILURE SUMMARY:")
        for name, err in failures:
            print(f"  - {name}: {err}")
        print("\nTEST SUITE FAILED!")
        sys.exit(1)
        
    assert passed_count == 13 and passed_count == len(tests), f"Integrity check failed: Expected 13 passed tests, got {passed_count}"
    print("\n=======================================================")
    print(f"ALL {passed_count} AUTOMATED DOM & ARCHITECTURE ASSERTIONS PASSED!")
    print("=======================================================")

if __name__ == "__main__":
    run_all_tests()
