# Tombola Streamlit App

Two separate Streamlit apps with separate URLs:
- `player_app.py` for players only
- `admin_app.py` for admin only

## What this now includes

- Separate player/admin access:
  - players do not see admin controls when using the player URL
  - admin runs on a separate URL and is password protected
- SQLite backend:
  - concurrency-safe storage using `data/tombola.db` (WAL mode)
  - stores games, players, tickets, marks, and draws
  - keeps history by game round (`game_code`)
- Admin draw board:
  - visual 1 to 90 table
  - latest number highlighted in red
  - previously drawn numbers highlighted in green
- Player gameplay:
  - join with `game code + player name`
  - assign or reassign 1 to 3 tickets per player
  - valid 3x9 Tambola ticket layout
  - manually mark numbers on each ticket
  - one-click auto-mark of drawn numbers per ticket
  - visual ticket highlighting:
    - green = marked by player
    - yellow = drawn but not yet marked
- Persistence:
  - state is saved to SQLite and retained across app restarts

## Admin password

The admin password is read from `ADMIN_PASSWORD`.

- default if not set: `admin123`

```bash
export ADMIN_PASSWORD="my-secure-password"
```

## Run locally

1. Install dependencies:

```bash
pip install -r requirements.txt
```

2. Start player app:

```bash
python3 -m streamlit run player_app.py --server.port 8501
```

3. Start admin app (separate terminal):

```bash
python3 -m streamlit run admin_app.py --server.port 8502
```

## How to play

1. Admin opens `8502`, logs in, and clicks **Launch New Game**.
2. Admin shares the generated game code with players.
3. Players open `8501`, enter game code + their name, then assign tickets.
4. Admin draws numbers; players mark cells when numbers are called.
