class FakeResponse:
    def __init__(self, data):
        self.data = data


class FakeTable:
    def __init__(self, name, calls, rows=None):
        self.name = name
        self.calls = calls
        self.rows = rows if rows is not None else []
        self._payload = None
        self._verb = None
        self._filters = []
        self._select_cols = None
        self._gte = None
        self._order = None
        self._limit = None

    def select(self, columns="*"):
        self._verb = "select"
        self._select_cols = columns
        return self

    def insert(self, payload):
        self._verb = "insert"
        self._payload = payload
        return self

    def update(self, payload):
        self._verb = "update"
        self._payload = payload
        return self

    def upsert(self, payload, on_conflict=None, ignore_duplicates=False):
        self._verb = "upsert"
        self._payload = payload
        self._on_conflict = on_conflict
        return self

    def eq(self, column, value):
        self._filters.append((column, value))
        return self

    def is_(self, column, value):
        # PostgREST's `is.null` filter, the one the single-use token updates rely on.
        self._filters.append((column, None if value == "null" else value))
        return self

    def in_(self, column, values):
        self._filters.append((column, "in", list(values)))
        return self

    def gte(self, column, value):
        self._gte = (column, value)
        return self

    def order(self, column, desc=False):
        self._order = (column, desc)
        return self

    def limit(self, count):
        self._limit = count
        return self

    def _matching_rows(self):
        def row_matches(row):
            for filt in self._filters:
                if len(filt) == 3:
                    col, _op, values = filt
                    if row.get(col) not in values:
                        return False
                else:
                    col, val = filt
                    if row.get(col) != val:
                        return False
            return True

        matches = [row for row in self.rows if row_matches(row)]
        if self._gte is not None:
            column, value = self._gte
            matches = [row for row in matches if row.get(column) >= value]
        if self._order is not None:
            column, desc = self._order
            matches = sorted(matches, key=lambda row: row.get(column), reverse=desc)
        if self._limit is not None:
            matches = matches[: self._limit]
        return matches

    def execute(self):
        if self._verb == "select":
            self.calls.append((self.name, "select", self._select_cols, list(self._filters)))
            return FakeResponse(self._matching_rows())
        if self._verb == "update":
            self.calls.append((self.name, "update", self._payload, list(self._filters)))
            # Real PostgREST returns the affected row(s) here (representation mode) —
            # an update matching zero rows comes back with an empty data array, which is
            # exactly the "silently did nothing" case the four registry mutations must
            # detect and raise on rather than reporting a false success.
            return FakeResponse(self._matching_rows())
        self.calls.append((self.name, self._payload))
        return FakeResponse([])


class FakeSupabaseClient:
    def __init__(self, rows=None):
        self.calls = []
        self.rows = rows or {}

    def table(self, name):
        return FakeTable(name, self.calls, rows=self.rows.get(name, []))
