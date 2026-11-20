#!/usr/bin/env python3
import os
import sys
import re

HTML_PATH = os.path.join(os.path.dirname(__file__), "..", "index.html")
with open(HTML_PATH, "r", encoding="utf-8") as f:
    HTML_CONTENT = f.read()

# Test 10: Zone 5 Chaos Pop-up Modal
assert 'btn-chaos-popup' in HTML_CONTENT, "Missing chaos popup trigger button"
assert 'chaos-modal-overlay' in HTML_CONTENT, "Missing chaos modal overlay"
assert 'chaos-modal-dismiss-btn' in HTML_CONTENT, "Missing manual dismiss button"
assert 'chaos-countdown-progress' in HTML_CONTENT, "Missing modal auto-dismiss timer"
print("✓ Test 10 Passed: Chaos Pop-up modal overlay and dismiss verified")
