#!/usr/bin/env python3
import os
import sys
import re

HTML_PATH = os.path.join(os.path.dirname(__file__), "..", "index.html")
with open(HTML_PATH, "r", encoding="utf-8") as f:
    HTML_CONTENT = f.read()

# Test 8: Zone 4 Custom Combobox (No native select)
assert '<select' not in HTML_CONTENT, "Prohibited native <select> found! Must use custom div"
assert 'role="combobox"' in HTML_CONTENT, "Missing role=combobox"
assert 'role="listbox"' in HTML_CONTENT, "Missing role=listbox"
assert 'role="option"' in HTML_CONTENT, "Missing role=option"
assert 'aria-expanded' in HTML_CONTENT, "Missing aria-expanded attribute"
assert 'hidden-custom-role' in HTML_CONTENT, "Missing hidden input for custom role"
print("✓ Test 8 Passed: Custom div-based ARIA combobox (0 native selects) verified")
