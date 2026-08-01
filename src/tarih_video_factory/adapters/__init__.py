"""Adapters — concrete implementations of the ports.

Only this package may import a vendor SDK. Domain and application code depend on ports and
receive adapters through the composition root in ``application.container``.
"""
