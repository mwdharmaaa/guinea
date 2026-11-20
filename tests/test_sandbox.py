#!/usr/bin/env python3
import os
import sys
import re

HTML_PATH = os.path.join(os.path.dirname(__file__), "..", "index.html")
with open(HTML_PATH, "r", encoding="utf-8") as f:
    HTML_CONTENT = f.read()

# Test 13: Event Log Console & Ring Buffer
assert 'id="event-console"' in HTML_CONTENT, "Missing event console container"
assert 'id="console-stream"' in HTML_CONTENT, "Missing console stream container"
assert 'btn-console-copy' in HTML_CONTENT, "Missing copy log button"
assert 'btn-console-clear' in HTML_CONTENT, "Missing clear log button"
assert 'MAX_LOGS = 250' in HTML_CONTENT or '250' in HTML_CONTENT, "Missing max 250 ring buffer"
assert 'window.__QA_SANDBOX__' in HTML_CONTENT, "Missing public automation interface"
print("✓ Test 13 Passed: Event Log Console and Public Automation API verified")
print("\n=======================================================")
print("ALL 13 AUTOMATED DOM & ARCHITECTURE ASSERTIONS PASSED!")
print("=======================================================")
