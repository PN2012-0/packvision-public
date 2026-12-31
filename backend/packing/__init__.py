"""Packing: a fast heuristic, a CP-SAT search for small orders, and box choice.

Nothing here certifies a plan. That is the job of backend.verifier.
"""
from backend.packing.selector import pack_order, recommend

__all__ = ["pack_order", "recommend"]
