"""Orbis simulator: a standalone virtual world served over HTTP on port 8100.

It never imports the backend, and the backend never imports it; they speak HTTP only.
Run it with: uvicorn simulator.server:app --port 8100
"""
