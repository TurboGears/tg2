from repoze.who.interfaces import IAuthenticator, IChallenger, IIdentifier
from webob import Response
from zope.interface import implementer

from tg import expose, request
from tg.configuration.auth import TGAuthMetadata
from tg.controllers import TGController
from .base import make_app


def test_authentication_and_identity_wrapper_order(monkeypatch):
    from tg.appwrappers.auth import AuthenticationApplicationWrapper
    from tg.appwrappers.caching import CacheApplicationWrapper
    from tg.appwrappers.errorpage import ErrorPageApplicationWrapper
    from tg.appwrappers.i18n import I18NApplicationWrapper
    from tg.appwrappers.identity import IdentityApplicationWrapper
    from tg.appwrappers.session import SessionApplicationWrapper

    events = []
    wrappers = (AuthenticationApplicationWrapper, IdentityApplicationWrapper,
                SessionApplicationWrapper, ErrorPageApplicationWrapper,
                I18NApplicationWrapper, CacheApplicationWrapper)
    for wrapper in wrappers:
        original = wrapper.__call__

        def observe(self, controller, environ, context, original=original, name=wrapper.__name__):
            identity = environ.get('repoze.who.identity')
            events.append((name, identity.get('repoze.who.userid') if identity else None,
                           identity.get('user') if identity else None))
            return original(self, controller, environ, context)

        monkeypatch.setattr(wrapper, '__call__', observe)

    @implementer(IIdentifier, IAuthenticator)
    class Plugin:
        def identify(self, environ):
            return {'login': 'alice'}

        def authenticate(self, environ, identity):
            return identity['login']

        def remember(self, environ, identity):
            return []

        def forget(self, environ, identity):
            return []

    class Metadata(TGAuthMetadata):
        def get_user(self, identity, userid):
            return 'user:' + userid

    class Root(TGController):
        @expose()
        def index(self):
            return request.identity['user']

    plugin = Plugin()
    app = make_app(Root, with_errors=True, config_options={
        'sa_auth.enabled': True, 'sa_auth.cookie_secret': 'secret',
        'sa_auth.identifiers': [('custom', plugin)],
        'sa_auth.authenticators': [('custom', plugin)],
        'sa_auth.authmetadata': Metadata(), 'sa_auth.form_identifies': False,
    })
    assert app.get('/').text == 'user:alice'
    assert events == [
        ('AuthenticationApplicationWrapper', None, None),
        ('ErrorPageApplicationWrapper', 'alice', None),
        ('CacheApplicationWrapper', 'alice', None),
        ('SessionApplicationWrapper', 'alice', None),
        ('IdentityApplicationWrapper', 'alice', None),
        ('I18NApplicationWrapper', 'alice', 'user:alice'),
    ]


def test_custom_decider_challenges_non_default_status():
    from tg import response

    seen = []

    def decider(environ, status, headers):
        seen.append(status)
        return status.startswith('418 ')

    @implementer(IChallenger)
    class Challenger:
        def challenge(self, environ, status, app_headers, forget_headers):
            seen.append(status)
            return Response('custom challenge', status=403)

    class Root(TGController):
        @expose()
        def index(self):
            response.status = 418
            return 'original'

    app = make_app(Root, config_options={
        'sa_auth.enabled': True, 'sa_auth.cookie_secret': 'secret',
        'sa_auth.challenge_decider': decider,
        'sa_auth.challengers': [('custom', Challenger())],
    })
    result = app.get('/', status=403)
    assert result.text == 'custom challenge'
    assert seen == ["418 I'm a teapot", "418 I'm a teapot"]
