import json
import random
import sqlite3
import string
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

NUMBER_POOL = list(range(1, 91))
DB_PATH = Path(__file__).parent / "data" / "tombola.db"

TicketGrid = List[List[Optional[int]]]


class MarkNotYetDrawnError(ValueError):
    """Player tried to toggle a ticket cell before that number has been drawn."""


def _conn() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH), timeout=30, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


def init_db() -> None:
    with _conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS games (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                game_code TEXT NOT NULL UNIQUE,
                status TEXT NOT NULL DEFAULT 'active',
                created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS players (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                game_id INTEGER NOT NULL,
                player_name TEXT NOT NULL,
                joined_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE (game_id, player_name),
                FOREIGN KEY (game_id) REFERENCES games(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS tickets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                game_id INTEGER NOT NULL,
                player_id INTEGER NOT NULL,
                ticket_index INTEGER NOT NULL,
                ticket_json TEXT NOT NULL,
                marks_json TEXT NOT NULL DEFAULT '[]',
                assigned_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (game_id) REFERENCES games(id) ON DELETE CASCADE,
                FOREIGN KEY (player_id) REFERENCES players(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS draws (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                game_id INTEGER NOT NULL,
                draw_order INTEGER NOT NULL,
                number INTEGER NOT NULL,
                drawn_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE (game_id, number),
                FOREIGN KEY (game_id) REFERENCES games(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS claims (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                game_id INTEGER NOT NULL,
                player_id INTEGER NOT NULL,
                ticket_index INTEGER NOT NULL,
                prize_level TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                claimed_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (game_id) REFERENCES games(id) ON DELETE CASCADE,
                FOREIGN KEY (player_id) REFERENCES players(id) ON DELETE CASCADE
            );
            """
        )
        claims_sql_row = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'claims'"
        ).fetchone()
        claims_sql = claims_sql_row["sql"] if claims_sql_row else ""
        needs_migration = "UNIQUE (game_id, prize_level)" in claims_sql or "UNIQUE(game_id, prize_level)" in claims_sql
        if needs_migration:
            conn.executescript(
                """
                ALTER TABLE claims RENAME TO claims_old;

                CREATE TABLE claims (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    game_id INTEGER NOT NULL,
                    player_id INTEGER NOT NULL,
                    ticket_index INTEGER NOT NULL,
                    prize_level TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    claimed_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (game_id) REFERENCES games(id) ON DELETE CASCADE,
                    FOREIGN KEY (player_id) REFERENCES players(id) ON DELETE CASCADE
                );

                INSERT INTO claims (id, game_id, player_id, ticket_index, prize_level, status, claimed_at)
                SELECT id, game_id, player_id, ticket_index, prize_level, status, claimed_at
                FROM claims_old;

                DROP TABLE claims_old;
                """
            )
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_claims_active_prize "
            "ON claims(game_id, prize_level) WHERE status IN ('pending', 'approved')"
        )


def _get_game_id(conn: sqlite3.Connection, game_code: str) -> Optional[int]:
    row = conn.execute("SELECT id FROM games WHERE game_code = ?", (game_code,)).fetchone()
    return int(row["id"]) if row else None


def create_game() -> str:
    init_db()
    alphabet = string.ascii_uppercase + string.digits
    with _conn() as conn:
        while True:
            code = "".join(random.choice(alphabet) for _ in range(6))
            try:
                conn.execute("INSERT INTO games(game_code, status) VALUES (?, 'active')", (code,))
                conn.commit()
                return code
            except sqlite3.IntegrityError:
                continue


def recent_games(limit: int = 10) -> List[Dict[str, str]]:
    init_db()
    with _conn() as conn:
        rows = conn.execute(
            "SELECT game_code, status, created_at FROM games ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]


def game_exists(game_code: str) -> bool:
    init_db()
    with _conn() as conn:
        return _get_game_id(conn, game_code.upper().strip()) is not None


def assign_tickets_for_player(game_code: str, player_name: str, count: int) -> None:
    init_db()
    game_code = game_code.upper().strip()
    player_name = player_name.strip()
    with _conn() as conn:
        game_id = _get_game_id(conn, game_code)
        if game_id is None:
            raise ValueError("Invalid game code.")
        conn.execute(
            "INSERT INTO players(game_id, player_name) VALUES (?, ?) "
            "ON CONFLICT(game_id, player_name) DO NOTHING",
            (game_id, player_name),
        )
        player_row = conn.execute(
            "SELECT id FROM players WHERE game_id = ? AND player_name = ?",
            (game_id, player_name),
        ).fetchone()
        player_id = int(player_row["id"])
        conn.execute("DELETE FROM tickets WHERE game_id = ? AND player_id = ?", (game_id, player_id))
        for idx in range(count):
            conn.execute(
                "INSERT INTO tickets(game_id, player_id, ticket_index, ticket_json, marks_json) "
                "VALUES (?, ?, ?, ?, ?)",
                (game_id, player_id, idx, json.dumps(generate_ticket()), "[]"),
            )
        conn.commit()


def get_player_tickets(game_code: str, player_name: str) -> List[Tuple[TicketGrid, List[int]]]:
    init_db()
    game_code = game_code.upper().strip()
    player_name = player_name.strip()
    with _conn() as conn:
        game_id = _get_game_id(conn, game_code)
        if game_id is None:
            return []
        player_row = conn.execute(
            "SELECT id FROM players WHERE game_id = ? AND player_name = ?",
            (game_id, player_name),
        ).fetchone()
        if not player_row:
            return []
        player_id = int(player_row["id"])
        rows = conn.execute(
            "SELECT ticket_json, marks_json FROM tickets "
            "WHERE game_id = ? AND player_id = ? ORDER BY ticket_index",
            (game_id, player_id),
        ).fetchall()
        return [(json.loads(r["ticket_json"]), json.loads(r["marks_json"])) for r in rows]


def get_draw_state(game_code: str) -> Tuple[List[int], Optional[int]]:
    init_db()
    game_code = game_code.upper().strip()
    with _conn() as conn:
        game_id = _get_game_id(conn, game_code)
        if game_id is None:
            return [], None
        rows = conn.execute(
            "SELECT number FROM draws WHERE game_id = ? ORDER BY draw_order",
            (game_id,),
        ).fetchall()
        drawn = [int(r["number"]) for r in rows]
        return drawn, (drawn[-1] if drawn else None)


def draw_number(game_code: str) -> Optional[int]:
    init_db()
    game_code = game_code.upper().strip()
    with _conn() as conn:
        game_id = _get_game_id(conn, game_code)
        if game_id is None:
            raise ValueError("Invalid game code.")
        rows = conn.execute("SELECT number FROM draws WHERE game_id = ?", (game_id,)).fetchall()
        drawn = {int(r["number"]) for r in rows}
        available = [n for n in NUMBER_POOL if n not in drawn]
        if not available:
            return None
        picked = random.choice(available)
        conn.execute(
            "INSERT INTO draws(game_id, draw_order, number) VALUES (?, ?, ?)",
            (game_id, len(drawn) + 1, picked),
        )
        conn.commit()
        return picked


def reset_draws(game_code: str) -> None:
    init_db()
    game_code = game_code.upper().strip()
    with _conn() as conn:
        game_id = _get_game_id(conn, game_code)
        if game_id is None:
            raise ValueError("Invalid game code.")
        conn.execute("DELETE FROM draws WHERE game_id = ?", (game_id,))
        conn.execute("UPDATE tickets SET marks_json = '[]' WHERE game_id = ?", (game_id,))
        conn.commit()


def clear_all_tickets(game_code: str) -> None:
    init_db()
    game_code = game_code.upper().strip()
    with _conn() as conn:
        game_id = _get_game_id(conn, game_code)
        if game_id is None:
            raise ValueError("Invalid game code.")
        conn.execute("DELETE FROM tickets WHERE game_id = ?", (game_id,))
        conn.execute("DELETE FROM players WHERE game_id = ?", (game_id,))
        conn.commit()


def toggle_mark_on_ticket(game_code: str, player_name: str, ticket_idx: int, value: int) -> None:
    init_db()
    game_code = game_code.upper().strip()
    player_name = player_name.strip()
    with _conn() as conn:
        game_id = _get_game_id(conn, game_code)
        if game_id is None:
            raise ValueError("Invalid game code.")
        player_row = conn.execute(
            "SELECT id FROM players WHERE game_id = ? AND player_name = ?",
            (game_id, player_name),
        ).fetchone()
        if not player_row:
            raise ValueError("Player not found.")
        player_id = int(player_row["id"])
        has_drawn = conn.execute(
            "SELECT 1 FROM draws WHERE game_id = ? AND number = ?",
            (game_id, value),
        ).fetchone()
        if not has_drawn:
            raise MarkNotYetDrawnError(value)
        row = conn.execute(
            "SELECT id, marks_json FROM tickets WHERE game_id = ? AND player_id = ? AND ticket_index = ?",
            (game_id, player_id, ticket_idx),
        ).fetchone()
        if not row:
            return
        marks = set(json.loads(row["marks_json"]))
        if value in marks:
            marks.remove(value)
        else:
            marks.add(value)
        conn.execute(
            "UPDATE tickets SET marks_json = ? WHERE id = ?",
            (json.dumps(sorted(marks)), int(row["id"])),
        )
        conn.commit()


def mark_drawn_for_ticket(game_code: str, player_name: str, ticket_idx: int) -> None:
    init_db()
    game_code = game_code.upper().strip()
    player_name = player_name.strip()
    with _conn() as conn:
        game_id = _get_game_id(conn, game_code)
        if game_id is None:
            raise ValueError("Invalid game code.")
        player_row = conn.execute(
            "SELECT id FROM players WHERE game_id = ? AND player_name = ?",
            (game_id, player_name),
        ).fetchone()
        if not player_row:
            raise ValueError("Player not found.")
        player_id = int(player_row["id"])
        ticket_row = conn.execute(
            "SELECT id, ticket_json FROM tickets WHERE game_id = ? AND player_id = ? AND ticket_index = ?",
            (game_id, player_id, ticket_idx),
        ).fetchone()
        if not ticket_row:
            return
        ticket = json.loads(ticket_row["ticket_json"])
        drawn_rows = conn.execute("SELECT number FROM draws WHERE game_id = ?", (game_id,)).fetchall()
        drawn = {int(r["number"]) for r in drawn_rows}
        valid = sorted([n for n in ticket_numbers(ticket) if n in drawn])
        conn.execute(
            "UPDATE tickets SET marks_json = ? WHERE id = ?",
            (json.dumps(valid), int(ticket_row["id"])),
        )
        conn.commit()


def number_range_for_col(col_idx: int) -> List[int]:
    if col_idx == 0:
        return list(range(1, 10))
    if col_idx == 8:
        return list(range(80, 91))
    start = col_idx * 10
    return list(range(start, start + 10))


def choose_column_counts() -> List[int]:
    counts = [1] * 9
    while sum(counts) < 15:
        idx = random.randrange(9)
        if counts[idx] < 3:
            counts[idx] += 1
    return counts


def assign_rows_backtracking(col_counts: List[int]) -> List[List[int]]:
    row_counts = [0, 0, 0]
    placements: List[List[int]] = [[] for _ in range(9)]

    def can_finish(cols_left: int) -> bool:
        needed = [5 - rc for rc in row_counts]
        if any(n < 0 for n in needed):
            return False
        return sum(needed) <= cols_left * 3

    def backtrack(col_idx: int) -> bool:
        if col_idx == 9:
            return row_counts == [5, 5, 5]

        count = col_counts[col_idx]
        candidate_rows = [r for r in range(3) if row_counts[r] < 5]
        choices: List[List[int]] = []
        if count == 1:
            choices = [[r] for r in candidate_rows]
        elif count == 2:
            for i in range(len(candidate_rows)):
                for j in range(i + 1, len(candidate_rows)):
                    choices.append([candidate_rows[i], candidate_rows[j]])
        elif len(candidate_rows) == 3:
            choices = [[0, 1, 2]]

        random.shuffle(choices)
        for rows in choices:
            for r in rows:
                row_counts[r] += 1
            placements[col_idx] = rows
            if can_finish(9 - (col_idx + 1)) and backtrack(col_idx + 1):
                return True
            for r in rows:
                row_counts[r] -= 1
        return False

    if not backtrack(0):
        raise RuntimeError("Unable to generate a valid ticket.")
    return placements


def generate_ticket() -> TicketGrid:
    col_counts = choose_column_counts()
    row_positions_by_col = assign_rows_backtracking(col_counts)
    grid: TicketGrid = [[None for _ in range(9)] for _ in range(3)]

    for col_idx, count in enumerate(col_counts):
        picked = sorted(random.sample(number_range_for_col(col_idx), count))
        rows = sorted(row_positions_by_col[col_idx])
        for row_idx, value in zip(rows, picked):
            grid[row_idx][col_idx] = value
    return grid


def ticket_numbers(ticket: TicketGrid) -> List[int]:
    values: List[int] = []
    for row in ticket:
        for value in row:
            if value is not None:
                values.append(value)
    return values


def render_ticket_html(ticket: TicketGrid, marked_numbers: Set[int], drawn_numbers: Set[int]) -> str:
    rows_html = []
    for row in ticket:
        cells = []
        for value in row:
            style = "border:1px solid #8b8b8b; padding:8px; text-align:center; width:42px; height:30px;"
            text = ""
            if value is not None:
                text = str(value)
                if value in marked_numbers:
                    style += " background-color:#4caf50; color:#fff; font-weight:700;"
                elif value in drawn_numbers:
                    style += " background-color:#ffd54f; font-weight:700;"
                else:
                    style += " background-color:#f7f7f7;"
            else:
                style += " background-color:#ffffff;"
            cells.append(f"<td style='{style}'>{text}</td>")
        rows_html.append("<tr>" + "".join(cells) + "</tr>")
    return "<table style='border-collapse:collapse; margin-bottom:12px;'>" + "".join(rows_html) + "</table>"


def check_ticket_prizes(ticket: TicketGrid, marks_set: Set[int]) -> Dict[str, bool]:
    prizes: Dict[str, bool] = {}
    prizes["early_five"] = len(marks_set) >= 5
    row0 = [v for v in ticket[0] if v is not None]
    row2 = [v for v in ticket[2] if v is not None]
    corners = ([row0[0], row0[-1]] if row0 else []) + ([row2[0], row2[-1]] if row2 else [])
    prizes["four_corners"] = len(corners) == 4 and all(n in marks_set for n in corners)
    for i, label in enumerate(["first_line", "second_line", "third_line"]):
        row_nums = [v for v in ticket[i] if v is not None]
        prizes[label] = len(row_nums) > 0 and all(n in marks_set for n in row_nums)
    all_nums = ticket_numbers(ticket)
    prizes["full_house"] = len(all_nums) > 0 and all(n in marks_set for n in all_nums)
    return prizes


def submit_claim(game_code: str, player_name: str, ticket_idx: int, prize_level: str) -> bool:
    init_db()
    game_code = game_code.upper().strip()
    player_name = player_name.strip()
    with _conn() as conn:
        game_id = _get_game_id(conn, game_code)
        if game_id is None:
            raise ValueError("Invalid game code.")
        player_row = conn.execute(
            "SELECT id FROM players WHERE game_id = ? AND player_name = ?",
            (game_id, player_name),
        ).fetchone()
        if not player_row:
            raise ValueError("Player not found.")
        player_id = int(player_row["id"])
        existing_claim = conn.execute(
            "SELECT id, status FROM claims WHERE game_id = ? AND prize_level = ? AND status IN ('pending', 'approved')",
            (game_id, prize_level),
        ).fetchone()
        if existing_claim:
            return False
        try:
            conn.execute(
                "INSERT INTO claims(game_id, player_id, ticket_index, prize_level) VALUES (?, ?, ?, ?)",
                (game_id, player_id, ticket_idx, prize_level),
            )
            conn.commit()
            return True
        except sqlite3.IntegrityError:
            return False


def get_ticket_claims(game_code: str, player_name: str, ticket_idx: int) -> Dict[str, str]:
    init_db()
    game_code = game_code.upper().strip()
    player_name = player_name.strip()
    with _conn() as conn:
        game_id = _get_game_id(conn, game_code)
        if game_id is None:
            return {}
        player_row = conn.execute(
            "SELECT id FROM players WHERE game_id = ? AND player_name = ?",
            (game_id, player_name),
        ).fetchone()
        if not player_row:
            return {}
        player_id = int(player_row["id"])
        rows = conn.execute(
            "SELECT prize_level, status FROM claims WHERE game_id = ? AND player_id = ? AND ticket_index = ?",
            (game_id, player_id, ticket_idx),
        ).fetchall()
        return {r["prize_level"]: r["status"] for r in rows}


def get_claim_for_prize(game_code: str, prize_level: str) -> Optional[Dict]:
    init_db()
    game_code = game_code.upper().strip()
    with _conn() as conn:
        game_id = _get_game_id(conn, game_code)
        if game_id is None:
            return None
        row = conn.execute(
            "SELECT c.id, p.player_name, c.ticket_index, c.prize_level, c.status, c.claimed_at "
            "FROM claims c JOIN players p ON c.player_id = p.id "
            "WHERE c.game_id = ? AND c.prize_level = ? AND c.status IN ('pending', 'approved')",
            (game_id, prize_level),
        ).fetchone()
        return dict(row) if row else None


def get_latest_claim_for_player_prize(game_code: str, player_name: str, prize_level: str) -> Optional[Dict]:
    init_db()
    game_code = game_code.upper().strip()
    player_name = player_name.strip()
    with _conn() as conn:
        game_id = _get_game_id(conn, game_code)
        if game_id is None:
            return None
        player_row = conn.execute(
            "SELECT id FROM players WHERE game_id = ? AND player_name = ?",
            (game_id, player_name),
        ).fetchone()
        if not player_row:
            return None
        player_id = int(player_row["id"])
        row = conn.execute(
            "SELECT id, status, claimed_at FROM claims WHERE game_id = ? AND player_id = ? AND prize_level = ? ORDER BY id DESC LIMIT 1",
            (game_id, player_id, prize_level),
        ).fetchone()
        return dict(row) if row else None


def get_all_claims(game_code: str, status: Optional[str] = None) -> List[Dict]:
    init_db()
    game_code = game_code.upper().strip()
    with _conn() as conn:
        game_id = _get_game_id(conn, game_code)
        if game_id is None:
            return []
        if status:
            rows = conn.execute(
                "SELECT c.id, p.player_name, c.ticket_index, c.prize_level, c.status, c.claimed_at "
                "FROM claims c JOIN players p ON c.player_id = p.id "
                "WHERE c.game_id = ? AND c.status = ? ORDER BY c.claimed_at",
                (game_id, status),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT c.id, p.player_name, c.ticket_index, c.prize_level, c.status, c.claimed_at "
                "FROM claims c JOIN players p ON c.player_id = p.id "
                "WHERE c.game_id = ? ORDER BY c.claimed_at",
                (game_id,),
            ).fetchall()
        return [dict(r) for r in rows]


def resolve_claim(claim_id: int, approved: bool) -> None:
    init_db()
    new_status = "approved" if approved else "rejected"
    with _conn() as conn:
        conn.execute("UPDATE claims SET status = ? WHERE id = ?", (new_status, claim_id))
        conn.commit()


def render_draw_board_html(drawn_numbers: Set[int], last_drawn: Optional[int]) -> str:
    rows_html = []
    for row_start in range(1, 91, 10):
        cells = []
        for number in range(row_start, row_start + 10):
            style = (
                "border:1px solid #8b8b8b; padding:8px; text-align:center; width:44px; height:36px; "
                "font-weight:700; border-radius:6px;"
            )
            if number == last_drawn:
                style += " background-color:#ef5350; color:#fff;"
            elif number in drawn_numbers:
                style += " background-color:#66bb6a; color:#fff;"
            else:
                style += " background-color:#f4f4f4; color:#333;"
            cells.append(f"<td style='{style}'>{number}</td>")
        rows_html.append("<tr>" + "".join(cells) + "</tr>")
    return "<table style='border-collapse:separate; border-spacing:4px; margin-bottom:12px;'>" + "".join(rows_html) + "</table>"
