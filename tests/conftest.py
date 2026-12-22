"""Bootstrap HA before tests import its active validation backend."""

# HA 2026.12 replaces voluptuous with probatio during its package bootstrap.
# Importing voluptuous first would retain a different Invalid exception class.
import homeassistant  # noqa: F401
