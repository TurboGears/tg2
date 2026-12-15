import pytest
from zope.interface import implementer
from repoze.who.interfaces import IIdentifier, IAuthenticator

from tg import expose, request
from tg.controllers import TGController
from .base import make_app


def test_authentication_runs_inside_tg_context():
    seen = []

    @implementer(IIdentifier, IAuthenticator)
    class Plugin:
        def identify(self, environ):
            seen.append((request.path, environ['PATH_INFO']))
            return {'login': 'alice'}

        def authenticate(self, environ, identity):
            return identity['login']

        def remember(self, environ, identity):
            return []

        def forget(self, environ, identity):
            return []

    class Root(TGController):
        @expose()
        def index(self):
            return request.environ['repoze.who.identity']['repoze.who.userid']

    plugin = Plugin()
    app = make_app(Root, config_options={
        'sa_auth.enabled': True, 'sa_auth.cookie_secret': 'secret',
        'sa_auth.identifiers': [('custom', plugin)],
        'sa_auth.authenticators': [('custom', plugin)],
        'sa_auth.form_identifies': False,
    })
    assert app.get('/').text == 'alice'
    assert seen == [('/', '/')]


def test_external_middleware_environ_and_repoze_api_reach_controller():
    from webtest import TestApp

    seen = []

    @implementer(IIdentifier, IAuthenticator)
    class Plugin:
        def identify(self, environ):
            seen.append((environ['PATH_INFO'], environ['HTTP_X_UPSTREAM']))

        def authenticate(self, environ, identity):
            if identity.get('login') == 'alice':
                return 'alice'

        def remember(self, environ, identity):
            return [('X-Remembered', identity['login'])]

        def forget(self, environ, identity):
            return []

    plugin = Plugin()

    class Root(TGController):
        @expose()
        def target(self):
            environ = request.environ
            assert environ['repoze.who.plugins']['custom'] is plugin
            identity, headers = environ['repoze.who.api'].login(
                {'login': 'alice'}, identifier_name='custom')
            return environ['HTTP_X_UPSTREAM'] + ':' + identity['repoze.who.userid'] + ':' + headers[0][1]

    app = make_app(Root, config_options={
        'sa_auth.enabled': True, 'sa_auth.cookie_secret': 'secret',
        'sa_auth.identifiers': [('custom', plugin)],
        'sa_auth.authenticators': [('custom', plugin)],
        'sa_auth.form_identifies': False,
    })

    def middleware(environ, start_response):
        environ['PATH_INFO'] = '/target'
        environ['HTTP_X_UPSTREAM'] = 'modified'
        return app.app(environ, start_response)

    assert TestApp(middleware).get('/original').text == 'modified:alice:alice'
    assert seen == [('/target', 'modified')]


def test_form_login_logout_and_challenge():
    from tg.configuration.auth import TGAuthMetadata
    from tg.controllers.util import abort

    class Metadata(TGAuthMetadata):
        def authenticate(self, environ, identity):
            if identity.get('login') == 'alice' and identity.get('password') == 'pw':
                return 'alice'

        def get_user(self, identity, userid):
            return userid

    class Root(TGController):
        @expose()
        def index(self):
            return request.identity.get('user', 'anonymous') if request.identity else 'anonymous'

        @expose()
        def protected(self):
            abort(401)

        @expose()
        def login(self):
            return 'login page'

    app = make_app(Root, config_options={
        'sa_auth.enabled': True, 'sa_auth.cookie_secret': 'secret',
        'sa_auth.authmetadata': Metadata(),
        'sa_auth.post_login_url': '/signed-in', 'sa_auth.post_logout_url': '/signed-out',
    })
    assert app.get('/login').text == 'login page'
    assert '/login?' in app.get('/protected', status=302).location
    result = app.post('/login_handler', {'login': 'alice', 'password': 'pw', 'came_from': '/'}, status=302)
    assert 'authtkt=' in result.headers['Set-Cookie']
    assert result.location == 'http://localhost/signed-in?came_from=%2F'
    assert app.get('/').text == 'alice'
    result = app.get('/logout_handler', status=302)
    assert 'authtkt=' in result.headers['Set-Cookie']
    assert result.location == 'http://localhost/signed-out?came_from=%2F'
    assert app.get('/').text == 'anonymous'


def test_plugin_receives_body_and_can_replace_application():
    from webob import Response

    seen = []

    @implementer(IIdentifier)
    class Plugin:
        def identify(self, environ):
            seen.append((environ['PATH_INFO'], environ['QUERY_STRING'],
                         environ['SCRIPT_NAME'], environ['REQUEST_METHOD'],
                         environ['CONTENT_TYPE'], environ['CONTENT_LENGTH'],
                         environ['HTTP_AUTHORIZATION'], environ['HTTP_COOKIE'],
                         environ['wsgi.input'].read(int(environ['CONTENT_LENGTH']))))
            environ['repoze.who.application'] = Response('intercepted', status=202)

        def remember(self, environ, identity):
            return []

        def forget(self, environ, identity):
            return []

    app = make_app(config_options={
        'sa_auth.enabled': True, 'sa_auth.cookie_secret': 'secret',
        'sa_auth.identifiers': [('custom', Plugin())],
        'sa_auth.authenticators': [], 'sa_auth.form_identifies': False,
    })
    response = app.post('/anything?x=1', b'hello', content_type='text/plain',
                        headers={'Authorization': 'Basic abc', 'Cookie': 'session=example'},
                        extra_environ={'SCRIPT_NAME': '/mounted'}, status=202)
    assert response.text == 'intercepted'
    assert seen == [('/anything', 'x=1', '/mounted', 'POST', 'text/plain', '5',
                     'Basic abc', 'session=example', b'hello')]


def test_identifier_query_changes_reach_controller():
    seen = []

    @implementer(IIdentifier)
    class Plugin:
        def identify(self, environ):
            seen.append(request.args_params['value'])
            environ['QUERY_STRING'] = 'value=changed'

        def remember(self, environ, identity):
            return []

        def forget(self, environ, identity):
            return []

    class Root(TGController):
        @expose()
        def index(self, value):
            return value + ':' + request.args_params['value']

    app = make_app(Root, config_options={
        'sa_auth.enabled': True, 'sa_auth.cookie_secret': 'secret',
        'sa_auth.identifiers': [('custom', Plugin())],
        'sa_auth.authenticators': [], 'sa_auth.form_identifies': False,
    })
    assert app.get('/?value=original').text == 'changed:changed'
    assert seen == ['original']


def test_plugin_wrapped_application_uses_copied_environ():
    seen = []

    @implementer(IIdentifier)
    class Plugin:
        def identify(self, environ):
            seen.append(request.args_params['value'])
            downstream = environ['repoze.who.application']

            def app(environ, start_response):
                copied = environ.copy()
                copied['PATH_INFO'] = '/target'
                copied['QUERY_STRING'] = 'value=changed'
                copied['HTTP_X_CUSTOM'] = 'modified'
                result = downstream(copied, start_response)
                seen.append((request.path, request.environ.get('HTTP_X_CUSTOM'),
                             request.args_params['value']))
                return result

            environ['repoze.who.application'] = app

        def remember(self, environ, identity):
            return []

        def forget(self, environ, identity):
            return []

    class Root(TGController):
        @expose()
        def target(self, value):
            return request.path + ':' + request.environ['HTTP_X_CUSTOM'] + ':' + value

    app = make_app(Root, config_options={
        'sa_auth.enabled': True, 'sa_auth.cookie_secret': 'secret',
        'sa_auth.identifiers': [('custom', Plugin())],
        'sa_auth.authenticators': [], 'sa_auth.form_identifies': False,
    })
    assert app.get('/?value=original').text == '/target:modified:changed'
    assert seen == ['original', ('/', None, 'original')]


def test_plugin_copied_environ_during_stream_and_close():
    from webob import Request

    seen = []

    @implementer(IIdentifier)
    class Plugin:
        def identify(self, environ):
            downstream = environ['repoze.who.application']

            def app(environ, start_response):
                copied = environ.copy()
                copied['QUERY_STRING'] = 'value=changed'
                copied['HTTP_X_CUSTOM'] = 'modified'
                result = downstream(copied, start_response)
                def body():
                    try:
                        for chunk in result:
                            seen.append(('outside', request.args_params['value'],
                                         request.environ.get('HTTP_X_CUSTOM')))
                            yield chunk
                    finally:
                        result.close()
                        seen.append(('after close', request.args_params['value'],
                                     request.environ.get('HTTP_X_CUSTOM')))
                return body()
            environ['repoze.who.application'] = app

        def remember(self, environ, identity):
            return []

        def forget(self, environ, identity):
            return []

    class Root(TGController):
        @expose()
        def index(self, value):
            def body():
                try:
                    yield (request.args_params['value'] + ':' + request.environ['HTTP_X_CUSTOM']).encode()
                finally:
                    seen.append(('close', request.args_params['value'],
                                 request.environ.get('HTTP_X_CUSTOM')))
            return body()

    app = make_app(Root, config_options={
        'sa_auth.enabled': True, 'sa_auth.cookie_secret': 'secret',
        'sa_auth.identifiers': [('custom', Plugin())],
        'sa_auth.authenticators': [], 'sa_auth.form_identifies': False,
    })
    result = app.app(Request.blank('/?value=original').environ, lambda status, headers: None)
    try:
        assert next(iter(result)) == b'changed:modified'
    finally:
        result.close()
    assert seen == [('outside', 'original', None), ('close', 'changed', 'modified'),
                    ('after close', 'original', None)]


def test_custom_challenger_receives_forget_headers():
    from repoze.who.interfaces import IChallenger
    from tg.controllers.util import abort
    from webob import Response

    @implementer(IIdentifier, IAuthenticator)
    class Plugin:
        def identify(self, environ):
            return {'login': 'alice'}

        def authenticate(self, environ, identity):
            return identity['login']

        def remember(self, environ, identity):
            return []

        def forget(self, environ, identity):
            return [('Set-Cookie', 'custom=; Max-Age=0; Path=/')]

    seen = []

    @implementer(IChallenger)
    class Challenger:
        def challenge(self, environ, status, app_headers, forget_headers):
            seen.append((status, list(app_headers), list(forget_headers)))
            return Response('custom challenge', status=403, headers=forget_headers)

    class Root(TGController):
        @expose()
        def index(self):
            from tg import response
            response.headers['X-Application'] = 'original'
            abort(401)

    plugin = Plugin()
    app = make_app(Root, config_options={
        'sa_auth.enabled': True, 'sa_auth.cookie_secret': 'secret',
        'sa_auth.identifiers': [('custom', plugin)],
        'sa_auth.authenticators': [('custom', plugin)],
        'sa_auth.challengers': [('custom', Challenger())],
        'sa_auth.form_identifies': False,
    })
    response = app.get('/', status=403)
    assert response.text == 'custom challenge'
    assert response.headers['Set-Cookie'] == 'custom=; Max-Age=0; Path=/'
    assert response.content_length == len(response.body)
    status, app_headers, forget_headers = seen[0]
    assert status == '401 Unauthorized'
    assert ('X-Application', 'original') in app_headers
    assert ('Set-Cookie', 'custom=; Max-Age=0; Path=/') in forget_headers


def test_custom_metadata_provider_enriches_request_identity():
    from repoze.who.interfaces import IMetadataProvider
    from tg.configuration.auth import TGAuthMetadata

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

    @implementer(IMetadataProvider)
    class Metadata:
        def add_metadata(self, environ, identity):
            identity['greeting'] = 'hello ' + identity['repoze.who.userid']

    class Root(TGController):
        @expose()
        def index(self):
            return request.identity['greeting']

    plugin = Plugin()
    app = make_app(Root, config_options={
        'sa_auth.enabled': True, 'sa_auth.cookie_secret': 'secret',
        'sa_auth.identifiers': [('custom', plugin)],
        'sa_auth.authenticators': [('custom', plugin)],
        'sa_auth.mdproviders': [('custom', Metadata())],
        'sa_auth.authmetadata': TGAuthMetadata(),
        'sa_auth.form_identifies': False,
    })
    assert app.get('/').text == 'hello alice'


def test_authentication_does_not_construct_repoze_middleware(monkeypatch):
    from tg.configuration.auth import setup

    def reject_middleware(*args, **kwargs):
        raise AssertionError('TG authentication must not construct middleware')

    monkeypatch.setattr(setup, 'PluggableAuthenticationMiddleware', reject_middleware)
    monkeypatch.setattr(setup, '_AuthenticationForgerMiddleware', reject_middleware)

    class Root(TGController):
        @expose()
        def index(self):
            identity = request.environ.get('repoze.who.identity')
            return identity['repoze.who.userid'] if identity else 'anonymous'

    app = make_app(Root, config_options={
        'sa_auth.enabled': True, 'skip_authentication': True,
    })
    assert app.get('/', extra_environ={'REMOTE_USER': 'alice'}).text == 'alice'
    app = make_app(Root, config_options={
        'sa_auth.enabled': True, 'sa_auth.cookie_secret': 'secret',
    })
    assert app.get('/').text == 'anonymous'


def test_authentication_falls_back_to_later_identity():
    seen = []

    @implementer(IIdentifier, IAuthenticator)
    class Plugin:
        def __init__(self, name, identity):
            self.name, self.identity = name, identity

        def identify(self, environ):
            seen.append(self.name)
            return self.identity

        def authenticate(self, environ, identity):
            if identity['login'] == 'alice':
                return 'alice'

        def remember(self, environ, identity):
            return []

        def forget(self, environ, identity):
            return []

    class Root(TGController):
        @expose()
        def index(self):
            return request.environ['repoze.who.identity']['repoze.who.userid']

    first = Plugin('first', {'login': 'invalid'})
    second = Plugin('second', {'login': 'alice'})
    app = make_app(Root, config_options={
        'sa_auth.enabled': True, 'sa_auth.cookie_secret': 'secret',
        'sa_auth.identifiers': [('first', first), ('second', second)],
        'sa_auth.authenticators': [('second', second)], 'sa_auth.form_identifies': False,
    })
    assert app.get('/').text == 'alice'
    assert seen == ['first', 'second']


@pytest.mark.parametrize("deferred", [False, True])
def test_challenge_unwinds_and_closes_streamed_response(deferred):
    events = []

    @implementer(IIdentifier)
    class Plugin:
        def identify(self, environ):
            def app(environ, start_response):
                if not deferred:
                    start_response('401 Unauthorized', [('Content-Type', 'text/plain')])
                def body():
                    try:
                        if deferred:
                            start_response('401 Unauthorized', [('Content-Type', 'text/plain')])
                        yield b'original'
                        events.append('unwound')
                    finally:
                        events.append('closed')
                return body()
            environ['repoze.who.application'] = app

        def remember(self, environ, identity):
            return []

        def forget(self, environ, identity):
            return []

    app = make_app(config_options={
        'sa_auth.enabled': True, 'sa_auth.cookie_secret': 'secret',
        'sa_auth.identifiers': [('custom', Plugin())],
        'sa_auth.authenticators': [], 'sa_auth.form_identifies': False,
    })
    assert '/login?' in app.get('/', status=302).location
    assert events == ['unwound', 'closed']


def test_plugin_replacement_streams_deferred_response():
    from webob import Request

    events = []

    @implementer(IIdentifier)
    class Plugin:
        def identify(self, environ):
            def app(environ, start_response):
                def body():
                    try:
                        start_response('202 Accepted', [('Content-Type', 'text/plain')])
                        events.append('first')
                        yield b'first'
                        events.append('second')
                        yield b'second'
                    finally:
                        events.append('closed')
                return body()
            environ['repoze.who.application'] = app

        def remember(self, environ, identity):
            return []

        def forget(self, environ, identity):
            return []

    app = make_app(config_options={
        'sa_auth.enabled': True, 'sa_auth.cookie_secret': 'secret',
        'sa_auth.identifiers': [('custom', Plugin())],
        'sa_auth.authenticators': [], 'sa_auth.form_identifies': False,
    })
    captured = []
    result = app.app(Request.blank('/').environ, lambda status, headers, exc_info=None: captured.append((status, headers)))
    try:
        assert captured[0][0] == '202 Accepted'
        assert events == ['first']
        assert next(iter(result)) == b'first'
        assert events == ['first']
        assert next(iter(result)) == b'second'
        assert events == ['first', 'second']
    finally:
        result.close()
    assert events == ['first', 'second', 'closed']


def test_plugin_replacement_can_replace_unsent_headers_with_exc_info():
    import sys

    @implementer(IIdentifier)
    class Plugin:
        def identify(self, environ):
            def app(environ, start_response):
                start_response('200 OK', [('Content-Type', 'text/plain')])
                try:
                    raise ValueError('replacement')
                except ValueError:
                    start_response('202 Accepted', [('Content-Type', 'text/plain'),
                                                    ('X-Replaced', 'yes')], sys.exc_info())
                return [b'recovered']
            environ['repoze.who.application'] = app

        def remember(self, environ, identity):
            return []

        def forget(self, environ, identity):
            return []

    app = make_app(config_options={
        'sa_auth.enabled': True, 'sa_auth.cookie_secret': 'secret',
        'sa_auth.identifiers': [('custom', Plugin())],
        'sa_auth.authenticators': [], 'sa_auth.form_identifies': False,
    })
    response = app.get('/', status=202)
    assert response.headers['X-Replaced'] == 'yes'
    assert response.body == b'recovered'


def test_challenge_drains_response_that_replaces_unsent_headers():
    import sys

    events = []

    @implementer(IIdentifier)
    class Plugin:
        def identify(self, environ):
            def app(environ, start_response):
                start_response('401 Unauthorized', [('Content-Type', 'text/plain')])
                def body():
                    try:
                        raise ValueError('recovered')
                    except ValueError:
                        start_response('500 Internal Server Error',
                                       [('Content-Type', 'text/plain')], sys.exc_info())
                    yield b'recovered'
                    events.append('drained')
                return body()
            environ['repoze.who.application'] = app

        def remember(self, environ, identity):
            return []

        def forget(self, environ, identity):
            return []

    app = make_app(config_options={
        'sa_auth.enabled': True, 'sa_auth.cookie_secret': 'secret',
        'sa_auth.identifiers': [('custom', Plugin())],
        'sa_auth.authenticators': [], 'sa_auth.form_identifies': False,
    })
    assert '/login?' in app.get('/', status=302).location
    assert events == ['drained']


@pytest.mark.parametrize('headers, expected, body', [
    ({'If-None-Match': '"version"'}, '304 Not Modified', b''),
    ({'Range': 'bytes=0-2'}, '206 Partial Content', b'hel'),
])
def test_challenge_decider_sees_conditional_response_status(headers, expected, body):
    from tg import response

    seen = []

    def decider(environ, status, headers):
        seen.append(status)
        return False

    class Root(TGController):
        @expose()
        def index(self):
            response.conditional_response = True
            response.etag = 'version'
            return 'hello'

    app = make_app(Root, config_options={
        'sa_auth.enabled': True, 'sa_auth.cookie_secret': 'secret',
        'sa_auth.challenge_decider': decider,
    })
    result = app.get('/', headers=headers, status=int(expected[:3]))
    assert result.status == expected
    assert result.body == body
    assert seen == [expected]


def test_custom_challenger_streams_deferred_response():
    from repoze.who.interfaces import IChallenger
    from tg.controllers.util import abort
    from webob import Request

    events = []

    @implementer(IChallenger)
    class Challenger:
        def challenge(self, environ, status, app_headers, forget_headers):
            def app(environ, start_response):
                def body():
                    try:
                        start_response('403 Forbidden', [('Content-Type', 'text/plain')])
                        events.append('first')
                        yield b'first'
                        events.append('second')
                        yield b'second'
                    finally:
                        events.append('closed')
                return body()
            return app

    class Root(TGController):
        @expose()
        def index(self):
            abort(401)

    app = make_app(Root, config_options={
        'sa_auth.enabled': True, 'sa_auth.cookie_secret': 'secret',
        'sa_auth.challengers': [('custom', Challenger())],
    })
    captured = []
    result = app.app(Request.blank('/').environ, lambda status, headers, exc_info=None: captured.append((status, headers)))
    try:
        assert captured[0][0] == '403 Forbidden'
        assert events == ['first']
        assert next(iter(result)) == b'first'
        assert next(iter(result)) == b'second'
    finally:
        result.close()
    assert events == ['first', 'second', 'closed']


def test_custom_challenger_can_replace_unsent_headers_with_exc_info():
    import sys
    from repoze.who.interfaces import IChallenger
    from tg.controllers.util import abort

    @implementer(IChallenger)
    class Challenger:
        def challenge(self, environ, status, app_headers, forget_headers):
            def app(environ, start_response):
                start_response('401 Unauthorized', [('Content-Type', 'text/plain')])
                try:
                    raise ValueError('replacement')
                except ValueError:
                    start_response('403 Forbidden', [('Content-Type', 'text/plain'),
                                                     ('X-Replaced', 'yes')], sys.exc_info())
                return [b'recovered']
            return app

    class Root(TGController):
        @expose()
        def index(self):
            abort(401)

    app = make_app(Root, config_options={
        'sa_auth.enabled': True, 'sa_auth.cookie_secret': 'secret',
        'sa_auth.challengers': [('custom', Challenger())],
    })
    response = app.get('/', status=403)
    assert response.headers['X-Replaced'] == 'yes'
    assert response.body == b'recovered'


def test_force_login_and_logout_persist_identity():
    from tg.controllers.util import auth_force_login, auth_force_logout

    class Root(TGController):
        @expose()
        def index(self):
            identity = request.environ.get('repoze.who.identity')
            return identity['repoze.who.userid'] if identity else 'anonymous'

        @expose()
        def login(self):
            auth_force_login('alice')
            return 'logged in'

        @expose()
        def logout(self):
            auth_force_logout()
            return 'logged out'

    app = make_app(Root, config_options={
        'sa_auth.enabled': True, 'sa_auth.cookie_secret': 'secret',
    })
    assert app.get('/').text == 'anonymous'
    response = app.get('/login')
    assert 'authtkt=' in response.headers['Set-Cookie']
    assert app.get('/').text == 'alice'
    response = app.get('/logout')
    assert 'authtkt=' in response.headers['Set-Cookie']
    assert app.get('/').text == 'anonymous'


@pytest.mark.parametrize('status', [401, 403])
def test_disable_auth_challenger_preserves_controller_response(status):
    from tg.controllers.util import abort

    class Root(TGController):
        @expose()
        def index(self):
            request.disable_auth_challenger()
            abort(status, detail='original error')

    app = make_app(Root, config_options={
        'sa_auth.enabled': True, 'sa_auth.cookie_secret': 'secret',
    })
    response = app.get('/', status=status)
    assert 'original error' in response.text
    assert 'Location' not in response.headers


def test_remote_user_bypasses_identifiers():
    seen = []

    @implementer(IIdentifier)
    class Plugin:
        def identify(self, environ):
            seen.append(environ['PATH_INFO'])

        def remember(self, environ, identity):
            return []

        def forget(self, environ, identity):
            return []

    class Root(TGController):
        @expose()
        def index(self):
            identity = request.environ.get('repoze.who.identity')
            return identity['repoze.who.userid'] if identity else 'anonymous'

    app = make_app(Root, config_options={
        'sa_auth.enabled': True, 'sa_auth.cookie_secret': 'secret',
        'sa_auth.identifiers': [('custom', Plugin())],
        'sa_auth.authenticators': [], 'sa_auth.form_identifies': False,
    })
    assert app.get('/', extra_environ={
        'REMOTE_USER': 'alice', 'repoze.who.identity': {'repoze.who.userid': 'alice'},
    }).text == 'alice'
    assert seen == []
    assert app.get('/').text == 'anonymous'
    assert seen == ['/']


def test_auth_metadata_enriches_authenticated_identity():
    from tg.configuration.auth import TGAuthMetadata

    class Metadata(TGAuthMetadata):
        def authenticate(self, environ, identity):
            if identity.get('login') == 'alice' and identity.get('password') == 'pw':
                return 'alice'

        def get_user(self, identity, userid):
            return 'user:' + userid

        def get_groups(self, identity, userid):
            return ['group:' + userid]

        def get_permissions(self, identity, userid):
            return ['permission:' + userid]

    class Root(TGController):
        @expose()
        def index(self):
            if request.identity is None:
                return 'anonymous'
            identity = request.identity
            return '|'.join([identity['repoze.who.userid'], identity['user'],
                             identity['groups'][0], identity['permissions'][0]])

    app = make_app(Root, config_options={
        'sa_auth.enabled': True, 'sa_auth.cookie_secret': 'secret',
        'sa_auth.authmetadata': Metadata(), 'sa_auth.post_login_url': '/',
    })
    assert app.get('/').text == 'anonymous'
    app.post('/login_handler', {'login': 'alice', 'password': 'pw'}, status=302)
    assert app.get('/').text == 'alice|user:alice|group:alice|permission:alice'


def test_enabled_challenger_preserves_forbidden_response():
    from tg.controllers.util import abort

    class Root(TGController):
        @expose()
        def index(self):
            abort(403, detail='access denied')

    app = make_app(Root, config_options={
        'sa_auth.enabled': True, 'sa_auth.cookie_secret': 'secret',
    })
    response = app.get('/', status=403)
    assert 'access denied' in response.text
    assert 'Location' not in response.headers


@pytest.mark.parametrize('challenger', [False, True])
@pytest.mark.parametrize('first_chunk', [None, b'', b'first'])
def test_streaming_auth_app_replaces_headers_until_sent(challenger, first_chunk):
    import sys
    from repoze.who.interfaces import IChallenger
    from tg.controllers.util import abort
    from webob import Request

    def replacement(environ, start_response):
        start_response('200 OK', [('Content-Type', 'text/plain')])
        def body():
            if first_chunk is not None:
                yield first_chunk
            try:
                raise ValueError('recovered')
            except ValueError:
                start_response('202 Accepted', [('Content-Type', 'text/plain'),
                                                ('X-Replaced', 'yes')], sys.exc_info())
            yield b'recovered'
        return body()

    @implementer(IIdentifier)
    class Plugin:
        def identify(self, environ):
            environ['repoze.who.application'] = replacement

        def remember(self, environ, identity):
            return []

        def forget(self, environ, identity):
            return []

    @implementer(IChallenger)
    class Challenger:
        def challenge(self, environ, status, app_headers, forget_headers):
            return replacement

    class Root(TGController):
        @expose()
        def index(self):
            abort(401)

    options = {'sa_auth.enabled': True, 'sa_auth.cookie_secret': 'secret'}
    if challenger:
        options['sa_auth.challengers'] = [('custom', Challenger())]
    else:
        options.update({'sa_auth.identifiers': [('custom', Plugin())],
                        'sa_auth.authenticators': [], 'sa_auth.form_identifies': False})
    app = make_app(Root, config_options=options)
    captured = []
    sent = [False]

    def start_response(status, headers, exc_info=None):
        if exc_info and sent[0]:
            raise exc_info[1].with_traceback(exc_info[2])
        captured[:] = [status, dict(headers)]

    result = app.app(Request.blank('/').environ, start_response)
    try:
        iterator = iter(result)
        if first_chunk is not None:
            assert next(iterator) == first_chunk
        if first_chunk:
            sent[0] = True
            with pytest.raises(ValueError, match='recovered'):
                next(iterator)
        else:
            assert next(iterator) == b'recovered'
            assert captured[0] == '202 Accepted'
            assert captured[1]['X-Replaced'] == 'yes'
    finally:
        result.close()
