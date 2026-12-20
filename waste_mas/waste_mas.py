"""
Intelligent Waste Management and Collection System
EEI6320 Mini Project - Project 5 (Multi-agent system, 3 agents)

This one file holds the whole system:
  1. Settings and dataset (bins.csv)
  2. Messages and the MessageBus (FIPA-ACL style communication)
  3. The three agents: MonitorAgent, PriorityAgent, RouteAgent
  4. The simulation (one step = one day)
  5. Fixed-schedule baseline and the comparison
  6. Test scenarios

Run the tests and the comparison:   python waste_mas.py
Run the dashboard:                  streamlit run app.py
"""
import csv
import math
import os
import random
from collections import deque
from dataclasses import dataclass

# ============================================================
# 1. SETTINGS AND DATASET
# ============================================================
DEPOT = (0.5, 5.8)          # truck depot position (x_km, y_km)
TRUCK_CAPACITY_L = 3000     # litres the truck can carry in one trip
ALERT_FILL = 75             # bin is "at risk" if fill >= 75 %
PREDICT_LIMIT = 95          # ... or if tomorrow's predicted fill >= 95 %
NEARBY_KM = 2.0             # half-full bins this close to an at-risk bin are picked up too
NEARBY_FILL = 45            # minimum fill for that "nearby" pickup
WASTED_FILL = 40            # emptying a bin below 40 % counts as a wasted stop
LOCATION_WEIGHT = {"hospital": 1.0, "market": 0.9, "school": 0.7, "home": 0.4}


@dataclass
class Bin:
    bin_id: str
    location: str
    type: str           # market, hospital, school, home
    x: float            # km
    y: float            # km
    capacity_l: int     # bin size in litres
    fill: float         # how full, in % (0-100)
    rate: float         # average increase in % per day

    @property
    def pos(self):
        return (self.x, self.y)

    @property
    def waste_l(self):
        return self.fill / 100 * self.capacity_l


def load_bins(path=None):
    path = path or os.path.join(os.path.dirname(os.path.abspath(__file__)), "bins.csv")
    with open(path, newline="") as f:
        return [Bin(r["bin_id"], r["location"], r["type"], float(r["x_km"]), float(r["y_km"]),
                    int(r["capacity_l"]), float(r["initial_fill"]), float(r["fill_rate"]))
                for r in csv.DictReader(f)]


def distance(a, b):
    """Straight-line distance in km between two (x, y) points."""
    return math.dist(a, b)


def nearest_neighbour(bins):
    """Route planning heuristic: from the depot, always go to the closest unvisited bin."""
    route, current, left = [], DEPOT, list(bins)
    while left:
        nxt = min(left, key=lambda b: distance(current, b.pos))
        route.append(nxt)
        left.remove(nxt)
        current = nxt.pos
    return route


def route_length(trip):
    """Depot -> bins -> depot, in km."""
    points = [DEPOT] + [b.pos for b in trip] + [DEPOT]
    return sum(distance(points[i], points[i + 1]) for i in range(len(points) - 1))


def pack_trips(bins):
    """Splits bins into trips that each stay within the truck capacity.
    Bins keep their order, so higher-priority bins go into earlier trips."""
    trips, current, load = [], [], 0.0
    for b in bins:
        if current and load + b.waste_l > TRUCK_CAPACITY_L:
            trips.append(current)
            current, load = [], 0.0
        current.append(b)
        load += b.waste_l
    if current:
        trips.append(current)
    return trips


# ============================================================
# 2. COMMUNICATION
# ============================================================
@dataclass
class Message:
    day: int
    sender: str
    receiver: str
    performative: str   # INFORM, REQUEST, PROPOSE, ACCEPT, REJECT
    content: dict       # the data the receiver uses
    text: str           # short readable summary for the dashboard log


class MessageBus:
    """Delivers messages between agents in the order they were sent, and keeps a log."""

    def __init__(self):
        self.agents = {}
        self.queue = deque()
        self.log = []

    def register(self, agent):
        self.agents[agent.name] = agent

    def send(self, msg):
        self.queue.append(msg)
        self.log.append(msg)

    def run(self):
        while self.queue:
            msg = self.queue.popleft()
            if msg.receiver in self.agents:      # "Truck" is not an agent, so its message is only logged
                self.agents[msg.receiver].on_message(msg)


class Agent:
    def __init__(self, name, sim):
        self.name = name
        self.sim = sim
        sim.bus.register(self)

    def send(self, receiver, performative, content, text):
        self.sim.bus.send(Message(self.sim.day, self.name, receiver, performative, content, text))

    def on_message(self, msg):
        pass


# ============================================================
# 3. THE THREE AGENTS
# ============================================================
class MonitorAgent(Agent):
    """Reads every bin's sensor and PREDICTS which bins will overflow (prediction)."""

    def read_sensors(self):
        readings, alerts = {}, []
        for b in self.sim.bins:
            readings[b.bin_id] = round(b.fill, 1)
            days_to_full = max(0.0, (100 - b.fill) / b.rate)
            tomorrow = b.fill + b.rate
            if b.fill >= ALERT_FILL or tomorrow >= PREDICT_LIMIT:
                alerts.append({"bin_id": b.bin_id, "fill": round(b.fill, 1),
                               "hours_to_full": round(days_to_full * 24)})
        if alerts:
            text = "At risk: " + ", ".join(f"{a['bin_id']} {a['fill']:.0f}% (full in ~{a['hours_to_full']}h)"
                                           for a in alerts)
        else:
            text = "No bins at risk. No collection needed today."
        self.send("Priority", "INFORM", {"readings": readings, "alerts": alerts}, text)


class PriorityAgent(Agent):
    """Scores and ranks bins (reasoning + decision-making) and answers defer proposals."""

    def __init__(self, name, sim):
        super().__init__(name, sim)
        self.ranking = []

    def on_message(self, msg):
        if msg.performative == "INFORM" and msg.sender == "Monitor":
            self.prioritise(msg.content)
        elif msg.performative == "PROPOSE":
            self.answer_proposal(msg.content)

    def score(self, b, fill):
        """score = 0.5 x fill + 0.3 x urgency + 0.2 x location importance (all on a 0-100 scale)."""
        days_to_full = max(0.0, (100 - fill) / b.rate)
        urgency = max(0.0, 100 - days_to_full * 40)     # full now -> 100, full in 2.5+ days -> 0
        return round(0.5 * fill + 0.3 * urgency + 0.2 * LOCATION_WEIGHT[b.type] * 100, 1)

    def prioritise(self, content):
        readings, alerts = content["readings"], content["alerts"]
        if not alerts:
            return
        must = [a["bin_id"] for a in alerts]
        # Rule: also pick up half-full bins close to an at-risk bin (saves a trip tomorrow)
        nearby = [b.bin_id for b in self.sim.bins
                  if b.bin_id not in must and readings[b.bin_id] >= NEARBY_FILL
                  and any(distance(b.pos, self.sim.get(m).pos) <= NEARBY_KM for m in must)]
        self.ranking = sorted(
            ({"bin_id": i, "fill": readings[i], "score": self.score(self.sim.get(i), readings[i]),
              "reason": "at risk" if i in must else "nearby"} for i in must + nearby),
            key=lambda r: r["score"], reverse=True)
        text = "Collect in this order: " + ", ".join(f"{r['bin_id']}({r['score']:.0f})" for r in self.ranking)
        self.send("Route", "REQUEST", {"bins": self.ranking}, text)

    def answer_proposal(self, content):
        b = self.sim.get(content["bin_id"])
        if b.fill + b.rate >= 100:   # expected fill tomorrow (average rate, not the random value)
            self.send("Route", "REJECT", {"bin_id": b.bin_id},
                      f"No. {b.bin_id} will overflow tomorrow. Send an extra trip.")
        else:
            self.send("Route", "ACCEPT", {"bin_id": b.bin_id}, f"OK, {b.bin_id} can wait until tomorrow.")


class RouteAgent(Agent):
    """Checks truck capacity, NEGOTIATES with the Priority agent and PLANS the route."""

    def __init__(self, name, sim):
        super().__init__(name, sim)
        self.plan, self.trip1, self.rejected, self.waiting = [], [], [], set()

    def on_message(self, msg):
        if msg.performative == "REQUEST":
            self.check_capacity(msg.content["bins"])
        elif msg.performative in ("ACCEPT", "REJECT"):
            self.receive_answer(msg)

    def check_capacity(self, ranking):
        self.trip1, self.rejected, self.waiting = [], [], set()
        load = 0.0
        for item in ranking:                           # highest score first
            b = self.sim.get(item["bin_id"])
            if load + b.waste_l <= TRUCK_CAPACITY_L:
                self.trip1.append(b)
                load += b.waste_l
            else:                                      # no room: ask Priority if this bin can wait
                self.waiting.add(b.bin_id)
                self.send("Priority", "PROPOSE", {"bin_id": b.bin_id, "action": "defer"},
                          f"Truck is full ({load:.0f}/{TRUCK_CAPACITY_L} L). Can {b.bin_id} wait until tomorrow?")
        if not self.waiting:
            self.make_plan()

    def receive_answer(self, msg):
        self.waiting.discard(msg.content["bin_id"])
        if msg.performative == "REJECT":
            self.rejected.append(self.sim.get(msg.content["bin_id"]))
        if not self.waiting:                           # all answers received
            self.make_plan()

    def make_plan(self):
        # Trip 1 already fits. Rejected bins go into extra trips, and each extra trip is
        # checked against the truck capacity again (in priority order).
        trips = ([self.trip1] if self.trip1 else []) + pack_trips(self.rejected)
        self.plan = [nearest_neighbour(t) for t in trips]
        km = sum(route_length(t) for t in self.plan)
        text = " | ".join("Depot -> " + " -> ".join(b.bin_id for b in t) + " -> Depot" for t in self.plan)
        self.send("Truck", "INFORM", {"trips": [[b.bin_id for b in t] for t in self.plan], "km": round(km, 2)},
                  f"{text} ({km:.1f} km)")


# ============================================================
# 4. SIMULATION  (one step = one day)
# ============================================================
class WasteSimulation:
    def __init__(self, seed=42, mode="intelligent", fixed_every=2):
        self.rng = random.Random(seed)       # fixed seed -> the same results every run
        self.mode = mode                     # "intelligent" or "fixed"
        self.fixed_every = fixed_every       # fixed mode: collect all bins every N days
        self.bins = load_bins()
        self.day = 0
        self.stats = {"trips": 0, "km": 0.0, "stops": 0, "wasted_stops": 0, "overflows": 0}
        self.snapshot = {b.bin_id: b.fill for b in self.bins}   # fills before today's collection
        self.today_plan = []
        self.bus = MessageBus()
        self.monitor = MonitorAgent("Monitor", self)
        self.priority = PriorityAgent("Priority", self)
        self.route = RouteAgent("Route", self)

    def get(self, bin_id):
        return next(b for b in self.bins if b.bin_id == bin_id)

    def generate_waste(self):
        """The environment: every bin fills by its daily rate, with +/-25 % random variation."""
        for b in self.bins:
            b.fill = min(100.0, b.fill + b.rate * self.rng.uniform(0.75, 1.25))
            if b.fill >= 100:
                self.stats["overflows"] += 1     # counted once per overflowing bin per day

    def step(self, generate=True):
        self.day += 1
        if generate:
            self.generate_waste()
        self.snapshot = {b.bin_id: round(b.fill, 1) for b in self.bins}
        if self.mode == "intelligent":
            self.priority.ranking, self.route.plan = [], []
            self.monitor.read_sensors()          # Monitor -> Priority -> Route -> (Priority) -> Truck
            self.bus.run()
            plan = self.route.plan
        else:                                    # baseline: fixed timetable, all bins, fixed order
            plan = pack_trips(self.bins) if self.day % self.fixed_every == 0 else []   # same 3000 L limit
        self.today_plan = [[b.bin_id for b in t] for t in plan]
        self.collect(plan)

    def collect(self, plan):
        for trip in plan:
            self.stats["trips"] += 1
            self.stats["km"] += route_length(trip)
            for b in trip:
                self.stats["stops"] += 1
                if b.fill < WASTED_FILL:
                    self.stats["wasted_stops"] += 1
                b.fill = 0.0

    def messages_today(self):
        return [m for m in self.bus.log if m.day == self.day]


# ============================================================
# 5. FIXED SCHEDULE vs INTELLIGENT
# ============================================================
def compare(days=30, seeds=20):
    """Runs every mode with the same seeds and returns the average results per mode."""
    modes = [("Fixed (every 2 days)", "fixed", 2), ("Fixed (every 3 days)", "fixed", 3),
             ("Intelligent agents", "intelligent", 2)]
    rows = []
    for label, mode, every in modes:
        total = {"trips": 0, "km": 0.0, "stops": 0, "wasted_stops": 0, "overflows": 0}
        for seed in range(1, seeds + 1):
            sim = WasteSimulation(seed=seed, mode=mode, fixed_every=every)
            for _ in range(days):
                sim.step()
            for k in total:
                total[k] += sim.stats[k]
        rows.append({"mode": label, **{k: round(v / seeds, 1) for k, v in total.items()}})
    return rows


# ============================================================
# 6. TEST SCENARIOS
# ============================================================
def _set_fills(sim, by_type):
    for b in sim.bins:
        b.fill = by_type.get(b.type, b.fill)

SCENARIOS = {
    "1. No bins at risk": lambda s: _set_fills(s, {"market": 20, "hospital": 20, "school": 20, "home": 20}),
    "2. Normal day": lambda s: _set_fills(s, {"market": 80, "hospital": 50, "school": 40, "home": 30}),
    "3. Truck capacity exceeded": lambda s: _set_fills(s, {"market": 68, "hospital": 85, "school": 85, "home": 30}),
    "4. Overflow risk (extra trips)": lambda s: _set_fills(s, {"market": 95, "hospital": 90, "school": 50, "home": 30}),
}


def run_scenario(name):
    """Sets the bins to a known state and runs one intelligent day without random waste."""
    sim = WasteSimulation(seed=1)
    SCENARIOS[name](sim)
    sim.step(generate=False)
    return sim


if __name__ == "__main__":
    for name in SCENARIOS:
        sim = run_scenario(name)
        print(f"\n=== {name} ===")
        for m in sim.messages_today():
            print(f"  {m.sender:>8} -> {m.receiver:<8} {m.performative:<8} {m.text}")
        print(f"  Trips today: {len(sim.today_plan)}")

    print("\n=== Fixed schedule vs Intelligent (30 days, average of 20 seeds) ===")
    print(f"  {'Mode':<22}{'Trips':>7}{'km':>8}{'Stops':>7}{'Wasted':>8}{'Overflows':>11}")
    for r in compare():
        print(f"  {r['mode']:<22}{r['trips']:>7}{r['km']:>8}{r['stops']:>7}{r['wasted_stops']:>8}{r['overflows']:>11}")
