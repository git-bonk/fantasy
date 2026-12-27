from fantasynfl.espn import ESPNClient


class _TeamRef:
    """The minimal team reference ``fetch_transactions`` needs (name + espn id)."""

    def __init__(self, espn_team_id: int, name: str) -> None:
        self.espn_team_id = espn_team_id
        self.name = name


class _Team:
    """A Team object as espn_api's activity feed returns it."""

    def __init__(self, team_id: int, name: str) -> None:
        self.team_id = team_id
        self.name = name


class _Player:
    def __init__(self, player_id: int, name: str) -> None:
        self.playerId = player_id
        self.name = name


class _Activity:
    def __init__(self, date: int, actions: list) -> None:
        self.date = date
        self.actions = actions


class _League:
    def __init__(self, activities: list) -> None:
        self._activities = activities

    def recent_activity(self) -> list:
        return self._activities


TEAMS = [_TeamRef(1, "Alpha"), _TeamRef(2, "Bravo")]
_DATE = 1700000000000


def _client(activities: list) -> ESPNClient:
    client = ESPNClient("123", 2025, "s2", "swid")
    client._league = _League(activities)
    return client


def test_modern_four_tuple_with_team_objects():
    acts = [
        _Activity(
            _DATE,
            [
                (_Team(1, "Alpha"), "WAIVER ADDED", _Player(101, "P One"), 15),
                (_Team(2, "Bravo"), "DROPPED", _Player(102, "P Two"), 0),
                (_Team(1, "Alpha"), "TRADE_SENT", _Player(103, "P Three"), 0),
                (_Team(2, "Bravo"), "TRADE_RECEIVED", _Player(103, "P Three"), 0),
            ],
        )
    ]
    txs = _client(acts).fetch_transactions(TEAMS)
    assert [(t.team_id, t.type, t.espn_player_id, t.player_name) for t in txs] == [
        (1, "ADD", 101, "P One"),
        (2, "DROP", 102, "P Two"),
        (1, "TRADE_OUT", 103, "P Three"),
        (2, "TRADE_IN", 103, "P Three"),
    ]
    assert all(t.occurred_at for t in txs)


def test_legacy_three_tuple_with_team_name_strings():
    acts = [_Activity(_DATE, [("Alpha", "ADDED", _Player(201, "P X"))])]
    txs = _client(acts).fetch_transactions(TEAMS)
    assert [(t.team_id, t.type, t.espn_player_id) for t in txs] == [(1, "ADD", 201)]


def test_raw_player_id_and_unknown_action_ignored():
    acts = [
        _Activity(
            _DATE,
            [
                (_Team(2, "Bravo"), "DROPPED", 999, 0),
                (_Team(1, "Alpha"), "NOT_A_REAL_ACTION", _Player(1, "X"), 0),
            ],
        )
    ]
    txs = _client(acts).fetch_transactions(TEAMS)
    assert [(t.team_id, t.espn_player_id, t.player_name) for t in txs] == [(2, 999, None)]


def test_malformed_entries_never_raise():
    acts = [_Activity(_DATE, [None, (), ("Alpha",), ("Alpha", "ADDED")])]
    assert _client(acts).fetch_transactions(TEAMS) == []


def test_empty_activity_returns_empty():
    assert _client([]).fetch_transactions(TEAMS) == []
