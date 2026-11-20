#!/usr/bin/env python3
import os
import sys
import re

HTML_PATH = os.path.join(os.path.dirname(__file__), "..", "index.html")
with open(HTML_PATH, "r", encoding="utf-8") as f:
    HTML_CONTENT = f.read()

# Test 12: Zone 5 Click Shield
assert 'btn-chaos-overlap' in HTML_CONTENT, "Missing click shield toggle button"
assert 'chaos-click-shield' in HTML_CONTENT, "Missing transparent shield element"
assert 'getBoundingClientRect' in HTML_CONTENT, "Missing dynamic bounding rect alignment"
assert 'CLICK_INTERCEPTED' in HTML_CONTENT, "Missing click interception telemetry"
print("✓ Test 12 Passed: Stealth click interception overlay verified")
