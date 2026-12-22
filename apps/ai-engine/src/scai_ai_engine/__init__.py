"""SupplyChain AI engine (ADR-0005). Proposes tool calls; never touches business tables.

This package must not import ``scai`` (enforced by import-linter). It reaches business data only
through the API's AI tool endpoint, using a generated API client added in Prompt 21.
"""

__version__ = "0.1.0"
