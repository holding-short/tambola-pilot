import hashlib
import os

import streamlit as st

from tombola_core import (
    MarkNotYetDrawnError,
    NUMBER_POOL,
    assign_tickets_for_player,
    check_ticket_prizes,
    clear_all_tickets,
    create_game,
    draw_number,
    game_exists,
    get_claim_for_prize,
    get_all_claims,
    get_draw_state,
    get_player_tickets,
    get_latest_claim_for_player_prize,
    get_ticket_claims,
    init_db,
    mark_drawn_for_ticket,
    recent_games,
    render_draw_board_html,
    render_ticket_html,
    reset_draws,
    resolve_claim,
    submit_claim,
    ticket_numbers,
    toggle_mark_on_ticket,
)

DEFAULT_ADMIN_PASSWORD = "admin123"

PRIZE_LABELS = {
    "early_five": "Early Five",
    "four_corners": "Four Corners",
    "first_line": "First Line",
    "second_line": "Second Line",
    "third_line": "Third Line",
    "full_house": "Full House",
}


def _ticket_button_key_fragment(player_key: str) -> str:
    digest = hashlib.sha256(player_key.encode("utf-8")).hexdigest()[:12]
    return f"p{digest}"


def player_view() -> None:
    st.title("🎟️ Tombola Player")
    st.caption("Join with game code and your name. Tap cells to mark numbers once drawn.")

    c1, c2 = st.columns([1, 1])
    with c1:
        game_code = st.text_input("Game code", placeholder="e.g. AB12CD").upper().strip()
    with c2:
        player_name = st.text_input("Your player name", placeholder="e.g. Alex")

    if game_code and player_name.strip():
        if not game_exists(game_code):
            st.error("Invalid game code. Ask admin for the active game code.")
            return
        with st.form("assign_form"):
            ticket_count = 1
            assign_clicked = st.form_submit_button("Assign My Ticket")
        if assign_clicked:
            assign_tickets_for_player(game_code, player_name.strip(), ticket_count)
            st.success("Tickets assigned.")
            st.rerun()

    if not game_code or not player_name.strip():
        st.info("Enter game code and player name to view or assign tickets.")
        return
    if not game_exists(game_code):
        st.error("Invalid game code. Ask admin for the active game code.")
        return

    player_key = player_name.strip()
    pk = _ticket_button_key_fragment(player_key)

    ticket_rows = get_player_tickets(game_code, player_key)
    tickets = [t for t, _ in ticket_rows]

    if not tickets:
        st.info("No tickets found for this name yet. Assign tickets above.")
        return

    # Silently sync marks with all drawn numbers on every render.
    for idx in range(len(tickets)):
        mark_drawn_for_ticket(game_code, player_key, idx)
    ticket_rows = get_player_tickets(game_code, player_key)

    st.markdown("### My Tickets")
    st.markdown(
        """
        <style>
        div.stButton > button {
            min-height: 46px;
            border-radius: 4px;
            border: 1px solid #9ca3af;
            font-weight: 600;
        }
        div.stButton > button:disabled {
            background: #eef2f7;
            border: 1px dashed #c2cad6;
            color: transparent;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )
    st.markdown(
        "Each row matches your ticket grid. Drawn numbers are marked automatically. "
        "**Tap a number** to unmark or re-mark it manually."
    )

    for idx, ticket in enumerate(tickets):
        drawn_round, _ = get_draw_state(game_code)
        drawn_round = set(drawn_round)
        existing_list = ticket_rows[idx][1] if idx < len(ticket_rows) else []
        marks_set = set(existing_list)

        st.markdown(f"**Ticket {idx + 1}**")
        with st.container(border=True):
            for r in range(3):
                cols = st.columns(9)
                for c in range(9):
                    val = ticket[r][c]
                    with cols[c]:
                        if val is None:
                            st.button(
                                " ",
                                key=f"empty_{pk}_{idx}_{r}_{c}",
                                use_container_width=True,
                                disabled=True,
                            )
                            continue

                        marked = val in marks_set
                        btn_type = "primary" if marked else "secondary"

                        bid = f"cell_{pk}_{idx}_{r}_{c}_{val}"
                        clicked = st.button(
                            str(val),
                            key=bid,
                            type=btn_type,
                            use_container_width=True,
                        )

                        if clicked:
                            try:
                                toggle_mark_on_ticket(game_code, player_key, idx, val)
                                st.rerun()
                            except MarkNotYetDrawnError as exc:
                                n = exc.args[0]
                                st.warning(
                                    f"{n} hasn't been drawn yet. Wait until this number is called."
                                )
                                st.rerun()

        matched_draws = [n for n in ticket_numbers(ticket) if n in drawn_round]
        caption_marks = len(existing_list)
        st.caption(
            f"{caption_marks}/15 marked on ticket | "
            f"{len(matched_draws)} drawn numbers on this ticket"
        )

        prizes = check_ticket_prizes(ticket, marks_set)
        ticket_claims = get_ticket_claims(game_code, player_key, idx)
        st.markdown("**Prize Claims:**")
        for prize, label in PRIZE_LABELS.items():
            claim_status = ticket_claims.get(prize)
            global_claim = get_claim_for_prize(game_code, prize)
            personal_claim = get_latest_claim_for_player_prize(game_code, player_key, prize)
            is_achieved = prizes.get(prize, False)
            col_label, col_btn = st.columns([4, 1])
            with col_label:
                if global_claim and global_claim["player_name"] != player_key:
                    st.warning(
                        f"{label} already claimed by {global_claim['player_name']} ({global_claim['status']})."
                    )
                elif claim_status == "approved":
                    st.success(f"\u2705 {label} \u2014 approved!")
                elif claim_status == "pending":
                    st.info(f"\u23f3 {label} \u2014 pending admin verification")
                elif claim_status == "rejected":
                    st.error(f"\u274c {label} \u2014 rejected")
                elif is_achieved:
                    st.markdown(f"\U0001f3c6 **{label}** \u2014 ready to claim!")
                else:
                    st.markdown(f"\u25fb\ufe0f {label}")
            with col_btn:
                if global_claim is None and is_achieved and personal_claim is None:
                    if st.button("Claim", key=f"claim_{pk}_{idx}_{prize}"):
                        submit_claim(game_code, player_key, idx, prize)
                        st.rerun()


def admin_view() -> None:
    st.title("🔒 Tombola Admin")
    st.caption("Admin-only view: launch game rounds, draw numbers, and manage state.")

    if "admin_authenticated" not in st.session_state:
        st.session_state.admin_authenticated = False
    if "clear_tickets_armed" not in st.session_state:
        st.session_state.clear_tickets_armed = False
    if "reset_draws_armed" not in st.session_state:
        st.session_state.reset_draws_armed = False

    if not st.session_state.admin_authenticated:
        st.info("Admin access requires a password.")
        with st.form("admin_login_form"):
            password = st.text_input("Admin password", type="password")
            submitted = st.form_submit_button("Login")
        if submitted:
            configured_password = os.getenv("ADMIN_PASSWORD", DEFAULT_ADMIN_PASSWORD)
            if password == configured_password:
                st.session_state.admin_authenticated = True
                st.success("Admin authenticated.")
                st.rerun()
            else:
                st.error("Invalid password.")
        return

    if "selected_game_code" not in st.session_state:
        st.session_state.selected_game_code = ""

    top1, top2 = st.columns([1, 2])
    with top1:
        if st.button("Launch New Game", type="primary"):
            new_code = create_game()
            st.session_state.selected_game_code = new_code
            st.success(f"Created new game: {new_code}")
            st.rerun()
    with top2:
        st.session_state.selected_game_code = st.text_input(
            "Manage game code",
            value=st.session_state.selected_game_code,
            placeholder="e.g. AB12CD",
        ).upper().strip()

    game_code = st.session_state.selected_game_code
    if not game_code:
        st.info("Launch a game or enter an existing game code to manage it.")
        return
    if not game_exists(game_code):
        st.error("Game code not found. Launch a new game or enter a valid code.")
        return

    st.markdown(f"### Managing Game `{game_code}`")

    c1, c2, c3, c4 = st.columns([1, 1, 1, 1])
    with c1:
        if st.button("Draw Number", type="primary"):
            picked = draw_number(game_code)
            if picked is None:
                st.info("All numbers are already drawn.")
            else:
                st.success(f"Number drawn: {picked}")
            st.rerun()
    with c2:
        if st.button("Reset Draws"):
            st.session_state.reset_draws_armed = True
    with c3:
        if st.button("Logout Admin"):
            st.session_state.admin_authenticated = False
            st.info("Admin logged out.")
            st.rerun()
    with c4:
        if st.button("Clear All Tickets"):
            st.session_state.clear_tickets_armed = True

    if st.session_state.clear_tickets_armed:
        st.error("Danger zone: this will remove all assigned player tickets.")
        confirm_text = st.text_input(
            "Type CLEAR to confirm",
            key="clear_tickets_confirm_input",
            placeholder="CLEAR",
        )
        d1, d2 = st.columns([1, 1])
        with d1:
            if st.button("Confirm Clear", type="primary"):
                if confirm_text.strip().upper() == "CLEAR":
                    clear_all_tickets(game_code)
                    st.session_state.clear_tickets_armed = False
                    st.warning("All assigned player tickets have been cleared.")
                    st.rerun()
                else:
                    st.error("Confirmation text did not match CLEAR.")
        with d2:
            if st.button("Cancel Clear"):
                st.session_state.clear_tickets_armed = False
                st.info("Ticket clear cancelled.")
                st.rerun()

    if st.session_state.reset_draws_armed:
        st.error("Danger zone: this will clear all drawn numbers and unmark all tickets.")
        reset_text = st.text_input(
            "Type RESET DRAWS to confirm",
            key="reset_draws_confirm_input",
            placeholder="RESET DRAWS",
        )
        r1, r2 = st.columns([1, 1])
        with r1:
            if st.button("Confirm Reset Draws", type="primary"):
                if reset_text.strip().upper() == "RESET DRAWS":
                    reset_draws(game_code)
                    st.session_state.reset_draws_armed = False
                    st.warning("Draws have been reset for this game.")
                    st.rerun()
                else:
                    st.error("Confirmation text did not match RESET DRAWS.")
        with r2:
            if st.button("Cancel Reset Draws"):
                st.session_state.reset_draws_armed = False
                st.info("Reset draws cancelled.")
                st.rerun()

    drawn_numbers, last_drawn = get_draw_state(game_code)

    st.markdown("### Claims")
    pending_claims = get_all_claims(game_code, status="pending")
    if not pending_claims:
        st.caption("No pending claims.")
    else:
        for claim in pending_claims:
            prize_label = PRIZE_LABELS.get(claim["prize_level"], claim["prize_level"])
            with st.container(border=True):
                col_info, col_approve, col_reject = st.columns([4, 1, 1])
                with col_info:
                    st.markdown(
                        f"**{claim['player_name']}** — Ticket {claim['ticket_index'] + 1} — **{prize_label}**"
                    )
                    st.caption(f"Claimed at {claim['claimed_at']}")
                with col_approve:
                    if st.button("Approve", key=f"approve_{claim['id']}", type="primary"):
                        resolve_claim(claim["id"], approved=True)
                        st.rerun()
                with col_reject:
                    if st.button("Reject", key=f"reject_{claim['id']}"):
                        resolve_claim(claim["id"], approved=False)
                        st.rerun()
                player_tickets = get_player_tickets(game_code, claim["player_name"])
                tidx = claim["ticket_index"]
                if tidx < len(player_tickets):
                    ticket_grid, ticket_marks = player_tickets[tidx]
                    st.markdown(
                        render_ticket_html(ticket_grid, set(ticket_marks), set(drawn_numbers)),
                        unsafe_allow_html=True,
                    )
    with st.expander("All claims history"):
        all_claims = get_all_claims(game_code)
        if not all_claims:
            st.caption("No claims yet.")
        for claim in all_claims:
            prize_label = PRIZE_LABELS.get(claim["prize_level"], claim["prize_level"])
            st.write(
                f"{claim['player_name']} | Ticket {claim['ticket_index'] + 1} "
                f"| {prize_label} | {claim['status']} | {claim['claimed_at']}"
            )

    st.markdown("### Draw Board")
    st.markdown(
        render_draw_board_html(set(drawn_numbers), last_drawn),
        unsafe_allow_html=True,
    )
    st.caption("Red = latest draw, Green = previously drawn")

    st.markdown("### Draw Status")
    st.write(f"Last drawn: {last_drawn if last_drawn else 'None'}")
    st.write(f"Total drawn: {len(drawn_numbers)} / {len(NUMBER_POOL)}")
    st.write("Numbers drawn:")
    st.write(", ".join(str(n) for n in sorted(drawn_numbers)) or "No numbers drawn yet.")

    with st.expander("Recent games"):
        for row in recent_games():
            st.write(f"{row['game_code']} | {row['status']} | {row['created_at']}")


def main() -> None:
    st.set_page_config(page_title="Tombola", page_icon="🎱", layout="wide")
    init_db()

    with st.sidebar:
        st.title("Tombola")
        view = st.radio("View", ["Player", "Admin"], index=0)

    if view == "Player":
        player_view()
    else:
        admin_view()


if __name__ == "__main__":
    main()

