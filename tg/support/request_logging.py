# -*- coding: utf-8 -*-
"""Per-request tagging of log records.

When enabled (``logging.request_id = true`` in the deployment config) every
log record emitted through the root logger handlers is tagged with a
``request_id`` attribute holding ``id()`` of the :data:`tg.request` currently
active on the emitting thread. When no request is active the attribute is
``"-"``.

The tag is read lazily at emit time from the request proxy, so it can never
be attributed to the wrong *concurrent* request (two live requests always
have distinct ``id()``) and a popped/finished request simply yields ``"-"``.

The filter is fully defensive: any failure (missing request, broken proxy,
third-party monkeypatching of :mod:`logging` such as OpenTelemetry record
factories) degrades to ``"-"`` instead of raising into the caller, because
filter exceptions propagate out of ``logger.info(...)`` unlike handler
errors.
"""

import logging

from ..request_local import context, request
from .converters import asbool

REQUEST_ID_ATTR = "request_id"
NO_REQUEST = "-"

_installed = False


class RequestIdFilter(logging.Filter):
    """Attach ``request_id`` to every record passing through a handler."""

    def filter(self, record):
        try:
            if hasattr(record, REQUEST_ID_ATTR):
                # Another integration (e.g. OpenTelemetry) already tagged it.
                return True
            if getattr(context, "_is_preserved", False):
                # Debug mode (debug=true -> RegistryManager(preserve_exceptions=True)):
                # after a crashed request the context stays pushed on the stack marked
                # as preserved for post-mortem inspection. Don't attribute log lines
                # to that dead request.
                record.request_id = NO_REQUEST
            else:
                record.request_id = id(request._current_obj())
        except Exception:
            try:
                record.request_id = NO_REQUEST
            except Exception:
                pass
        return True


def request_logging_enabled(conf):
    """Whether ``logging.request_id`` is enabled in the given config mapping."""
    try:
        return asbool(conf.get("logging.request_id", False))
    except ValueError:
        return False


def enable_request_id_logging():
    """Attach :class:`RequestIdFilter` to all current root logger handlers.

    Idempotent. Handlers added later don't get the filter; pair the format
    string with ``defaults={"request_id": "-"}`` so they still render.
    """
    global _installed
    if _installed:
        return
    filt = RequestIdFilter()
    for handler in logging.getLogger().handlers:
        if not any(isinstance(f, RequestIdFilter) for f in handler.filters):
            handler.addFilter(filt)
    _installed = True


def disable_request_id_logging():
    """Remove :class:`RequestIdFilter` from all root logger handlers."""
    global _installed
    for handler in logging.getLogger().handlers:
        handler.filters = [
            f for f in handler.filters if not isinstance(f, RequestIdFilter)
        ]
    _installed = False
