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
    assert root_capture.records[0].request_id == id(pushed_request)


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
    inner, inner_locals = push_request()
    try:
        enable_request_id_logging()
        logging.getLogger("x").warning("nested")
        assert root_capture.records[0].request_id == id(inner)
    finally:
        pop_request(inner_locals)
        pop_request(outer_locals)


def test_concurrent_threads_get_their_own_request(root_capture):
    enable_request_id_logging()
    import threading

    req_a, locals_a = push_request()
    results = {}

    def other_thread():
        req_b, locals_b = push_request()
        try:
            logging.getLogger("x").warning("from b")
            results["b"] = id(req_b)
        finally:
            pop_request(locals_b)

    t = threading.Thread(target=other_thread)
    t.start()
    logging.getLogger("x").warning("from a")
    t.join()
    pop_request(locals_a)

    by_msg = {r.getMessage(): r.request_id for r in root_capture.records}
    assert by_msg["from a"] == id(req_a)
    assert by_msg["from b"] == results["b"]
    assert by_msg["from a"] != by_msg["from b"]


def test_arbitrary_pushed_object_is_tagged_by_id(root_capture):
    obj = object()
    _, locals = push_request(obj)
    try:
        enable_request_id_logging()
        logging.getLogger("x").warning("bare object")
        assert root_capture.records[0].request_id == id(obj)
    finally:
        pop_request(locals)


def test_filter_never_raises_when_proxy_is_broken(root_capture, monkeypatch):
    class BrokenProxy:
        def _current_obj(self):
            raise RuntimeError("otel monkeypatched this")

    monkeypatch.setattr(request_logging, "request", BrokenProxy())
    enable_request_id_logging()
    logging.getLogger("x").warning("must not raise")
    assert root_capture.records[0].request_id == NO_REQUEST


def test_filter_never_raises_when_request_lookup_raises_typeerror(root_capture, monkeypatch):
    class EmptyProxy:
        def _current_obj(self):
            raise TypeError("No object has been registered for this thread")

    monkeypatch.setattr(request_logging, "request", EmptyProxy())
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
    assert record.request_id == id(pushed_request)


def test_slotted_record_class_does_not_crash_filter(root_capture, pushed_request):
    class SlottedRecord(logging.LogRecord):
        __slots__ = ("trace_id",)

    old_factory = logging.getLogRecordFactory()

    def factory(*args, **kwargs):
        record = old_factory(*args, **kwargs)
        slotted = SlottedRecord(
            record.name, record.levelno, record.pathname, record.lineno,
            record.msg, record.args, record.exc_info)
        return slotted

    logging.setLogRecordFactory(factory)
    enable_request_id_logging()
    logging.getLogger("x").warning("slotted record")  # must not raise
    assert len(root_capture.records) == 1
    assert root_capture.records[0].request_id == id(pushed_request)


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


def test_missing_flag_defaults_to_off():
    assert request_logging_enabled({}) is False


# --- Formatter safety ---------------------------------------------------------

def test_formatter_defaults_render_dash_without_filter(root_capture):
    fmt = logging.Formatter("%(request_id)s %(message)s",
                            defaults={REQUEST_ID_ATTR: NO_REQUEST})
    handler = CaptureHandler(fmt)
    root = logging.getLogger()
    root.addHandler(handler)
    try:
        logging.getLogger("x").warning("no filter installed")
        assert handler.records[0].getMessage() == "no filter installed"
        assert fmt.format(handler.records[0]) == "- no filter installed"
    finally:
        root.removeHandler(handler)


def test_formatter_renders_real_id_when_tagged(root_capture, pushed_request):
    fmt = logging.Formatter("%(request_id)s %(message)s",
                            defaults={REQUEST_ID_ATTR: NO_REQUEST})
    root_capture.setFormatter(fmt)
    enable_request_id_logging()
    logging.getLogger("x").warning("tagged")
    assert fmt.format(root_capture.records[0]) == "%d tagged" % id(pushed_request)


def test_handler_added_after_install_does_not_crash_with_defaults_formatter():
    enable_request_id_logging()
    late = CaptureHandler(logging.Formatter(
        "%(request_id)s %(message)s", defaults={REQUEST_ID_ATTR: NO_REQUEST}))
    root = logging.getLogger()
    root.addHandler(late)
    try:
        logging.getLogger("x").warning("late handler")
        assert late.records[0].getMessage() == "late handler"
    finally:
        root.removeHandler(late)


# --- Propagation / third-party handler scenarios -------------------------------

def test_child_logger_records_are_tagged_through_root_handler(root_capture, pushed_request):
    """structlog/loguru-style: child loggers propagate to root handlers."""
    enable_request_id_logging()
    logging.getLogger("some.third.party.lib").error("propagated")
    assert root_capture.records[0].request_id == id(pushed_request)


def test_sentry_style_extra_handler_without_filter_never_raises(root_capture, pushed_request):
    """A handler added later with a non-defaults formatter must not crash emit."""
    logging.raiseExceptions = False  # production mode
    strict = CaptureHandler(logging.Formatter("%(request_id)s %(message)s"))
    root = logging.getLogger()
    root.addHandler(strict)
    try:
        enable_request_id_logging()
        logging.getLogger("x").warning("mixed handlers")  # must not raise
        assert len(root_capture.records) == 1
    finally:
        root.removeHandler(strict)


def test_raiseexceptions_false_swallows_everything(root_capture):
    logging.raiseExceptions = False
    enable_request_id_logging()
    logging.getLogger("x").warning("prod mode")
    assert len(root_capture.records) == 1


# --- End-to-end through a real TG app -----------------------------------------

def test_app_with_flag_enabled_tags_logs_during_request():
    from .base import make_app
    from tg import expose
    from tg.controllers import TGController

    seen = {}

    class Root(TGController):
        @expose()
        def index(self):
            import tg
            seen["request"] = tg.request._current_obj()
            logging.getLogger("e2e").warning("inside request")
            return "ok"

    handler = CaptureHandler()
    root_logger = logging.getLogger()
    root_logger.addHandler(handler)
    try:
        app = make_app(Root, config_options={"logging.request_id": True})
        app.get("/")
        assert seen["request"] is not None
        e2e = [r for r in handler.records if r.name == "e2e"]
        assert e2e and e2e[0].request_id == id(seen["request"])
        # After the request finished the proxy is popped.
        logging.getLogger("e2e").warning("outside request")
        outside = [r for r in handler.records if r.getMessage() == "outside request"]
        assert outside[0].request_id == NO_REQUEST
    finally:
        root_logger.removeHandler(handler)
        disable_request_id_logging()


def test_app_without_flag_does_not_install_filter():
    from .base import make_app
    from tg.controllers import TGController

    root_logger = logging.getLogger()
    handler = CaptureHandler()
    root_logger.addHandler(handler)
    try:
        make_app(TGController)  # no logging.request_id
        assert not any(
            isinstance(f, RequestIdFilter) for f in handler.filters)
    finally:
        root_logger.removeHandler(handler)
        disable_request_id_logging()
