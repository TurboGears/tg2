# -*- coding: utf-8 -*-

from webob import Request, Response

from tests.base import (
    TestWSGIController,
    make_app,
    setup_session_dir,
    teardown_session_dir,
)
from tg.controllers import RestController, TGController
from tg.decorators import expose
from tg.util import no_warn


def setup_module():
    setup_session_dir()

def teardown_module():
    teardown_session_dir()


def wsgi_app(environ, start_response):
    req = Request(environ)
    if req.method == 'POST':
        resp = Response(req.POST['data'])
    else:
        resp = Response("Hello from %s/%s"%(req.script_name, req.path_info))
    return resp(environ, start_response)


class LookupHelper:
    def __init__(self, var):
        self.var = var

    @expose()
    def index(self):
        return self.var


class LookupController(TGController):

    @expose()
    def _lookup(self, a, *args):
        return LookupHelper(a), args


class DeprecatedLookupController(TGController):

    @expose()
    def _lookup(self, a, *args):
        return LookupHelper(a), args


class LookupAlwaysHelper:
    """for testing _dispatch"""

    def __init__(self, var):
        self.var = var

    def _setup_wsgiorg_routing_args(self, url_path, remainder, params):
        pass

    @expose()
    def always(self, *args, **kwargs):
        return 'always go here'

    def _dispatch(self, state, remainder):
        state.set_action(self.always, remainder)
        return state


class LookupAlwaysController(TGController):

    @expose()
    def _lookup(self, a, *args):
        return LookupAlwaysHelper(a), args


class CustomDispatchingSubController(TGController):

    @expose()
    def always(self, *args, **kwargs):
        return 'always go here'

    def _dispatch(self, state, remainder):
        state.set_action(self.always, remainder)
        return state


class OptionalArgumentRestController(RestController):

    @expose()
    def get_one(self, optional=None):
        return "SUBREST GET ONE"

    @expose()
    def put(self, optional=None):
        return "subrest put"

    @expose()
    def post(self, optional=None):
        return "subrest post"

    @expose()
    def edit(self, optional=None):
        return "subrest edit"

    @expose()
    def new(self, optional=None):
        return "subrest new"

    @expose()
    def get_delete(self, optional=None):
        return "subrest get delete"

    @expose()
    def post_delete(self, optional=None):
        return "subrest post delete"


class RequiredArgumentRestController(RestController):

    @expose()
    def get_one(self, something):
        return "subrest get one"

    @expose()
    def put(self, something):
        return "subrest put"

    @expose()
    def post(self, something):
        return "subrest post"

    @expose()
    def edit(self, something):
        return "subrest edit"

    @expose()
    def new(self):
        return "subrest new"

    @expose()
    def get_delete(self, something):
        return "subrest get delete"

    @expose()
    def post_delete(self, something):
        return "subrest post delete"


class VariableSubRestController(RestController):

    @expose()
    def get_one(self, *args):
        return "subrest get one"

    @expose()
    def put(self, *args):
        return "subrest put"

    @expose()
    def edit(self, *args):
        return "subrest edit"

    @expose()
    def new(self, *args):
        return "subrest new"

    @expose()
    def get_delete(self, *args):
        return "subrest get delete"

    @expose()
    def post_delete(self, *args):
        return "subrest post delete"


class SubRestController(RestController):

    @expose()
    def get_all(self):
        return "subrest get all"

    @expose()
    def get_one(self, nr):
        return "subrest get one %s" % nr

    @expose()
    def new(self):
        return "subrest new"

    @expose()
    def edit(self, nr):
        return "subrest edit %s" % nr

    @expose()
    def post(self):
        return "subrest post"

    @expose()
    def put(self, nr):
        return "subrest put %s" % nr

    @expose()
    def delete(self, nr):
        return f"subrest delete {nr}"

    @expose()
    def fxn(self):
        return "subrest fxn"

    @expose()
    def get_delete(self, nr):
        return "subrest get delete %s" % nr

    @expose()
    def post_delete(self, nr):
        return "subrest post delete %s" % nr


class VariableRestController(RestController):

    subrest = SubRestController()
    vsubrest = VariableSubRestController()

    @expose()
    def get_all(self):
        return "rest get all"

    @expose()
    def get_one(self, *args):
        return "rest get onE"

    @expose()
    def get_delete(self, *args):
        return "rest get delete"

    @expose()
    def post_delete(self, *args):
        return "rest post delete"


class ExtraRestController(RestController):

    @expose()
    def get_all(self):
        return "rest get all"

    @expose()
    def get_one(self, nr):
        return "rest get one %s" % nr

    @expose()
    def get_delete(self, nr):
        return "rest get delete %s" % nr

    @expose()
    def post_delete(self, nr):
        return "rest post delete %s" % nr

    class SubClass(TGController):
        @expose()
        def index(self):
            return "rest sub index"

    sub = SubClass()
    subrest = SubRestController()
    optsubrest = OptionalArgumentRestController()
    reqsubrest = RequiredArgumentRestController()

    @expose()
    def post_archive(self):
        return 'got to post archive'

    @expose()
    def get_archive(self):
        return 'got to get archive'


class BasicRestController(RestController):

    @expose()
    def get(self):
        return "rest get"

    @expose()
    def post(self):
        return "rest post"

    @expose()
    def put(self):
        return "rest put"

    @expose()
    def delete(self):
        return "rest delete"

    @expose()
    def new(self):
        return "rest new"
    @expose()
    def edit(self, *args, **kw):
        return "rest edit"

    @expose()
    def other(self):
        return "rest other"

    @expose()
    def archive(self):
        return 'got to archive'


class EmptyRestController(RestController):
    pass


class SubController(TGController):

    rest = BasicRestController()

    @expose()
    def sub_method(self, arg):
        return 'sub %s'%arg


class BasicTGController(TGController):

    sub = SubController()
    custom_dispatch = CustomDispatchingSubController()
    lookup = LookupController()
    deprecated_lookup = LookupController()
    lookup_dispatch = LookupAlwaysController()
    rest  = BasicRestController()
    rest2 = ExtraRestController()
    rest3 = VariableRestController()
    empty = EmptyRestController()

    @expose()
    def index(self, **kwargs):
        return 'hello world'

    @expose()
    def _default(self, *remainder):
        return "Main default page called for url /%s" % [str(r) for r in remainder]

    @expose()
    def hello(self, name, silly=None):
        return "Hello %s" % name


class BasicTGControllerNoDefault(TGController):

    @expose()
    def index(self, **kwargs):
        return 'hello world'


class TestTGControllerRoot(TestWSGIController):

    def setup_method(self):
        self.app = make_app(BasicTGControllerNoDefault)
        TestWSGIController.setup_method(self)

    def test_root_default_dispatch(self):
        self.app.get('/i/am/not/a/sub/controller', status=404)


class TestTGController(TestWSGIController):

    def setup_method(self):
        self.app = make_app(BasicTGController)
        TestWSGIController.setup_method(self)

    def test_lookup(self):
        r = self.app.get('/lookup/eye')
        msg = 'eye'
        assert msg in r, r

    def test_deprecated_lookup(self):
        r = self.app.get('/deprecated_lookup/eye')
        msg = 'eye'
        assert msg in r, r

    def test_lookup_with_dispatch(self):
        r = self.app.get('/lookup_dispatch/eye')
        msg = 'always'
        assert msg in r, r

    def test_root_method_dispatch(self):
        resp = self.app.get('/hello/Bob')
        assert "Hello Bob" in resp, resp

    def test_root_index_dispatch(self):
        resp = self.app.get('/')
        assert "hello world" in resp, resp

    def test_no_sub_index_dispatch(self):
        resp = self.app.get('/sub/')
        assert "['sub']" in resp, resp

    def test_root_default_dispatch(self):
        resp = self.app.get('/i/am/not/a/sub/controller')
        assert "['i', 'am', 'not', 'a', 'sub', 'controller']" in resp, resp

    def test_default_dispatch_not_found_in_sub_controller(self):
        resp = self.app.get('/sub/no/default/found')
        assert "['sub', 'no', 'default', 'found']" in resp, resp

    def test_root_method_dispatch_with_trailing_slash(self):
        resp = self.app.get('/hello/Bob/')
        assert "Hello Bob" in resp, resp

    def test_sub_method_dispatch(self):
        resp = self.app.get('/sub/sub_method/army of darkness')
        assert "sub army" in resp, resp

    def test_custom_dispatch(self):
        resp = self.app.get('/custom_dispatch/army of darkness')
        assert "always" in resp, resp

class TestRestController(TestWSGIController):

    def setup_method(self):
        self.app = make_app(BasicTGController)
        TestWSGIController.setup_method(self)

    def test_options(self):
        r = self.app.options('/rest/')
        assert r.status_int == 204 

    def test_options_preflight_custom_action(self):
        # options() wins over the named action, which would return 200 with its body.
        r = self.app.options('/rest2/post_archive')
        assert r.status_int == 204

    def test_options_preflight_reserved_verb_name(self):
        # options() wins over the reserved-name 405.
        r = self.app.options('/rest2/1/delete')
        assert r.status_int == 204

    def test_post(self):
        r = self.app.post('/rest/')
        assert 'rest post' in r, r

    def _test_non_resty(self):
        r = self.app.post('/rest/non_resty_thing')
        assert 'non_resty' in r, r

    def test_custom_action_simple_get(self):
        r = self.app.get('/rest/archive')
        assert 'got to archive' in r, r

    def test_custom_action_simple_post(self):
        r = self.app.post('/rest/archive')
        assert 'got to archive' in r, r

    def test_custom_action_simple_post_ignores_method_override(self):
        r = self.app.post('/rest?_method=archive')
        assert 'rest post' in r, r

    def test_custom_action_get(self):
        r = self.app.get('/rest2/get_archive')
        assert 'got to get archive' in r, r

    def test_custom_action_has_no_implicit_get_alias(self):
        r = self.app.get('/rest2/archive')
        assert 'rest get one archive' in r, r

    def test_custom_action_post(self):
        r = self.app.post('/rest2/post_archive')
        assert 'got to post archive' in r, r

    def test_get(self):
        r = self.app.get('/rest/')
        assert 'rest get' in r, r

    def test_collection_put_is_not_allowed(self):
        self.app.put('/rest/', status=405)

    def test_put_method_override_is_ignored(self):
        r = self.app.post('/rest?_method=PUT')
        assert 'rest post' in r, r

    def test_put_method_override_param_is_ignored(self):
        r = self.app.post('/rest', params={'_method':'PUT'})
        assert 'rest post' in r, r

    def test_get_with_put_override_is_ignored(self):
        r = self.app.get('/rest?_method=PUT')
        assert 'rest get' in r, r

    def test_get_with_delete_override_is_ignored(self):
        r = self.app.get('/rest?_method=DELETE')
        assert 'rest get' in r, r

    def test_get_with_post_override_is_ignored(self):
        r = self.app.get('/rest?_method=POST')
        assert 'rest get' in r, r

    def test_collection_delete_is_not_allowed(self):
        self.app.delete('/rest/', status=405)

    def test_delete_method_override_is_ignored(self):
        r = self.app.post('/rest/', params={'_method':'DELETE'})
        assert 'rest post' in r, r

    def test_get_all(self):
        r = self.app.get('/rest2/')
        assert 'rest get all' in r, r

    def test_get_one(self):
        r = self.app.get('/rest2/1')
        assert 'rest get one 1' in r, r

    def test_get_delete(self):
        r = self.app.get('/rest2/1/get_delete')
        assert 'rest get delete 1' in r, r

    def test_delete_is_reserved_as_an_action_name(self):
        self.app.get('/rest/delete', status=405)
        self.app.get('/rest2/1/delete', status=405)
        self.app.post('/rest2/1/delete', status=405)

    def test_post_delete_params_override_is_ignored(self):
        self.app.post('/rest2/1/subrest/2', params={'_method': 'DELETE'}, status=405)

    def test_post_delete_var_override_is_ignored(self):
        r = self.app.post('/rest3/a/b/c', params={'_method':'DELETE'})
        assert "/['rest3', 'a', 'b', 'c']" in r, r

    def test_get_delete_var(self):
        r = self.app.get('/rest3/a/get_delete/b/c')
        assert 'rest get delete' in r, r
        r = self.app.get('/rest3/a/b/c/delete')
        assert r.text == "Main default page called for url /['rest3', 'a', 'b', 'c', 'delete']"

    def test_get_method(self):
        r = self.app.get('/rest/other')
        assert 'rest other' in r, r

    @no_warn
    def test_get_sub_controller(self):
        r = self.app.get('/rest2/sub')
        assert 'rest sub index' in r, r

    @no_warn
    def test_put_sub_controller(self):
        r = self.app.put('/rest2/sub')
        assert 'rest sub index' in r, r

    def test_post_sub_controller(self):
        r = self.app.post('/rest2/sub')
        assert 'rest sub index' in r, r

    def test_member_post_is_not_allowed(self):
        self.app.post('/rest2/something', status=405)

    def test_get_empty(self):
        r = self.app.get('/empty/')
        assert "/['empty']" in r, r

    def test_post_empty(self):
        r = self.app.post('/empty/')
        assert "/['empty']" in r, r

    def test_put_empty(self):
        self.app.put('/empty/', status=405)

    @no_warn
    def test_delete_empty(self):
        self.app.delete('/empty/', status=405)

    def test_put_argument_mismatch(self):
        self.app.put('/rest/something', status=400)

    def test_delete_argument_mismatch_does_not_fall_back(self):
        self.app.delete('/rest/something', status=404)

    def test_get_miss(self):
        r = self.app.get('/rest2/something/else')
        assert "/['rest2', 'something', 'else']" in r, r

    def test_post_method(self):
        r = self.app.post('/rest/other')
        assert 'rest other' in r, r

    def test_new_method(self):
        r = self.app.post('/rest/new')
        assert 'rest new' in r, r

    def test_edit_method(self):
        r = self.app.get('/rest/1/edit')
        assert 'rest edit' in r, r

    def test_delete_custom_action(self):
        r = self.app.delete('/rest/other')
        assert 'rest other' in r, r

    def test_sub_with_rest_delete(self):
        self.app.delete('/sub/rest/', status=405)

    def test_put_method(self):
        r = self.app.put('/rest/other')
        assert 'rest other' in r, r

    def test_sub_get_all_method(self):
        r = self.app.get('/rest2/1/subrest')
        assert 'subrest get all' in r, r

    def test_var_sub_get_all_method(self):
        r = self.app.get('/rest3/1/3/3/subrest')
        assert 'subrest get all' in r, r
        r = self.app.get('/rest3/1/3/subrest')
        assert 'subrest get all' in r, r
        r = self.app.get('/rest3/subrest')
        assert 'subrest get all' in r, r

    def test_var_sub_get_one_method(self):
        r = self.app.get('/rest3/1/3/3/subrest/1')
        assert 'subrest get one' in r, r
        r = self.app.get('/rest3/1/3/subrest/1')
        assert 'subrest get one' in r, r
        r = self.app.get('/rest3/subrest/1')
        assert 'subrest get one' in r, r

    def test_var_sub_edit_method(self):
        r = self.app.get('/rest3/1/3/3/subrest/1/edit')
        assert 'subrest edit' in r, r
        r = self.app.get('/rest3/1/3/subrest/1/edit')
        assert 'subrest edit' in r, r
        r = self.app.get('/rest3/subrest/1/edit')
        assert 'subrest edit' in r, r

    def test_var_sub_edit_var_method(self):
        r = self.app.get('/rest3/1/3/3/vsubrest/1/edit')
        assert 'subrest edit' in r, r
        r = self.app.get('/rest3/1/3/vsubrest/1/edit/a')
        assert 'subrest edit' in r, r
        r = self.app.get('/rest3/vsubrest/edit')
        assert 'subrest edit' in r, r

    def test_var_sub_get_delete_method(self):
        r = self.app.get('/rest3/1/3/3/subrest/1/get_delete')
        assert 'subrest get delete 1' in r, r
        r = self.app.get('/rest3/1/3/subrest/1/get_delete')
        assert 'subrest get delete 1' in r, r
        r = self.app.get('/rest3/subrest/1/get_delete')
        assert 'subrest get delete 1' in r, r

    def test_var_sub_new_method(self):
        r = self.app.get('/rest3/1/3/3/subrest/new')
        assert 'subrest new' in r, r
        r = self.app.get('/rest3/1/3/subrest/new')
        assert 'subrest new' in r, r
        r = self.app.get('/rest3/subrest/new')
        assert 'subrest new' in r, r

    def test_var_sub_var_get_one_method(self):
        r = self.app.get('/rest3/1/3/3/vsubrest/1')
        assert 'subrest get one' in r, r
        r = self.app.get('/rest3/1/3/vsubrest/1/a')
        assert r.text == "Main default page called for url /['rest3', '1', '3', 'vsubrest', '1', 'a']"
        r = self.app.get('/rest3/vsubrest/')
        assert r.text == "Main default page called for url /['rest3', 'vsubrest']"

    def test_var_sub_var_put_method(self):
        r = self.app.put('/rest3/1/3/3/vsubrest/1')
        assert 'subrest put' in r, r
        r = self.app.put('/rest3/1/3/vsubrest/1/asdf')
        assert r.text == "Main default page called for url /['rest3', '1', '3', 'vsubrest', '1', 'asdf']"
        self.app.put('/rest3/vsubrest/', status=405)

    def test_var_sub_post_method(self):
        r = self.app.post('/rest3/1/3/3/subrest/')
        assert 'subrest post' in r, r
        r = self.app.post('/rest3/1/3/subrest/')
        assert 'subrest post' in r, r
        r = self.app.post('/rest3/subrest/')
        assert 'subrest post' in r, r

    def test_var_sub_delete_method(self):
        r = self.app.delete('/rest3/1/3/3/subrest/1')
        assert r.text == 'subrest delete 1'
        r = self.app.delete('/rest3/1/3/subrest/1')
        assert r.text == 'subrest delete 1'

    def test_var_sub_put_method(self):
        r = self.app.put('/rest3/1/3/3/subrest/1')
        assert 'subrest put' in r, r
        r = self.app.put('/rest3/1/3/subrest/1')
        assert 'subrest put' in r, r
        r = self.app.put('/rest3/subrest/1')
        assert 'subrest put' in r, r

    def test_var_sub_put_override_is_ignored(self):
        self.app.post('/rest3/1/3/3/subrest/1?_method=PUT', status=405)
        self.app.post('/rest3/1/3/subrest/1?_method=put', status=405)
        self.app.post('/rest3/subrest/1?_method=put', status=405)

    def test_var_sub_missing_delete_falls_back_to_default(self):
        r = self.app.delete('/rest3/1/3/3/vsubrest/1')
        assert r.text == "Main default page called for url /['rest3', '1', '3', '3', 'vsubrest', '1']"
        r = self.app.delete('/rest3/1/3/vsubrest/1')
        assert r.text == "Main default page called for url /['rest3', '1', '3', 'vsubrest', '1']"
        self.app.delete('/rest3/vsubrest/', status=405)

    def test_var_sub_delete_var_override_is_ignored(self):
        self.app.post('/rest3/1/3/3/vsubrest/1?_method=DELETE', status=405)
        self.app.post('/rest3/1/3/vsubrest/1?_method=delete', status=405)
        r = self.app.post('/rest3/vsubrest?_method=delete')
        assert "/['rest3', 'vsubrest']" in r, r

    def test_var_sub_var_put_override_is_ignored(self):
        self.app.post('/rest3/1/3/3/vsubrest/1?_method=PUT', status=405)
        r = self.app.post('/rest3/1/3/vsubrest/1/a?_method=put')
        assert "/['rest3', '1', '3', 'vsubrest', '1', 'a']" in r, r
        r = self.app.post('/rest3/vsubrest/?_method=put')
        assert "/['rest3', 'vsubrest']" in r, r

    def test_var_sub_delete_override_is_ignored(self):
        self.app.post('/rest3/1/3/3/subrest/1?_method=DELETE', status=405)
        self.app.post('/rest3/1/3/subrest/1?_method=delete', status=405)
        self.app.post('/rest3/subrest/1?_method=delete', status=405)

    def test_sub_new(self):
        r = self.app.get('/rest2/1/subrest/new')
        assert 'subrest new' in r, r

    def test_sub_edit(self):
        r = self.app.get('/rest2/1/subrest/1/edit')
        assert 'subrest edit' in r, r

    def test_sub_post(self):
        r = self.app.post('/rest2/1/subrest/')
        assert 'subrest post' in r, r

    def test_sub_put(self):
        r = self.app.put('/rest2/1/subrest/2')
        assert 'subrest put' in r, r

    def test_sub_post_opt(self):
        r = self.app.post('/rest2/1/optsubrest/')
        assert 'subrest post' in r, r
        self.app.post('/rest2/1/optsubrest/1', status=405)

    def test_sub_put_opt(self):
        r = self.app.put('/rest2/1/optsubrest/1')
        assert 'subrest put' in r, r

    def test_sub_put_opt_override_is_ignored(self):
        self.app.post('/rest2/1/optsubrest/1?_method=PUT', status=405)

    def test_sub_delete_opt_override_is_ignored(self):
        self.app.post('/rest2/1/optsubrest/1?_method=DELETE', status=405)

    def test_put_post_req(self):
        r = self.app.post('/rest2/reqsubrest', params={'something':'required'})
        assert 'subrest post' in r, r

    def test_sub_put_req_override_is_ignored(self):
        r = self.app.post('/rest2/reqsubrest', params={'_method':'PUT', 'something':'required'})
        assert 'subrest post' in r, r

    def test_sub_post_req_bad(self):
        self.app.post('/rest2/reqsubrest', status=400)

    def test_sub_delete_override_is_ignored(self):
        self.app.post('/rest2/1/subrest/2?_method=DELETE', status=405)

    def test_sub_get_delete(self):
        r = self.app.get('/rest2/1/subrest/2/get_delete')
        assert 'subrest get delete 2' in r, r

    def test_sub_delete(self):
        # The exposed post_delete action is not the member DELETE handler.
        r = self.app.delete('/rest2/1/subrest/2')
        assert r.text == 'subrest delete 2'

    def test_sub_get_fxn(self):
        r = self.app.get('/rest2/1/subrest/fxn')
        assert 'subrest fxn' in r, r

    def test_sub_post_fxn(self):
        r = self.app.post('/rest2/1/subrest/fxn')
        assert 'subrest fxn' in r, r
