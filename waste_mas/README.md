# Intelligent Waste Management System (EEI6320 - Project 5)

Multi-agent system with 3 cooperating agents that monitor bin levels,
prioritise collection and recommend collection routes.

## Run
    pip install -r requirements.txt
    python waste_mas.py        # test scenarios + fixed vs intelligent comparison (console)
    streamlit run app.py       # dashboard

## Files
| File | What it holds |
|---|---|
| bins.csv | Simulated dataset: 14 bins with location, type, capacity (L), initial fill (%), fill rate (%/day) |
| waste_mas.py | Agents, messaging, simulation, comparison and test scenarios |
| app.py | Streamlit dashboard (map, agent messages, ranking, scenarios, comparison) |

## Agents and intelligent capabilities
| Agent | Does | Capability | Sends |
|---|---|---|---|
| MonitorAgent | Reads sensors, predicts hours until each bin is full | Prediction | INFORM -> Priority |
| PriorityAgent | Scores bins (0.5 fill + 0.3 urgency + 0.2 location), adds nearby half-full bins, answers defer proposals | Reasoning, decision-making | REQUEST, ACCEPT, REJECT |
| RouteAgent | Checks truck capacity, negotiates, plans nearest-neighbour route | Planning, negotiation | PROPOSE -> Priority, INFORM -> Truck |

Message flow each day:
Monitor --INFORM--> Priority --REQUEST--> Route --PROPOSE--> Priority --ACCEPT/REJECT--> Route --INFORM--> Truck
