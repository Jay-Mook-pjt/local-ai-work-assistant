"""Versioned, additive-only migrations (PHASE C). See app/db/migrate.py.

Each file NNNN_name.py defines VERSION, NAME and upgrade(conn). Rules (enforced by tests):
no DROP / DELETE / UPDATE of existing data — migrations only add.
"""
