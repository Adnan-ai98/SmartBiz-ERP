from rest_framework.pagination import CursorPagination, PageNumberPagination


class StandardPagination(PageNumberPagination):
    """Default for ERP tables: users jump to a page and see the total count."""

    page_size = 25
    page_size_query_param = "page_size"
    max_page_size = 100


class LedgerCursorPagination(CursorPagination):
    """For append-only, very large tables (audit log, stock movements, journal lines)."""

    page_size = 50
    ordering = "-created_at"
