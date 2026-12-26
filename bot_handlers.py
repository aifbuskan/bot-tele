"""Backward-compatible facade for existing imports.

New code should import telegram_handlers.application and telegram_handlers.commands.
"""

from telegram_handlers.commands import CommandHandlers

# Kept for test and import compatibility. Production handlers use the injected service.
ADD_LIMIT = {}
ASK_LIMIT = {}

_handlers = CommandHandlers()
cmd_start = _handlers.cmd_start
cmd_help = _handlers.cmd_help
cmd_add = _handlers.cmd_add
cmd_list = _handlers.cmd_list
cmd_pending = _handlers.cmd_pending
cmd_done = _handlers.cmd_done
cmd_edit = _handlers.cmd_edit
cmd_delete = _handlers.cmd_delete
cmd_stats = _handlers.cmd_stats
cmd_story = _handlers.cmd_story
cmd_note = _handlers.cmd_note
cmd_archive = _handlers.cmd_archive
cmd_ask = _handlers.cmd_ask
cmd_unknown = _handlers.cmd_unknown
ping = _handlers.cmd_ping


def build_application():
    """Build Telegram application through the application adapter."""
    from telegram_handlers.application import build_application as build

    return build()
