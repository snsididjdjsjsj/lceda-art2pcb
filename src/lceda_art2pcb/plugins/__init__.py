"""Extensible craft, AI provider, and hardware add-on plugin registry."""

from .registry import PluginDescriptor, get_plugin_registry_snapshot

__all__ = ["PluginDescriptor", "get_plugin_registry_snapshot"]
