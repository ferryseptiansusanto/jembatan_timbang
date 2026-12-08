"""Cross-cutting infrastructure for the weighbridge application.

This package holds configuration, database engine helpers, the Flet theme, and
the shared exception hierarchy. Modules under ``core`` must never import from
``modules`` to keep the dependency direction one-way.
"""
