from rest_framework.pagination import CursorPagination


class EventCursorPagination(CursorPagination):
    """Cursor pagination suits a log table that grows all the time.

    Page-number pagination runs COUNT(*) and slow OFFSETs on millions of rows, and
    pages shift while new events arrive. A cursor stays stable and cheap.
    The second sort key (id) makes the order total when timestamps tie.
    """

    page_size = 50
    page_size_query_param = "page_size"
    max_page_size = 500
    ordering = ("-time", "-id")
