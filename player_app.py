import hashlib

import streamlit as st

from tombola_core import (
    MarkNotYetDrawnError,
    assign_tickets_for_player,
    game_exists,
    get_draw_state,
    get_player_tickets,
    init_db,
    mark_drawn_for_ticket,
    ticket_numbers,
    toggle_mark_on_ticket,
)


def _ticket_button_key_fragment(player_key: str) -> str:
    digest = hashlib.sha256(player_key.encode("utf-8")).hexdigest()[:12]
    return f"p{digest}"


def main() -> None:
    st.set_page_config(page_title="Tombola Player", page_icon="🎟️", layout="wide")
    st.title("Tombola Player")
    st.caption("Join with game code and your name. Tap cells to mark numbers once drawn.")
    init_db()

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
        "Each row matches your ticket grid. **Tap a number** to mark or unmark. "
        "You can only mark numbers that have already been drawn."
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
#                                st.error(
#                                    f"{n} hasn’t been drawn yet. Wait until this number is called."
#                                )
#                                st.stop()
                                st.warning(
                                    f"{n} hasn’t been drawn yet. Wait until this number is called."
                                )
                                st.rerun()
        matched_draws = [n for n in ticket_numbers(ticket) if n in drawn_round]
        caption_marks = len(existing_list)
        st.caption(
            f"{caption_marks}/15 marked on ticket | "
            f"{len(matched_draws)} drawn numbers on this ticket"
        )

        if st.button("Auto-mark drawn numbers", key=f"auto_{pk}_{idx}"):
            mark_drawn_for_ticket(game_code, player_key, idx)
            st.success("Applied auto-mark.")
            st.rerun()


if __name__ == "__main__":
    main()
