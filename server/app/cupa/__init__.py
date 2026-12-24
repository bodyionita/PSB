"""Cupa Faraonului — an isolated live quiz for a private tournament (ADR-066).

Shares only the process, the DB pool and the origin with Braindan. It never touches the graph,
the organizer, the pipelines or a model provider, and owns the ``cupa_*`` tables exclusively.
"""
