#!/usr/bin/env python3
import os
import sys
import re

HTML_PATH = os.path.join(os.path.dirname(__file__), "..", "index.html")
with open(HTML_PATH, "r", encoding="utf-8") as f:
    HTML_CONTENT = f.read()

# Test 4: Zone 2 Web Component & Shadow DOM
assert 'customElements.define('sandbox-shadow-card'' in HTML_CONTENT, "Missing customElements definition"
assert 'attachShadow({ mode: 'open' })' in HTML_CONTENT, "Missing open shadow root attachment"
assert 'data-qa="shadow-inside-btn"' in HTML_CONTENT, "Missing shadow internal button"
assert 'data-qa="shadow-inside-input"' in HTML_CONTENT, "Missing shadow internal input"
assert 'btn-probe-shadow' in HTML_CONTENT, "Missing shadow probe button"
print("✓ Test 4 Passed: Open Shadow DOM Web Component contracts verified")
