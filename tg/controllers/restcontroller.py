"""This module contains the RestController implementation.

Rest controller provides a RESTful dispatch mechanism, and
combines controller decoration for TG-Controller behavior.
"""

from crank.restdispatcher import RestDispatcher

from ..decorators import expose
from .decoratedcontroller import DecoratedController
from .dispatcher import CoreDispatcher


class RestController(DecoratedController, CoreDispatcher, RestDispatcher):
    """A Decorated Controller that dispatches in a RESTful Manner.

    This controller was designed to follow Representational State Transfer protocol, also known as REST.
    The goal of this controller method is to provide the developer a way to map
    RESTful URLS to controller methods directly, while still allowing Normal Object Dispatch to occur.

    Here is a brief rundown of the methods which are called on dispatch along with an example URL.

    +---------+--------------------------------------------------------------+-----------------------------+
    | Method  | Description                                                  | Example Method(s) / URL(s)  |
    +=========+==============================================================+=============================+
    | get_all | Display all records in a resource.                           | GET /movies/                |
    +---------+--------------------------------------------------------------+-----------------------------+
    | get_one | Display one record.                                          | GET /movies/1               |
    +---------+--------------------------------------------------------------+-----------------------------+
    | get     | A combo of get_one and get_all.                              | GET /movies/, GET /movies/1 |
    +---------+--------------------------------------------------------------+-----------------------------+
    | new     | Display a page to prompt the User for resource creation.     | GET /movies/new             |
    +---------+--------------------------------------------------------------+-----------------------------+
    | edit    | Display a page to prompt the User for resource modification. | GET /movies/1/edit          |
    +---------+--------------------------------------------------------------+-----------------------------+
    | post    | Create a new record.                                         | POST /movies/               |
    +---------+--------------------------------------------------------------+-----------------------------+
    | put     | Update an existing record.                                   | PUT /movies/1               |
    +---------+--------------------------------------------------------------+-----------------------------+
    | patch   | Update an existing record.                                   | PATCH /movies/1             |
    +---------+--------------------------------------------------------------+-----------------------------+
    | delete  | Delete an existing record.                                   | DELETE /movies/1            |
    +---------+--------------------------------------------------------------+-----------------------------+
    | options | Answer CORS preflight requests, 204 No Content by default.   | OPTIONS /movies/1           |
    +---------+--------------------------------------------------------------+-----------------------------+
    | head    | Answer HEAD requests, falling back to get_all or get_one.    | HEAD /movies/               |
    +---------+--------------------------------------------------------------+-----------------------------+

    PUT and DELETE requests are sent directly with their real HTTP verb: modern browsers support them
    natively and no ?_method override is honoured.  Collection URLs (no id segment) allow GET, POST,
    HEAD and OPTIONS only: PUT, PATCH and DELETE return 405, as does POST on a member URL, and
    collection GET falls back from get_all to get to index.  The verb names get, head, options, post,
    put, patch and delete are reserved and never reachable by URL path name (405), except that an
    OPTIONS request reaches an exposed options() handler first so CORS preflights succeed.  Any other
    exposed method is a custom action reachable by path name on any verb, with the id as first
    argument on member-shaped URLs.  Unmatched paths fall back to _lookup and _default handlers when
    defined, else 404; argument mismatches return 400 on POST, PUT and PATCH, 404 on other verbs.

    :References:

      `Controller <../main/Controllers.html>`_  A basic overview on how to write controller methods.

      `CrudRestController <../main/Extensions/Crud/index.html>`_  A way to integrate ToscaWdiget Functionality with RESTful Dispatch.

    """

    @expose()
    def options(self, *args, **kw):
        """The OPTIONS http verb is automatically sent by the browser when doing cross origin requests.

        This default method was added to prevent receiving 404 HTTP Not found error.
        It returns None which translates to 204 No Content for HTTP.
        You can use the _before hook to set up your CORS headers.

        """
        return None


__all__ = ["RestController"]
