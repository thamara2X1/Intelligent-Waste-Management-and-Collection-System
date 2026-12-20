"""
Dashboard for the Intelligent Waste Management System.
Run:  streamlit run app.py
"""
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from waste_mas import DEPOT, SCENARIOS, TRUCK_CAPACITY_L, WasteSimulation, compare, run_scenario

st.set_page_config(page_title="Intelligent Waste MAS", layout="wide")
st.title("Intelligent Waste Management – Multi-Agent System")
st.caption(f"Agents: Monitor → Priority → Route  ·  Truck capacity {TRUCK_CAPACITY_L} L  ·  Simulated data")

TRIP_COLOURS = ["#d9480f", "#7048e8", "#1c7ed6"]


@st.cache_data
def cached_compare(days, seeds):
    return compare(days, seeds)


def draw_map(sim):
    """Bins coloured by fill (before today's collection) and today's truck trips."""
    fig = go.Figure()
    for n, trip in enumerate(sim.today_plan):
        pts = [DEPOT] + [sim.get(i).pos for i in trip] + [DEPOT]
        fig.add_trace(go.Scatter(x=[p[0] for p in pts], y=[p[1] for p in pts], mode="lines",
                                 line=dict(color=TRIP_COLOURS[n % 3], width=3, dash="dash"),
                                 name=f"Trip {n + 1}"))
    fills = [sim.snapshot[b.bin_id] for b in sim.bins]
    fig.add_trace(go.Scatter(
        x=[b.x for b in sim.bins], y=[b.y for b in sim.bins], mode="markers+text",
        text=[f"{b.bin_id}<br>{f:.0f}%" for b, f in zip(sim.bins, fills)], textposition="top center",
        marker=dict(size=[12 + b.capacity_l / 80 for b in sim.bins], color=fills, cmin=0, cmax=100,
                    colorscale=[[0, "#2b8a3e"], [0.6, "#f59f00"], [1, "#e03131"]],
                    colorbar=dict(title="Fill %"), line=dict(width=1, color="#333")),
        customdata=[[b.location, b.type, b.capacity_l] for b in sim.bins],
        hovertemplate="%{customdata[0]} (%{customdata[1]})<br>%{marker.color:.0f}% of %{customdata[2]} L<extra></extra>",
        name="Bins"))
    fig.add_trace(go.Scatter(x=[DEPOT[0]], y=[DEPOT[1]], mode="markers+text", text=["Depot"],
                             textposition="bottom center", marker=dict(symbol="square", size=18, color="#222"),
                             name="Depot"))
    fig.update_layout(height=480, margin=dict(l=10, r=10, t=10, b=10), legend=dict(orientation="h", y=-0.16),
                      xaxis=dict(title="km", range=[-0.2, 10.2]), yaxis=dict(title="km", range=[10, 0]))
    return fig


def show_day(sim):
    left, right = st.columns([3, 2])
    with left:
        st.plotly_chart(draw_map(sim), width="stretch")
    with right:
        st.subheader("Agent messages")
        msgs = sim.messages_today()
        if not msgs:
            st.info("Fixed schedule: agents are not used." if sim.mode == "fixed" else "No messages.")
        box = st.container(height=330) if len(msgs) > 6 else st.container()
        with box:
            for m in msgs:
                st.markdown(f"**{m.sender} → {m.receiver}** `{m.performative}`  \n{m.text}")
        st.subheader("Priority ranking")
        if sim.priority.ranking:
            st.dataframe(pd.DataFrame(sim.priority.ranking), hide_index=True, width="stretch")
        else:
            st.write("No bins ranked today.")
        st.write("**Today's trips:** " + (" | ".join(" → ".join(t) for t in sim.today_plan) or "none"))


tab1, tab2, tab3 = st.tabs(["Live simulation", "Test scenarios", "Fixed vs Intelligent"])

# ---------- Tab 1: day-by-day simulation ----------
with tab1:
    c1, c2, c3 = st.columns([2, 1, 1])
    mode = c1.radio("Mode", ["intelligent", "fixed"], horizontal=True,
                    format_func=lambda m: "Intelligent agents" if m == "intelligent" else "Fixed schedule (every 2 days)")
    seed = c2.number_input("Random seed", 1, 9999, 42)
    if "sim" not in st.session_state or st.session_state.sim.mode != mode or st.session_state.seed != seed:
        st.session_state.sim, st.session_state.seed = WasteSimulation(seed=seed, mode=mode), seed
    sim = st.session_state.sim

    b1, b2, b3 = st.columns(3)
    if b1.button("Next day", type="primary", width="stretch"):
        sim.step()
    if b2.button("Run 7 days", width="stretch"):
        for _ in range(7):
            sim.step()
    if b3.button("Reset", width="stretch"):
        st.session_state.sim = sim = WasteSimulation(seed=seed, mode=mode)

    m = st.columns(5)
    m[0].metric("Day", sim.day)
    m[1].metric("Trips", sim.stats["trips"])
    m[2].metric("Distance", f"{sim.stats['km']:.1f} km")
    m[3].metric("Overflow bin-days", sim.stats["overflows"])
    m[4].metric("Wasted stops (<40%)", sim.stats["wasted_stops"])
    show_day(sim)

# ---------- Tab 2: test scenarios ----------
with tab2:
    st.write("Each scenario sets the bins to a known state and runs one day, so you can see how the agents decide.")
    name = st.selectbox("Scenario", list(SCENARIOS))
    show_day(run_scenario(name))

# ---------- Tab 3: comparison ----------
with tab3:
    c1, c2 = st.columns(2)
    days = c1.slider("Days to simulate", 10, 60, 30)
    seeds = c2.slider("Number of seeds (runs) to average", 5, 50, 20)
    df = pd.DataFrame(cached_compare(days, seeds)).set_index("mode")
    st.dataframe(df, width="stretch")
    labels = {"km": "Distance (km)", "overflows": "Overflow bin-days", "wasted_stops": "Wasted stops", "trips": "Trips"}
    cols = st.columns(4)
    for col, (key, label) in zip(cols, labels.items()):
        fig = go.Figure(go.Bar(x=df.index, y=df[key], marker_color=["#868e96", "#adb5bd", "#d9480f"]))
        fig.update_layout(title=label, height=300, margin=dict(l=10, r=10, t=40, b=10))
        col.plotly_chart(fig, width="stretch")
