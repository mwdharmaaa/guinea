# Anti-Tamper & Security Detection Mechanisms

1. **Property Setter Trapping**:
   Intercepts `Object.defineProperty(input, 'value', ...)` to detect direct script tampering.

2. **isTrusted Integrity Check**:
   Verifies `event.isTrusted === true` to detect synthetic `dispatchEvent` calls.

3. **Keystroke Temporal Cadence**:
   Flags bursts faster than 5ms as programmatic loops.
