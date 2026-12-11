# -*- coding: utf-8 -*-
"""Acceptance tests for per-request log tagging (tg.support.request_logging).

Covers the interaction matrix with third-party logging integrations
(OpenTelemetry record factories, Sentry-style extra handlers, loguru-style
interception, structlog-style child loggers) and the hard requirement that
logging must never raise into user code or misattribute a concurrent request.
"""
import logging

import pytest
from webob import Request as WebObRequest

from tg import request_local
from tg.support import request_logging
from tg.wsgiapp import RequestLocals
from tg.support.request_logging import (
    NO_REQUEST,
    REQUEST_ID_ATTR,
    RequestIdFilter,
    disable_request_id_logging,
    enable_request_id_logging,
    request_logging_enabled,
)


class CaptureHandler(logging.Handler):
    def __init__(self, fmt=None):
        super().__init__()
        self.records = []
        if fmt is not None:
            self.setFormatter(fmt)

    def emit(self, record):
        self.records.append(record)


@pytest.fixture
def root_capture():
    handler = CaptureHandler()
    root = logging.getLogger()
    root.addHandler(handler)
    yield handler
    root.removeHandler(handler)


@pytest.fixture(autouse=True)
def restore_root_state():
    """Undo any global logging mutation a test performs."""
    root = logging.getLogger()
    saved_handlers = list(root.handlers)
    saved_filters = {h: list(h.filters) for h in saved_handlers}
    old_factory = logging.getLogRecordFactory()
    old_raise = logging.raiseExceptions
    yield
    disable_request_id_logging()
    root.handlers = saved_handlers
    for h, filters in saved_filters.items():
        h.filters = filters
    logging.setLogRecordFactory(old_factory)
    logging.raiseExceptions = old_raise


def push_request(obj=None):
    """Push a request the same way ``tg.wsgiapp.TGApp._setup_app_env`` does.

    ``tg.request`` resolves through the ``context`` StackedObjectProxy, so a
    unit test must wire a ``RequestLocals`` holding the request into
    ``request_local.context`` (like the WSGI app and the test_stack tests do),
    otherwise the proxy raises ``TypeError`` for the thread.
    """
    if obj is None:
        obj = WebObRequest.blank("/")
    locals = RequestLocals()
    locals.request = obj
    request_local.context._push_object(locals)
    return obj, locals


def pop_request(locals):
    request_local.context._pop_object(locals)


@pytest.fixture
def pushed_request():
    req, locals = push_request()
    yield req
    pop_request(locals)


# --- Core filter behavior ---------------------------------------------------

def test_tags_record_with_current_request_id(root_capture, pushed_request):
    enable_request_id_logging()
    logging.getLogger("x").warning("hello")
    assert root_capture.records[0].request_id != NO_REQUEST


def test_no_request_pushed_yields_dash(root_capture):
    enable_request_id_logging()
    logging.getLogger("x").warning("hello")
    assert root_capture.records[0].request_id == NO_REQUEST


def test_popped_request_yields_dash(root_capture):
    req, locals = push_request()
    pop_request(locals)
    enable_request_id_logging()
    logging.getLogger("x").warning("after request")
    assert root_capture.records[0].request_id == NO_REQUEST


def test_preserved_context_after_crash_yields_dash(root_capture):
    """Debug mode (debug=true -> preserve_exceptions=True): after a crashed
    request Registry.preserve() marks the context preserved and cleanup skips
    it, so the dead RequestLocals stays pushed. Log lines emitted afterwards
    must NOT be attributed to that dead request."""
    req, locals = push_request()
    try:
        request_local.context._preserve_object()  # what Registry.preserve() does
        assert request_local.context._is_preserved
        enable_request_id_logging()
        logging.getLogger("x").warning("post-crash line")
        assert root_capture.records[0].request_id == NO_REQUEST
    finally:
        pop_request(locals)


def test_nested_push_uses_innermost_request(root_capture):
    outer, outer_locals = push_request()
    try:
        enable_request_id_logging()
        logging.getLogger("x").warning("outer before")
        inner, inner_locals = push_request()
        try:
            logging.getLogger("x").warning("inner")
        finally:
            pop_request(inner_locals)
        logging.getLogger("x").warning("outer after")
        outer_before, inner_id, outer_after = [r.request_id for r in root_capture.records]
        assert outer_before != NO_REQUEST
        assert inner_id != NO_REQUEST
        assert inner_id != outer_before
        assert outer_before == outer_after
    finally:
        pop_request(outer_locals)


def test_concurrent_threads_get_their_own_request(root_capture):
    enable_request_id_logging()
    import threading

    req_a, locals_a = push_request()

    def other_thread():
        req_b, locals_b = push_request()
        try:
            logging.getLogger("x").warning("from b")
            logging.getLogger("x").warning("from b again")
        finally:
            pop_request(locals_b)

    t = threading.Thread(target=other_thread)
    t.start()
    logging.getLogger("x").warning("from a")
    t.join()
    logging.getLogger("x").warning("from a again")
    pop_request(locals_a)

    by_msg = {r.getMessage(): r.request_id for r in root_capture.records}
    assert by_msg["from a"] != NO_REQUEST
    assert by_msg["from b"] != NO_REQUEST
    assert by_msg["from a"] == by_msg["from a again"]
    assert by_msg["from b"] == by_msg["from b again"]
    assert by_msg["from a"] != by_msg["from b"]


@pytest.mark.parametrize("exc", [
    RuntimeError("otel monkeypatched this"),
    TypeError("No object has been registered for this thread"),
])
def test_filter_never_raises_when_proxy_lookup_fails(root_capture, monkeypatch, exc):
    class BrokenProxy:
        def _current_obj(self):
            raise exc

    monkeypatch.setattr(request_logging, "request", BrokenProxy())
    enable_request_id_logging()
    logging.getLogger("x").warning("must not raise")
    assert root_capture.records[0].request_id == NO_REQUEST


def test_does_not_overwrite_existing_request_id(root_capture, pushed_request):
    enable_request_id_logging()
    record = logging.getLogger("x").makeRecord(
        "x", logging.WARNING, __file__, 1, "otel tagged", (), None)
    record.request_id = "otel-value"
    assert RequestIdFilter().filter(record) is True
    assert record.request_id == "otel-value"


# --- OpenTelemetry-style record factory interaction -------------------------

def test_otel_style_wrapping_factory_keeps_both_attributes(root_capture, pushed_request):
    old_factory = logging.getLogRecordFactory()

    def otel_factory(*args, **kwargs):
        record = old_factory(*args, **kwargs)
        record.trace_id = "abc123"
        return record

    logging.setLogRecordFactory(otel_factory)
    enable_request_id_logging()
    logging.getLogger("x").warning("with trace")
    record = root_capture.records[0]
    assert record.trace_id == "abc123"
    assert record.request_id != NO_REQUEST


def test_truly_slotted_record_object_does_not_crash_filter():
    """A record object that rejects setattr entirely (no __dict__, unlike a
    LogRecord subclass): even the fallback ``request_id = "-"`` fails, the
    inner except must swallow it and filter() must still return True."""
    class Slotted:
        __slots__ = ()

    record = Slotted()
    assert RequestIdFilter().filter(record) is True
    assert not hasattr(record, REQUEST_ID_ATTR)


# --- Installation / config ----------------------------------------------------

def test_enable_attaches_to_all_root_handlers_and_is_idempotent():
    root = logging.getLogger()
    h1, h2 = CaptureHandler(), CaptureHandler()
    root.addHandler(h1)
    root.addHandler(h2)
    try:
        enable_request_id_logging()
        enable_request_id_logging()
        for h in (h1, h2):
            assert sum(isinstance(f, RequestIdFilter) for f in h.filters) == 1
    finally:
        root.removeHandler(h1)
        root.removeHandler(h2)
        disable_request_id_logging()


def test_disable_removes_filter_everywhere():
    root = logging.getLogger()
    h = CaptureHandler()
    root.addHandler(h)
    try:
        enable_request_id_logging()
        disable_request_id_logging()
        assert not any(isinstance(f, RequestIdFilter) for f in h.filters)
    finally:
        root.removeHandler(h)


@pytest.mark.parametrize("value,expected", [
    (True, True), ("true", True), ("yes", True), ("1", True), ("on", True),
    (False, False), ("false", False), ("no", False), ("0", False),
    ("garbage", False), (None, False),
])
def test_request_logging_enabled_parsing(value, expected):
    conf = {} if value is None else {"logging.request_id": value}
    assert request_logging_enabled(conf) is expected


# --- Formatter safety ---------------------------------------------------------

def test_formatter_renders_real_id_when_tagged(root_capture, pushed_request):
    fmt = logging.Formatter("%(request_id)s %(message)s",
                            defaults={REQUEST_ID_ATTR: NO_REQUEST})
    root_capture.setFormatter(fmt)
    enable_request_id_logging()
    logging.getLogger("x").warning("tagged")
    assert root_capture.records[0].request_id != NO_REQUEST
    assert fmt.format(root_capture.records[0]) == f"{root_capture.records[0].request_id} tagged"


def test_handler_added_after_install_does_not_crash_with_defaults_formatter():
    enable_request_id_logging()
    late = CaptureHandler(logging.Formatter(
        "%(request_id)s %(message)s", defaults={REQUEST_ID_ATTR: NO_REQUEST}))
    root = logging.getLogger()
    root.addHandler(late)
    try:
        logging.getLogger("x").warning("late handler")
        assert late.format(late.records[0]) == "- late handler"
    finally:
        root.removeHandler(late)


# --- Propagation / third-party handler scenarios -------------------------------

def test_child_logger_records_are_tagged_through_root_handler(root_capture, pushed_request):
    """structlog/loguru-style: child loggers propagate to root handlers."""
    enable_request_id_logging()
    logging.getLogger("some.third.party.lib").error("propagated")
    assert root_capture.records[0].request_id != NO_REQUEST


def test_sentry_style_extra_handler_without_filter_never_raises(root_capture, pushed_request):
    """A root handler added AFTER enable (so it never gets the filter) with a
    strict ``%(request_id)s`` formatter and no defaults: in production mode
    (raiseExceptions=False) the log call must not raise — StreamHandler.emit
    catches the Formatter KeyError and Handler.handleError swallows it — while
    the filtered handler still receives and tags the record."""
    import io

    logging.raiseExceptions = False  # production mode
    enable_request_id_logging()
    strict = logging.StreamHandler(io.StringIO())
    strict.setFormatter(logging.Formatter("%(request_id)s %(message)s"))
    root = logging.getLogger()
    root.addHandler(strict)
    try:
        assert not any(isinstance(f, RequestIdFilter) for f in strict.filters)
        logging.getLogger("x").warning("mixed handlers")  # must not raise
        assert len(root_capture.records) == 1
        assert root_capture.records[0].request_id != NO_REQUEST
    finally:
        root.removeHandler(strict)


# --- End-to-end through a real TG app -----------------------------------------

def test_app_with_flag_enabled_tags_logs_during_request():
    from .base import make_app
    from tg import expose
    from tg.controllers import TGController

    class Root(TGController):
        @expose()
        def index(self):
            logging.getLogger("e2e").warning("inside request")
            return "ok"

    handler = CaptureHandler()
    root_logger = logging.getLogger()
    root_logger.addHandler(handler)
    try:
        app = make_app(Root, config_options={"logging.request_id": True})
        app.get("/")
        e2e = [r for r in handler.records if r.name == "e2e"]
        assert e2e and e2e[0].request_id != NO_REQUEST
        # After the request finished the proxy is popped.
        logging.getLogger("e2e").warning("outside request")
        outside = [r for r in handler.records if r.getMessage() == "outside request"]
        assert outside[0].request_id == NO_REQUEST
    finally:
        root_logger.removeHandler(handler)
        disable_request_id_logging()


def test_app_without_flag_does_not_install_filter():
    from .base import make_app
    from tg import expose, request
    from tg.controllers import TGController

    class Root(TGController):
        @expose()
        def index(self):
            logging.getLogger("flag_off").warning("inside request")
            assert not hasattr(request, "_logging_request_id")
            return "ok"

    root_logger = logging.getLogger()
    handler = CaptureHandler()
    root_logger.addHandler(handler)
    try:
        app = make_app(Root)  # no logging.request_id
        app.get("/")
        assert not any(
            isinstance(f, RequestIdFilter) for f in handler.filters)
        records = [r for r in handler.records if r.name == "flag_off"]
        assert len(records) == 1
        assert not hasattr(records[0], "request_id")
        assert not hasattr(records[0], "_tg_request_id")
    finally:
        root_logger.removeHandler(handler)
        disable_request_id_logging()


@pytest.mark.parametrize("disabled_options", [{}, {"logging.request_id": False},
                                               {"logging.request_id": "false"}])
def test_multiple_apps_respect_request_config(root_capture, disabled_options):
    from .base import make_app
    from tg import expose, request
    from tg.controllers import TGController

    class Root(TGController):
        @expose()
        def index(self):
            logging.getLogger("multi_app").warning("inside")
            return str(hasattr(request, "_logging_request_id"))

    enabled = make_app(Root, config_options={"logging.request_id": True})
    disabled = make_app(Root, config_options=disabled_options)
    assert enabled.get("/").text == "True"
    assert disabled.get("/").text == "False"
    assert enabled.get("/").text == "True"
    ids = [r.request_id for r in root_capture.records if r.name == "multi_app"]
    assert ids[0] != NO_REQUEST
    assert ids[1] == NO_REQUEST
    assert ids[2] not in (NO_REQUEST, ids[0])
    logging.getLogger("multi_app").warning("outside")
    assert root_capture.records[-1].request_id == NO_REQUEST


def test_sequential_requests_have_stable_distinct_ids():
    from .base import make_app
    from tg import expose
    from tg.controllers import TGController

    class Root(TGController):
        @expose()
        def index(self):
            logging.getLogger("sequential").warning("first")
            logging.getLogger("sequential").warning("second")
            return "ok"

    handler = CaptureHandler()
    root = logging.getLogger()
    root.addHandler(handler)
    try:
        app = make_app(Root, config_options={"logging.request_id": True})
        for _ in range(100):
            app.get("/")
        ids = [r.request_id for r in handler.records if r.name == "sequential"]
        assert len(ids) == 200
        assert all(ids[i] == ids[i + 1] for i in range(0, 200, 2))
        assert len(set(ids)) == 100
    finally:
        root.removeHandler(handler)


def test_enable_tags_handlers_replaced_after_initial_setup(pushed_request):
    root = logging.getLogger()
    original_handlers = root.handlers[:]
    try:
        root.handlers = []
        enable_request_id_logging()
        handler = CaptureHandler()
        root.addHandler(handler)
        enable_request_id_logging()
        logging.getLogger("replacement").warning("tagged")
        assert handler.records[0].request_id != NO_REQUEST
        replacement = CaptureHandler()
        root.handlers = [replacement]
        enable_request_id_logging()
        logging.getLogger("replacement").warning("tagged again")
        assert replacement.records[0].request_id == handler.records[0].request_id
    finally:
        root.handlers = original_handlers


def test_enable_tags_new_handler_alongside_existing_handler(pushed_request):
    root = logging.getLogger()
    original_handlers = root.handlers[:]
    existing = CaptureHandler()
    added = CaptureHandler()
    try:
        root.handlers = [existing]
        enable_request_id_logging()
        root.handlers.insert(0, added)
        enable_request_id_logging()
        logging.getLogger("mixed").warning("tagged")
        assert added.records[0].request_id != NO_REQUEST
        assert existing.records[0].request_id == added.records[0].request_id
    finally:
        root.handlers = original_handlers


def test_buffered_child_records_keep_request_at_log_time(root_capture):
    from logging.handlers import MemoryHandler

    logger = logging.getLogger("buffered.child")
    old_level, old_propagate = logger.level, logger.propagate
    buffer = MemoryHandler(10, flushLevel=logging.ERROR, target=root_capture)
    logger.addHandler(buffer)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    try:
        enable_request_id_logging()
        first_request, first = push_request()
        try:
            logger.info("first")
            logger.info("explicit", extra={"request_id": "custom"})
        finally:
            pop_request(first)
        logger.info("outside")
        second_request, second = push_request()
        try:
            logger.error("second")
        finally:
            pop_request(second)
        records = {r.getMessage(): r.request_id for r in root_capture.records}
        assert records["first"] == first_request._logging_request_id
        assert records["second"] == second_request._logging_request_id
        assert records["first"] not in (NO_REQUEST, records["second"])
        assert records["outside"] == NO_REQUEST
        assert records["explicit"] == "custom"
    finally:
        logger.removeHandler(buffer)
        buffer.close()
        logger.setLevel(old_level)
        logger.propagate = old_propagate


def test_reenable_after_independent_factory_replacement_captures_buffered_records(root_capture):
    from logging.handlers import MemoryHandler

    logger = logging.getLogger("replaced.factory")
    old_level, old_propagate = logger.level, logger.propagate
    buffer = MemoryHandler(10, flushLevel=logging.ERROR, target=root_capture)
    logger.addHandler(buffer)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    original_factory = logging.getLogRecordFactory()
    try:
        enable_request_id_logging()

        def independent_factory(*args, **kwargs):
            record = original_factory(*args, **kwargs)
            record.external = True
            return record

        logging.setLogRecordFactory(independent_factory)
        enable_request_id_logging()
        first_request, first = push_request()
        try:
            logger.info("first")
        finally:
            pop_request(first)
        second_request, second = push_request()
        try:
            logger.error("second")
        finally:
            pop_request(second)
        first_record, second_record = root_capture.records
        assert first_record.external and second_record.external
        assert first_record.request_id == first_request._logging_request_id
        assert second_record.request_id == second_request._logging_request_id
        assert first_record.request_id not in (NO_REQUEST, second_record.request_id)
    finally:
        logger.removeHandler(buffer)
        buffer.close()
        logger.setLevel(old_level)
        logger.propagate = old_propagate


def test_disable_stops_capturing_after_external_factory_wraps_it(root_capture, pushed_request):
    enable_request_id_logging()
    wrapped = logging.getLogRecordFactory()

    def external_factory(*args, **kwargs):
        return wrapped(*args, **kwargs)

    logging.setLogRecordFactory(external_factory)
    enable_request_id_logging()
    enable_request_id_logging()
    logging.getLogger("disabled").warning("wrapped")
    assert root_capture.records[-1].request_id != NO_REQUEST
    disable_request_id_logging()
    fresh_request, fresh_locals = push_request()
    try:
        logging.getLogger("disabled").warning("disabled")
        record = root_capture.records[-1]
        assert not hasattr(record, "request_id")
        assert not hasattr(record, "_tg_request_id")
        assert not hasattr(fresh_request, "_logging_request_id")
    finally:
        pop_request(fresh_locals)
    enable_request_id_logging()
    logging.getLogger("disabled").warning("enabled")
    assert root_capture.records[-1].request_id != NO_REQUEST
