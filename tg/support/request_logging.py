# -*- coding: utf-8 -*-
"""Per-request tagging of log records.

When enabled (``logging.request_id = true`` in the deployment config) every
log record emitted through the root logger handlers is tagged with a
``request_id`` attribute holding a unique identifier for the :data:`tg.request`
currently active on the emitting thread. When no request is active the attribute is
``"-"``.

The tag is read lazily at emit time from the request proxy, so it can never
be attributed to the wrong *concurrent* request, and a popped/finished
request simply yields ``"-"``.

The filter is fully defensive: any failure (missing request, broken proxy,
third-party monkeypatching of :mod:`logging` such as OpenTelemetry record
factories) degrades to ``"-"`` instead of raising into the caller, because
filter exceptions propagate out of ``logger.info(...)`` unlike handler
errors.
"""

import logging
from uuid import uuid4

from ..request_local import context, request
from .converters import asbool

REQUEST_ID_ATTR = "request_id"
NO_REQUEST = "-"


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
                current_request = request._current_obj()
                if not hasattr(current_request, "_logging_request_id"):
                    current_request._logging_request_id = uuid4().int
                record.request_id = current_request._logging_request_id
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

    Call again after logging setup or handler replacement to tag new handlers.
    Until then, formatter defaults can provide a safe fallback.
    """
    filt = RequestIdFilter()
    for handler in logging.getLogger().handlers:
        if not any(isinstance(f, RequestIdFilter) for f in handler.filters):
            handler.addFilter(filt)


def disable_request_id_logging():
    """Remove :class:`RequestIdFilter` from all root logger handlers."""
    for handler in logging.getLogger().handlers:
        handler.filters = [
            f for f in handler.filters if not isinstance(f, RequestIdFilter)
        ]
