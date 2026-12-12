import ntpath
from datetime import datetime
from pathlib import PureWindowsPath

import pytest
from webob import Request
from webob.exc import HTTPBadRequest
from webtest import TestApp

import tg.support.statics as statics
from tg.support.statics import FileServeApp, StaticsMiddleware


def FakeApp(environ, start_response):
    return ['APP']


class WindowsPath(PureWindowsPath):
    """PureWindowsPath with a concrete-style resolve() so Windows path
    semantics (backslash separators, ``..`` collapsing) can be simulated
    on POSIX CI."""

    def resolve(self, strict=False):
        return type(self)(ntpath.abspath(ntpath.normpath(str(self))))

class TestStatics(object):
    def setup_method(self):
        self.app = TestApp(StaticsMiddleware(FakeApp, './tests'))

    def test_plain_request(self):
        r = self.app.get('/test.html')
        assert 'Welcome to TurboGears 2.0' in r

    def test_unknown_content_type(self):
        r = self.app.get('/empty_file.unknown')
        assert r.content_type == 'application/octet-stream'
        assert 'EMPTY' in r

    def test_if_modified_since(self):
        r = self.app.get('/empty_file.unknown', headers={'If-Modified-Since':'Sat, 29 Oct 1994 19:43:31 GMT'})
        assert 'EMPTY' in r

    def test_if_modified_since_invalid_date(self):
        with pytest.raises(HTTPBadRequest):
           r = self.app.get('/empty_file.unknown', headers={'If-Modified-Since':'This is not a date'})

    def test_if_modified_since_future(self):
        next_year = datetime.utcnow()
        next_year.replace(year=next_year.year+1)

        r = self.app.get('/empty_file.unknown',
                         headers={'If-Modified-Since':FileServeApp.make_date(next_year)},
                         status=304)

    def test_if_none_match(self):
        r = self.app.get('/empty_file.unknown')
        etag = r.headers['ETag']

        r = self.app.get('/empty_file.unknown', headers={'If-None-Match':etag}, status=304)

    def test_if_none_match_different(self):
        r = self.app.get('/empty_file.unknown', headers={'If-None-Match':'Probably-Not-The-Etag'})
        assert 'EMPTY' in r

    def test_make_date(self):
        res = FileServeApp.make_date(datetime(2000, 1, 1, 0, 0, 0, 0))
        assert res == 'Sat, 01 Jan 2000 00:00:00 GMT'

    def test_304_on_post(self):
        r = self.app.post('/empty_file.unknown', status=304)

    def test_forbidden_path(self):
        r = self.app.get('/missing/../test.html', status=404)
        assert 'Out of bounds' in r

    def test_url_encoded_traversal(self):
        r = self.app.get('/%2e%2e/%2e%2e/etc/passwd', status=404)
        assert 'Out of bounds' in r

    def test_nul_byte_path(self):
        r = self.app.get('/css/foo%00bar.css', status=404)
        assert 'Out of bounds' in r

    @pytest.mark.parametrize('payload', [
        r'/..\..\..\Windows\win.ini',
        r'/css/..\..\..\inetpub\wwwroot\web.config',
        r'/..\..\app\config\app.ini',
        '/..%5C..%5C..%5CWindows%5Cwin.ini',
        '/css/..%5C..%5C..%5Cinetpub%5Cwwwroot%5Cweb.config',
        '/C:/Windows/win.ini',
        r'/C:\Windows\win.ini',
        r'/C:Windows\win.ini',
    ])
    def test_backslash_traversal_windows_semantics(self, monkeypatch, payload):
        monkeypatch.setattr(statics, 'Path', WindowsPath)
        app = TestApp(StaticsMiddleware(FakeApp, './tests'))
        r = app.get(payload, status=404)
        assert 'Out of bounds' in r

    def test_unc_path_neutralized_windows_semantics(self, monkeypatch):
        monkeypatch.setattr(statics, 'Path', WindowsPath)

        def app(environ, start_response):
            start_response('200 OK', [('Content-Type', 'text/plain')])
            return [b'APP']

        wrapped = TestApp(StaticsMiddleware(app, './tests'))
        # lstrip('/') turns //server/share/x into an in-root relative path,
        # so it falls through to the app instead of escaping the root
        r = wrapped.get('//server/share/x')
        assert r.text == 'APP'

    def test_symlink_loop_no_500(self, tmp_path):
        def app(environ, start_response):
            start_response('200 OK', [('Content-Type', 'text/plain')])
            return [b'APP']

        root = tmp_path / 'static'
        root.mkdir()
        (root / 'loop').symlink_to('loop')
        wrapped = TestApp(StaticsMiddleware(app, str(root)))
        # Python <= 3.12: resolve() raises RuntimeError -> 404
        # Python >= 3.13: resolve() returns the in-root loop path -> app
        r = wrapped.get('/loop', status=[200, 404])
        assert r.status_int in (200, 404)

    def test_nested_path_served(self, tmp_path):
        css = tmp_path / 'sub' / 'dir' / 'file.css'
        css.parent.mkdir(parents=True)
        css.write_text('body {}')
        app = TestApp(StaticsMiddleware(FakeApp, str(tmp_path)))
        r = app.get('/sub/dir/file.css')
        assert r.status_code == 200
        assert 'body {}' in r

    def test_symlink_escaping_root_refused(self, tmp_path):
        outside = tmp_path / 'outside.txt'
        outside.write_text('SECRET')
        root = tmp_path / 'static'
        root.mkdir()
        (root / 'link.txt').symlink_to(outside)
        app = TestApp(StaticsMiddleware(FakeApp, str(root)))
        r = app.get('/link.txt', status=404)
        assert 'Out of bounds' in r

    def test_symlink_created_after_first_request_refused(self, tmp_path):
        def app(environ, start_response):
            start_response('200 OK', [('Content-Type', 'text/plain')])
            return [b'APP']

        outside = tmp_path / 'outside.txt'
        outside.write_text('SECRET')
        root = tmp_path / 'static'
        root.mkdir()
        wrapped = TestApp(StaticsMiddleware(app, str(root)))
        r = wrapped.get('/new.txt')
        assert r.text == 'APP'
        (root / 'new.txt').symlink_to(outside)
        r = wrapped.get('/new.txt', status=404)
        assert 'Out of bounds' in r

    def test_FileApp_non_existing_file(self):
        fa = TestApp(FileServeApp('this_does_not_exists.unknown', 0))
        r = fa.get('/', status=403)
        assert '403' in r

    def test_wsgi_file_wrapper(self):
        class DummyWrapper(object):
            def __init__(self, file, block_size):
                self.file = file
                self.block_size = block_size

        environ = {
            'wsgi.url_scheme': 'http',
            'wsgi.version':(1,0),
            'wsgi.file_wrapper': DummyWrapper,
            'SERVER_NAME': 'somedomain.com',
            'SERVER_PORT': '8080',
            'PATH_INFO': '/index.html',
            'SCRIPT_NAME': '',
            'REQUEST_METHOD': 'GET',
            }

        app = FileServeApp('./tests/test.html', 3600)
        app_iter = Request(environ).send(app).app_iter
        assert isinstance(app_iter, DummyWrapper)
        assert b'Welcome to TurboGears 2.0' in app_iter.file.read()
        app_iter.file.close()
