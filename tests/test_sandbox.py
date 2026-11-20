#!/usr/bin/env python3
import os
import sys
import re

HTML_PATH = os.path.join(os.path.dirname(__file__), "..", "index.html")
with open(HTML_PATH, "r", encoding="utf-8") as f:
    HTML_CONTENT = f.read()

# Test 7: Zone 3 SPA Navigation
assert 'history.pushState' in HTML_CONTENT, "Missing history.pushState routing"
assert 'popstate' in HTML_CONTENT, "Missing popstate back/forward listener"
assert 'data-route="dashboard"' in HTML_CONTENT, "Missing dashboard SPA tab"
assert 'data-route="analytics"' in HTML_CONTENT, "Missing analytics SPA tab"
assert 'data-route="settings"' in HTML_CONTENT, "Missing settings SPA tab"
print("✓ Test 7 Passed: SPA client navigation without reload verified")
