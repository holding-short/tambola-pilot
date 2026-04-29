import os

import streamlit as st

from tombola_core import (
    NUMBER_POOL,
    clear_all_tickets,
    create_game,
    draw_number,
    game_exists,
    get_draw_state,
    init_db,
    recent_games,
    render_draw_board_html,
    reset_draws,
)


DEFAULT_ADMIN_PASSWORD = "admin123"


def admin_login() -> bool:
    if "admin_authenticated" not in st.session_state:
        st.session_state.admin_authenticated = False
    if "clear_tickets_armed" not in st.session_state:
        st.session_state.clear_tickets_armed = False
    if "reset_draws_armed" not in st.session_state:
        st.session_state.reset_draws_armed = False

    if st.session_state.admin_authenticated:
        return True

    st.info("Admin access requires a password.")
    with st.form("admin_login_form"):
        password = st.text_input("Admin password", type="password")
        submitted = st.form_submit_button("Login")
    if submitted:
        configured_password = os.getenv("ADMIN_PASSWORD", DEFAULT_ADMIN_PASSWORD)
        if password == configured_password:
            st.session_state.admin_authenticated = True
            st.success("Admin authenticated.")
            return True
        st.error("Invalid password.")
    return False


def main() -> None:
    st.set_page_config(page_title="Tombola Admin", page_icon="🔒", layout="wide")
    st.title("Tombola Admin")
    st.caption("Admin-only view: launch game rounds, draw numbers, and manage state.")
    init_db()

    if not admin_login():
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


if __name__ == "__main__":
    main()
