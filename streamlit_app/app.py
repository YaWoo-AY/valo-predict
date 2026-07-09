"""Internal tool for inspecting the model. Not the public website: no styling on purpose.

Run:  streamlit run streamlit_app/app.py
Needs `python -m valo elo-backtest` to have been run at least once.
"""
from __future__ import annotations

import sqlite3

import pandas as pd
import streamlit as st

from valo import app_data as q
from valo.config import DB_PATH

st.set_page_config(page_title="valo-predict (internal)", layout="wide")


@st.cache_resource
def get_conn() -> sqlite3.Connection:
    return sqlite3.connect(DB_PATH, check_same_thread=False)


conn = get_conn()
run = q.latest_run(conn)
if run is None:
    st.error("No backtest found. Run `python -m valo elo-backtest` first.")
    st.stop()

page = st.sidebar.radio("Page", ["Overview", "Predictions", "Match detail", "Calibration", "Biggest misses", "Ratings"])
st.sidebar.caption(f"Elo run {run['run_id']} · {run['created_at']}")

# ---------------------------------------------------------------------------
if page == "Overview":
    st.title("Elo baseline")
    st.write("Log loss below 0.693 beats a coin flip. The **test** rows (Jul 2025 onward) are the bar to beat.")
    df = q.metrics_table(run)
    st.dataframe(df.style.format({"log_loss": "{:.4f}", "brier": "{:.4f}", "accuracy": "{:.3f}",
                                  "ece": "{:.3f}", "vs coin flip": "{:+.4f}"}), use_container_width=True)
    st.subheader("Parameters")
    st.json(run["params"])

# ---------------------------------------------------------------------------
elif page == "Predictions":
    st.title("Series predictions (pre-veto)")
    c1, c2 = st.columns(2)
    split = c1.selectbox("Period", ["test", "valid", "train", "burnin"])
    team = c2.selectbox("Team", ["(all)"] + q.team_names(conn))
    df = q.series_table(conn, split=split, team=None if team == "(all)" else team)
    st.caption(f"{len(df)} series · favourite won {df['correct'].mean():.1%} · log loss {df['log_loss'].mean():.4f}")
    st.dataframe(df[["date", "event", "team_a", "team_b", "favourite", "fav_prob", "winner", "score", "correct"]]
                 .assign(date=lambda d: d["date"].str[:10]),
                 use_container_width=True, hide_index=True,
                 column_config={"fav_prob": st.column_config.NumberColumn("fav prob", format="%.2f")})

# ---------------------------------------------------------------------------
elif page == "Match detail":
    st.title("Match detail")
    df = q.series_table(conn)
    labels = (df["date"].str[:10] + "  " + df["team_a"] + " vs " + df["team_b"] + "  (" + df["event"] + ")").tolist()
    choice = st.selectbox("Match", range(len(df)), format_func=lambda i: labels[i])
    row = df.iloc[choice]
    c1, c2, c3 = st.columns(3)
    c1.metric(f"{row.team_a} win (pre-veto)", f"{row.p_pre:.0%}")
    c2.metric(f"{row.team_a} win (post-veto)", f"{row.p_post:.0%}")
    c3.metric("Result", f"{row.winner} {row.score}")
    st.subheader("Predicted score distribution (post-veto)")
    dist = q.score_distribution(conn, int(row.match_id))
    st.bar_chart(pd.Series(dist, name="probability"))
    st.subheader("Maps")
    maps = q.match_maps(conn, int(row.match_id))
    maps["winner"] = maps["a_won"].map({1: row.team_a, 0: row.team_b})
    st.dataframe(maps.drop(columns="a_won").rename(columns={"p_a": f"P({row.team_a})"}),
                 use_container_width=True, hide_index=True)

# ---------------------------------------------------------------------------
elif page == "Calibration":
    st.title("Calibration (favourite's side)")
    c1, c2 = st.columns(2)
    kind = c1.selectbox("Prediction", ["map", "series"])
    split = c2.selectbox("Period", ["test", "valid", "train"])
    df = q.calibration_df(conn, kind=kind, split=split)
    st.write("Each point: predictions in one probability bucket. On the diagonal = well calibrated.")
    chart = pd.DataFrame({"predicted": df["mean_pred"], "observed": df["observed"],
                          "perfect": df["mean_pred"]}).set_index("predicted")
    st.line_chart(chart)
    st.dataframe(df, use_container_width=True, hide_index=True)

# ---------------------------------------------------------------------------
elif page == "Biggest misses":
    st.title("Most confident wrong calls")
    split = st.selectbox("Period", ["test", "valid", "train"])
    df = q.biggest_misses(conn, split=split)
    st.write("Look here for data bugs (wrong roster, stand-ins, forfeits) and for missing features.")
    st.dataframe(df[["date", "event", "favourite", "fav_prob", "winner", "score"]]
                 .assign(date=lambda d: d["date"].str[:10]), use_container_width=True, hide_index=True)

# ---------------------------------------------------------------------------
elif page == "Ratings":
    st.title("Current Elo ratings")
    c1, c2 = st.columns(2)
    region = c1.selectbox("Region", ["(all)", "americas", "emea", "pacific", "china"])
    since = c2.text_input("Played since", "2026-01-01")
    df = q.ratings_df(conn, region=None if region == "(all)" else region, active_since=since)
    st.caption("Cross-region comparisons are rough: the region-strength term is off in this baseline.")
    st.dataframe(df, use_container_width=True, hide_index=True)
