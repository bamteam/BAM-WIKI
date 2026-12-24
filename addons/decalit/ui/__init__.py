"""Sidebar UI package for BAM Decalit."""

from . import BAM_ui


def register():
    BAM_ui.register()


def unregister():
    BAM_ui.unregister()
