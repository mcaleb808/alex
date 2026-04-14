"""Cross-cutting helpers shared across all Alex backend services.

This package exists so we can route calls to AWS or GCP equivalents from a
single import point, without rewriting every agent. See `config.py`.
"""
