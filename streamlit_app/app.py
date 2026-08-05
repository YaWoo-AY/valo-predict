"""Internal tool for inspecting the model. Not the public website: no styling on purpose.

Run:  streamlit run streamlit_app/app.py
Needs `python -m valo elo-backtest` to have been run at least once.
"""
from __future__ import annotations

import sqlite3

import altair as alt
import pandas as pd
import streamlit as st

from valo import app_data as q
from valo.config import DB_PATH

st.set_page_config(page_title="valo-predict (internal)", layout="wide")


@st.cache_resource
def get_conn() -> sqlite3.Connection:
    return sqlite3.connect(DB_PATH, check_same_thread=False)


conn = get_conn()
models = q.available_models(conn)
if not models:
    st.error("No backtest found. Run `python -m valo elo-backtest` (and `python -m valo map-backtest`) first.")
    st.stop()

MODEL_NAMES = {"map_lr": "Map model (Phase 3)", "elo": "Elo baseline (Phase 2)"}
model = st.sidebar.selectbox("Model", models, format_func=lambda m: MODEL_NAMES.get(m, m))
page = st.sidebar.radio("Page", ["Overview", "Predictions", "Match detail", "Calibration", "Biggest misses", "Ratings"])
run = q.latest_run(conn, model)
periods = q.splits(conn, model)
st.sidebar.caption(f"{MODEL_NAMES.get(model, model)} · run {run['run_id']} · {run['created_at']}")

# ---------------------------------------------------------------------------
if page == "Overview":
    st.title(MODEL_NAMES.get(model, model))
    st.write("Log loss below 0.693 beats a coin flip. **Test** = Jul 2025 onward. "
             + ("Rows ending in `_elo` are the Elo baseline on the same matches." if model != "elo" else
                "The test rows are the bar later models must beat."))
    df = q.metrics_table(run)
    st.dataframe(df.style.format({"log_loss": "{:.4f}", "brier": "{:.4f}", "accuracy": "{:.3f}",
                                  "ece": "{:.3f}", "vs coin flip": "{:+.4f}"}), use_container_width=True)
    if "coefficients" in run["metrics"]:
        st.subheader("Feature weights (standardised log-odds)")
        w = pd.Series(run["metrics"]["coefficients"]).sort_values(key=abs, ascending=False)
        st.bar_chart(w)
    if run["metrics"].get("veto_test", {}).get("steps"):
        v = run["metrics"]["veto_test"]
        st.caption(f"Veto model on test: {v['model'] / v['steps']:.3f} log-likelihood per pick/ban "
                   f"(uniform guess {v['uniform'] / v['steps']:.3f}).")
    st.subheader("Parameters")
    st.json(run["params"])

# ---------------------------------------------------------------------------
elif page == "Predictions":
    st.title("Series predictions (pre-veto)")
    c1, c2 = st.columns(2)
    split = c1.selectbox("Period", periods)
    team = c2.selectbox("Team", ["(all)"] + q.team_names(conn))
    df = q.series_table(conn, split=split, team=None if team == "(all)" else team, model=model)
    st.caption(f"{len(df)} series · favourite won {df['correct'].mean():.1%} · log loss {df['log_loss'].mean():.4f}")
    st.dataframe(df[["date", "event", "team_a", "team_b", "favourite", "fav_prob", "winner", "score", "correct"]]
                 .assign(date=lambda d: d["date"].str[:10]),
                 use_container_width=True, hide_index=True,
                 column_config={"fav_prob": st.column_config.NumberColumn("fav prob", format="%.2f")})

# ---------------------------------------------------------------------------
elif page == "Match detail":
    st.title("Match detail")
    df = q.series_table(conn, model=model)
    labels = (df["date"].str[:10] + "  " + df["team_a"] + " vs " + df["team_b"] + "  (" + df["event"] + ")").tolist()
    choice = st.selectbox("Match", range(len(df)), format_func=lambda i: labels[i])
    row = df.iloc[choice]
    c1, c2, c3 = st.columns(3)
    c1.metric(f"{row.team_a} win (pre-veto)", f"{row.p_pre:.0%}")
    c2.metric(f"{row.team_a} win (post-veto)", f"{row.p_post:.0%}")
    c3.metric("Result", f"{row.winner} {row.score}")
    st.subheader("Predicted score distribution (post-veto)")
    dist = q.score_distribution(conn, int(row.match_id), model=model)
    # Label each score with the team that wins it, team A's wins first: "LOUD 3-0", ..., "Team Vitality 3-0".
    labelled = {}
    for score, prob in sorted(dist.items(), key=lambda kv: (-int(kv[0].split("-")[0]), int(kv[0].split("-")[1]))):
        a, b = (int(x) for x in score.split("-"))
        labelled[f"{row.team_a} {a}-{b}" if a > b else f"{row.team_b} {b}-{a}"] = prob
    chart_df = pd.DataFrame({"score": list(labelled), "probability": list(labelled.values())})
    st.altair_chart(alt.Chart(chart_df).mark_bar().encode(
        x=alt.X("score:N", sort=None, title=None, axis=alt.Axis(labelAngle=0)),
        y=alt.Y("probability:Q", axis=alt.Axis(format="%")),
        tooltip=["score", alt.Tooltip("probability:Q", format=".1%")]), use_container_width=True)
    st.subheader("Maps")
    maps = q.match_maps(conn, int(row.match_id), model=model)
    maps["winner"] = maps["a_won"].map({1: row.team_a, 0: row.team_b})
    maps["picked_by"] = maps["picked_by"].fillna("decider")
    st.dataframe(maps.drop(columns="a_won").rename(columns={"p_a": f"P({row.team_a})"}),
                 use_container_width=True, hide_index=True)

# ---------------------------------------------------------------------------
elif page == "Calibration":
    st.title("Calibration (favourite's side)")
    c1, c2 = st.columns(2)
    kind = c1.selectbox("Prediction", ["map", "series"])
    split = c2.selectbox("Period", [p for p in periods if p != "burnin"])
    df = q.calibration_df(conn, kind=kind, split=split, model=model)
    st.write("Each point: predictions in one probability bucket. On the diagonal = well calibrated.")
    chart = pd.DataFrame({"predicted": df["mean_pred"], "observed": df["observed"],
                          "perfect": df["mean_pred"]}).set_index("predicted")
    st.line_chart(chart)
    st.dataframe(df, use_container_width=True, hide_index=True)

# ---------------------------------------------------------------------------
elif page == "Biggest misses":
    st.title("Most confident wrong calls")
    split = st.selectbox("Period", [p for p in periods if p != "burnin"])
    df = q.biggest_misses(conn, split=split, model=model)
    st.write("Look here for data bugs (wrong roster, stand-ins, forfeits) and for missing features.")
    st.dataframe(df[["date", "event", "favourite", "fav_prob", "winner", "score"]]
                 .assign(date=lambda d: d["date"].str[:10]), use_container_width=True, hide_index=True)

# ---------------------------------------------------------------------------
elif page == "Ratings":
    st.title("Current Elo ratings")
    st.caption("Ratings come from the Elo baseline whichever model is selected.")
    c1, c2 = st.columns(2)
    region = c1.selectbox("Region", ["(all)", "americas", "emea", "pacific", "china"])
    since = c2.text_input("Played since", "2026-01-01")
    df = q.ratings_df(conn, region=None if region == "(all)" else region, active_since=since)
    st.caption("Cross-region comparisons are rough: the region-strength term is off in this baseline. "
               "Teams with fewer than 40 maps are marked: their rating is still mostly the starting guess.")
    df["last_played"] = df["last_played"].str[:10]
    df["reliable"] = df["maps_played"] >= 40
    st.dataframe(df, use_container_width=True, hide_index=True)
