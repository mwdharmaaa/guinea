#!/usr/bin/env python3
import os
import sys
import re

HTML_PATH = os.path.join(os.path.dirname(__file__), "..", "index.html")
with open(HTML_PATH, "r", encoding="utf-8") as f:
    HTML_CONTENT = f.read()

# Test 3: Zone 1 Dynamic Selector Trap
assert 'data-qa="dynamic-target-btn"' in HTML_CONTENT, "Missing data-qa on dynamic button"
assert 'data-qa="dynamic-target-input"' in HTML_CONTENT, "Missing data-qa on dynamic input"
assert 'id="btn-regenerate-selectors"' in HTML_CONTENT, "Missing regenerate selectors button"
assert 'id="display-btn-id"' in HTML_CONTENT, "Missing live inspector display"
print("✓ Test 3 Passed: Dynamic selector invariant test hooks verified")
