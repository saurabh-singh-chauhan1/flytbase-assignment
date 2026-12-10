# Drone Security Analyst Agent (prototype)

Watches a property through a docked drone. It ingests simulated telemetry and text frame descriptions, detects objects and events, remembers entities across the whole day, raises rule-based security and safety alerts, checks site door and motion sensors against what the drone sees, indexes every frame in SQLite with FTS5, and answers follow-up questions in a Streamlit dashboard.

## Run locally
```bash
pip install -r requirements.txt
streamlit run app.py
python -m pytest -q        # 50 tests
```

## Deploy (Streamlit Community Cloud, free)
1. Push this folder to a GitHub repo (public, or private with Streamlit access).
2. Go to https://share.streamlit.io, choose **Create app**, then **Deploy a public app from GitHub**.
3. Pick the repo and branch, set the main file to `app.py`, and click **Deploy**.
4. Check that the app is public (Settings, then Sharing). Then open the URL in an incognito window.

## Layout
| File | Role |
|---|---|
| `drone_agent/simulator.py` | Scripted day, random day (scale), and custom-frame parser. Telemetry: zone, x/y, lat/lon, altitude, battery |
| `drone_agent/analyzer.py` | Frame text to `Detection` (type, color, make/model, action). This is the seam for a VLM |
| `drone_agent/tracker.py` | Entity memory: re-ID, entries/visits, dwell time, flagged suspects |
| `drone_agent/rules.py` | Ordered alert rules with cooldowns and recommendations |
| `drone_agent/index.py` | SQLite tables frames, detections, events, alerts, sensor_events, plus FTS5 |
| `drone_agent/agent.py` | Orchestration, logs, one-sentence summary, Q&A router |
| `drone_agent/vlm.py` | Gemini video to structured frames (JSON schema), VLM analyzer, grounded LLM answers |
| `data/demo_video.json` | Cached Gemini output for the demo clip |
| `app.py` | Dashboard |
| `tests/test_agent.py` | Behaviour tests |
| `tools/yolo_boxes.py` | Offline: YOLO11 + ByteTrack on a clip, boxes saved to `data/yolo/<id>.json` for the video overlay (`pip install ultralytics yt-dlp`) |
| `experiments/` | Offline experiments (alert-noise ablation and incidents, VLM consistency + re-ID, text parser vs Gemini) and `RESULTS.md` |

## Custom frame format
`HH:MM | zone | description [| battery=NN | alt=NN | drone=drone-2]`. Zones: dock, main gate, parking lot, garage, warehouse, back fence, perimeter road.
A site sensor trip is `HH:MM | zone | sensor: side door opened` (or `sensor: motion`); the agent checks it against the drone's view of that zone within 2 minutes.
