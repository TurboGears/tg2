import logging
from contextlib import contextmanager

from repoze.who.api import APIFactory
from repoze.who.middleware import (
    ChallengeDeciderRequired,
    ExactlyOneOfRequestClassifierAndClassifier,
    NoChallengersFound,
)
from webob.response import iter_close

from ..configuration.auth.setup import _AuthenticationForgerPlugin
from ..configurator.components.auth import SimpleAuthenticationConfigurationComponent
from .base import ApplicationWrapper


class AuthenticationApplicationWrapper(ApplicationWrapper):
    """Run repoze.who authentication inside the TurboGears request context."""

    def __init__(self, handler, config):
        super().__init__(handler, config)
        options = SimpleAuthenticationConfigurationComponent.configure_auth(config)
        self.api_factory = None
        if options is None:
            return
        args, skip_authn = options
        if skip_authn:
            forger = (
                "auth_forger",
                _AuthenticationForgerPlugin(
                    fake_user_key=args.get("remote_user_key", "REMOTE_USER")
                ),
            )
            args["identifiers"].insert(0, forger)
            args["authenticators"] = [forger]
            args["challengers"] = [forger]
            args["remote_user_key"] = "repoze.who.testutil.userid"

        self.remote_user_key = args.pop("remote_user_key", "REMOTE_USER")
        log_stream = args.pop("log_stream", None)
        log_level = args.pop("log_level")
        self.logger = None
        if isinstance(log_stream, logging.Logger):
            self.logger = log_stream
        elif log_stream:
            handler = logging.StreamHandler(log_stream)
            handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
            self.logger = logging.Logger("repoze.who")
            self.logger.addHandler(handler)
            self.logger.setLevel(log_level)

        classifier = args.pop("classifier", None)
        request_classifier = args.pop("request_classifier", None)
        if request_classifier is not None and classifier is not None:
            raise ExactlyOneOfRequestClassifierAndClassifier()
        if request_classifier is None:
            request_classifier = classifier
        if request_classifier is None:
            raise ExactlyOneOfRequestClassifierAndClassifier()
        if args.get("challenge_decider") is None:
            raise ChallengeDeciderRequired()
        self.api_factory = APIFactory(
            request_classifier=request_classifier,
            remote_user_key=self.remote_user_key,
            logger=self.logger,
            **args,
        )

    @property
    def injected(self):
        return self.api_factory is not None

    def __call__(self, controller, environ, context):
        if self.remote_user_key in environ:
            return self.next_handler(controller, environ, context)

        api = self.api_factory(environ)
        environ["repoze.who.plugins"] = api.name_registry
        environ["repoze.who.logger"] = self.logger

        def downstream(environ, start_response):
            @contextmanager
            def active_environ():
                original_environ = context.request.environ
                cache = context.request.__dict__
                original_args_params = cache.pop("args_params", None)
                context.request._fast_setattr("environ", environ)
                try:
                    yield
                finally:
                    context.request._fast_setattr("environ", original_environ)
                    cache.pop("args_params", None)
                    if original_args_params is not None:
                        cache["args_params"] = original_args_params

            with active_environ():
                result = self.next_handler(controller, environ, context)(
                    environ, start_response
                )
                iterator = iter(result)

            def stream():
                try:
                    yield
                    while True:
                        with active_environ():
                            try:
                                chunk = next(iterator)
                            except StopIteration:
                                return
                        yield chunk
                finally:
                    with active_environ():
                        iter_close(result)

            body = stream()
            next(body)
            return body

        environ["repoze.who.application"] = downstream
        if self.logger:
            self.logger.info("authentication started for %s", environ.get("PATH_INFO"))
        api.authenticate()
        app = environ.pop("repoze.who.application")

        def streaming_response(app):
            captured = []
            pending = []
            response_start = [None]

            def start_response(status, headers, exc_info=None):
                if exc_info is not None and response_start[0] is not None:
                    response_start[0](status, headers, exc_info)
                captured[:] = [status, headers]
                return pending.append

            if context.request.is_body_seekable:
                context.request.body_file_raw.seek(0)
            original_iter = app(environ, start_response)
            iterator = iter(original_iter)
            try:
                while not captured:
                    pending.append(next(iterator))
            except BaseException:
                iter_close(original_iter)
                raise

            def stream():
                try:
                    yield
                    while True:
                        yield from pending
                        pending.clear()
                        try:
                            chunk = next(iterator)
                        except StopIteration:
                            yield from pending
                            break
                        yield from pending
                        pending.clear()
                        yield chunk
                finally:
                    iter_close(original_iter)

            body = stream()
            next(body)

            class StreamingResponse(context.request.ResponseClass):
                def __call__(self, environ, start_response):
                    response_start[0] = start_response
                    return super().__call__(environ, start_response)

            response = StreamingResponse(
                status=captured[0], headerlist=list(captured[1]), app_iter=body
            )
            return response

        if app is downstream:
            context.request.__dict__.pop("args_params", None)
            response = context.request.get_response(
                self.next_handler(controller, environ, context)
            )
        else:
            response = streaming_response(app)

        if api.challenge_decider(environ, response.status, response.headerlist):
            if self.logger:
                self.logger.info("challenge required")
            app = api.challenge(response.status, response.headerlist)
            app_iter = response.app_iter
            close = getattr(app_iter, "close", None)
            try:
                if app is not None:
                    for chunk in app_iter:
                        pass
            finally:
                if close is not None:
                    close()
            if app is None:
                raise NoChallengersFound()
            response = streaming_response(app)
            return response

        if self.logger:
            self.logger.info("no challenge required")
        response.headers.extend(api.remember())
        return response
