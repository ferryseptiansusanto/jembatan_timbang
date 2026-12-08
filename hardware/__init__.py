"""Hardware integration layer.

Holds the RS232 scale reader and the pluggable devices under
``hardware/plugins`` (CCTV snapshot, barrier gate, RFID/ANPR). This package must
never import from ``modules`` so the dependency direction stays one-way
(``.cline/rules/02-architecture-mvvc.md``).
"""
