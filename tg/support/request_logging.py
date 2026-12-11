# -*- coding: utf-8 -*-
"""Per-request tagging of log records.

When enabled (``logging.request_id = true`` in the deployment config) every
log record emitted through the root logger handlers is tagged with a
``request_id`` attribute holding a unique identifier for the :data:`tg.request`
currently active on the emitting thread. When no request is active the attribute is
``"-"``.

The request is captured when the record is created, before handlers can
buffer it. A popped/finished request yields ``"-"``.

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

_enabled = False
_record_factory = None
_previous_factory = None


class RequestIdFilter(logging.Filter):
    """Attach ``request_id`` to every record passing through a handler."""

    def filter(self, record):
        try:
            if hasattr(record, REQUEST_ID_ATTR):
                # Another integration (e.g. OpenTelemetry) already tagged it.
                return True
            if hasattr(record, "_tg_request_id"):
                record.request_id = record._tg_request_id
            elif getattr(context, "_is_preserved", False):
                # Debug mode (debug=true -> RegistryManager(preserve_exceptions=True)):
                # after a crashed request the context stays pushed on the stack marked
                # as preserved for post-mortem inspection. Don't attribute log lines
                # to that dead request.
                record.request_id = NO_REQUEST
            else:
                current_request = request._current_obj()
                conf = getattr(context, "config", None)
                if conf is not None and not request_logging_enabled(conf):
                    record.request_id = NO_REQUEST
                else:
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
    global _enabled, _record_factory, _previous_factory
    if not _enabled or logging.getLogRecordFactory() is not _record_factory:
        _previous_factory = logging.getLogRecordFactory()
        previous_factory = _previous_factory

        def record_factory(*args, **kwargs):
            record = previous_factory(*args, **kwargs)
            if _enabled and not hasattr(record, REQUEST_ID_ATTR):
                RequestIdFilter().filter(record)
                if hasattr(record, REQUEST_ID_ATTR):
                    record._tg_request_id = record.request_id
                    del record.request_id
            return record

        _record_factory = record_factory
        logging.setLogRecordFactory(record_factory)
        _enabled = True
    filt = RequestIdFilter()
    for handler in logging.getLogger().handlers:
        if not any(isinstance(f, RequestIdFilter) for f in handler.filters):
            handler.addFilter(filt)


def disable_request_id_logging():
    """Remove :class:`RequestIdFilter` from all root logger handlers."""
    global _enabled
    _enabled = False
    if logging.getLogRecordFactory() is _record_factory:
        logging.setLogRecordFactory(_previous_factory)
    for handler in logging.getLogger().handlers:
        handler.filters = [
            f for f in handler.filters if not isinstance(f, RequestIdFilter)
        ]
