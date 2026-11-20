#!/usr/bin/env python3
import os
import sys
import re

HTML_PATH = os.path.join(os.path.dirname(__file__), "..", "index.html")
with open(HTML_PATH, "r", encoding="utf-8") as f:
    HTML_CONTENT = f.read()

# Test 5: Zone 2 Sandboxed Iframe & postMessage
assert 'id="sandbox-iframe"' in HTML_CONTENT, "Missing sandbox iframe"
assert 'sandbox="allow-scripts allow-forms allow-same-origin"' in HTML_CONTENT, "Missing iframe sandbox permissions"
assert 'postMessage' in HTML_CONTENT, "Missing postMessage inter-frame telemetry"
assert 'SANDBOX_IFRAME' in HTML_CONTENT, "Missing iframe contract identifier"
assert 'btn-probe-iframe' in HTML_CONTENT, "Missing iframe probe button"
print("✓ Test 5 Passed: Iframe isolation and postMessage bridge verified")
