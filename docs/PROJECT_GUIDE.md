# FlytBase Assignment: Project Guide

This one document covers the problem, the challenges, how the solution was built, and what is left to do.

- **Deadline:** 10 Dec 2026, 6:00 PM IST
- **Live app:** https://flytbase-assignment-a5j6fczznjjsxsjidtoupb.streamlit.app/
- **Repo:** https://github.com/saurabh-singh-chauhan1/flytbase-assignment
- **Report draft (Claude Doc):** https://claude.ai/artifact/2sXieyhvjJpcppDXfsqwGA. A local copy is in `docs/REPORT.md`.

---

## 1. Problem statement

Build a **Drone Security Analyst Agent**. A drone sits in a dock and monitors a fixed property. The agent must:

1. Process simulated drone **telemetry** (time, position, altitude) and **video frames**. The frames can be text descriptions such as "Frame 1: blue truck at gate".
2. **Analyse** frames to identify objects and events (vehicles, people) and **log** them with context, e.g. "Blue Ford F150 spotted at garage, 12:00."
3. Raise **security and safety alerts** from rules you define, e.g. "Person loitering at main gate, 00:01."
4. **Index every frame** (database or search tool) so it can be queried by time or by object, e.g. "show all truck events".

**Expected outputs:** a feature spec (value + 2-3 requirements), an architecture, a prototype with at least one AI-generated component, a frame index, and tests (e.g. "truck logged correctly", "alert raised at midnight").

**Bonus points:** a dashboard, a one-sentence AI video summary, and follow-up Q&A ("What objects were in the video?").

**Submission (3 public links):**

1. A live deployed app. A GitHub link does not count.
2. A PDF report. It weighs as much as the build.
3. A 5-minute video in your own voice, recorded in their portal. About 80% demo and 20% process, including your first prompt. A video without voiceover is rejected.

**Grading:** correctness and model performance 25% · reasoning and scalability 25% · experimentation and innovation 30% · documentation and process 20%. They don't review the code. They judge how *you* direct AI tools.

---

## 2. Challenges and how each was handled

| # | Challenge | Why it is hard | Solution |
|---|---|---|---|
| 1 | No real dataset or drone | The brief says to simulate, but the output still has to look meaningful | A hand-written 39-frame "day" with real incidents, a seeded random generator for scale, and a custom-frame input for live testing |
| 2 | Turning free text into structured objects | Descriptions vary ("Blue Ford F150 truck entering…") | A lexical analyzer extracts category, type, colour, make/model, outfit and action. It sits behind an interface, so a VLM can replace it |
| 3 | Context across the whole video | Single-frame rules can't spot repeat visitors or returning suspects | The entity tracker re-identifies objects by signature and keeps visits, dwell time and "flagged" status |
| 4 | Alert quality (false positives, spam) | One person across 5 frames would fire 5 alerts | Ordered rules (most severe wins per sighting), per-entity cooldowns, and a test that checks for no daytime alerts |
| 5 | Loitering needs time, not one frame | One frame can't show how long someone stayed | Dwell time is computed over consecutive sightings in the same zone (≥ 3 min) |
| 6 | Frame-by-frame indexing (new tech) | Needs queries by time, object and text | SQLite: `frames`, `detections` (one row per object), `events`, `alerts`, plus FTS5 full-text search |
| 7 | Real video for "innovation" | Text simulation alone looks thin | Gemini 2.5 Flash watches a YouTube clip or upload and returns structured JSON frames, which feed the same pipeline |
| 8 | VLM noise on real footage | A promo video has interviews and B-roll | The prompt was changed to keep only aerial shots and to describe a returning subject with the same words. Frames went from 55 to 31 and alerts from 8 to 4 |
| 9 | Gemini overload (HTTP 503) | Free-tier capacity spikes | Retry with backoff, then fall back to `gemini-flash-latest` and `gemini-2.5-flash-lite` |
| 10 | Follow-up Q&A without hallucination | A pure LLM can invent facts | An intent router answers from SQL and memory first. Gemini only gets open questions, grounded on a bounded memory dump |
| 11 | Scalability story | They grade "how it would scale" | Measured 0.16 ms/frame (20,000 frames in about 3.2 s on a laptop), plus a fleet-scale plan (Kafka, Redis, Postgres/pgvector, hierarchical summaries) |
| 12 | Secrets in a public repo | The API key must never be committed | `st.secrets["GEMINI_API_KEY"]`, with `.streamlit/secrets.toml` gitignored. The app works without a key using cached output |

---

## 3. Steps taken to build the solution

1. **Read the brief.** Extracted requirements, deliverables, grading and deadline.
2. **Chose the stack.** Python + Streamlit, deployed on Streamlit Community Cloud, because it gives real pytest tests, free hosting and Python-native UI.
3. **Wrote the spec and architecture** (`docs/spec-architecture.md`, `docs/architecture.png`).
4. **Simulator** (`drone_agent/simulator.py`): zones, telemetry, site sensors, the scripted day, the random day, and the custom-frame parser.
5. **Analyzer** (`analyzer.py`): text to `Detection`.
6. **Entity tracker** (`tracker.py`): re-ID, entries, visits, dwell, flagged.
7. **Rules** (`rules.py`): 9 rules. Security: intrusion, tampering, returning suspect, loitering, night person (not for uniformed police or security), repeat vehicle, after-hours vehicle. Safety: low battery, altitude band. Sensor fusion: a door or motion sensor trip is checked against the drone's view of the zone within 2 minutes (confirmed break-in, drone sent to look, false trip, faulty sensor).
8. **Index** (`index.py`): SQLite + FTS5, with query by object, colour, zone, time and text.
9. **Agent** (`agent.py`): orchestration, log lines, alert dedup, one-sentence summary, Q&A router, `context()` for the LLM.
10. **Tests** (`tests/test_agent.py`): 50 tests, all passing.
11. **Dashboard** (`app.py`): Overview, Video + detections (real video, by default a Skydio X10 clip: the clip plays with YOLO + ByteTrack boxes beside what the agent saw at that moment, `video_player.py`; boxes from `tools/yolo_boxes.py`), Frame replay with site map and Play/Pause, Sensors + drone (each sensor trip and the agent's verdict), Index search, Ask the agent, How it works. Custom frames has ready-made scenarios. Verified with screenshots.
12. **Pushed to GitHub and deployed** on Streamlit Cloud.
13. **Gemini integration** (`vlm.py`): video to JSON frames (response schema), `VLMAnalyzer`, grounded `llm_answer`, retry and fallback. Demo output cached in `data/demo_video.json`.
14. **Report and video script** drafted (`docs/REPORT.md`, `docs/VIDEO_SCRIPT.md`).

---

## 4. Repository layout

```
app.py                     Streamlit dashboard (entry point)
video_player.py            synced player: clip + the agent's view of each moment
drone_agent/
  simulator.py             telemetry + frames + sensor trips (scripted / random / custom)
  analyzer.py              lexical text -> Detection
  vlm.py                   Gemini video -> frames, VLMAnalyzer, llm_answer
  tracker.py               entity memory (re-ID, visits, dwell, flagged)
  rules.py                 alert rules + sensor fusion rules + severities + recommendations
  index.py                 SQLite + FTS5 frame index
  agent.py                 SecurityAgent: process(), summary(), ask(), context()
tests/test_agent.py        50 behaviour tests
tools/yolo_boxes.py        offline YOLO11 + ByteTrack -> data/yolo/<id>.json (boxes only, not the video)
experiments/               ablation, VLM consistency, text-parser-vs-VLM scripts, RESULTS.md
data/demo_video.json       cached Gemini output for the demo clip
docs/                      this guide, report, video script, spec, architecture + screenshots
.streamlit/config.toml     light theme
.streamlit/secrets.toml.example
private/                   assignment PDF (gitignored, confidential)
```

## 5. Run locally

```bash
pip install -r requirements.txt
cp .streamlit/secrets.toml.example .streamlit/secrets.toml   # add your Gemini key
streamlit run app.py
python -m pytest -q
```

To re-cache a different demo video, run this from the repo root:

```bash
python -c "import json,os; from drone_agent.vlm import describe_video; v=describe_video(os.environ['GEMINI_API_KEY'], youtube_url='https://www.youtube.com/watch?v=VIDEO_ID'); json.dump(v, open('data/demo_video.json','w'), indent=1); print(v['summary'])"
```

---

## 6. Remaining checklist (before 6 PM IST, 10 Dec)

- [x] Add `GEMINI_API_KEY` in Streamlit Cloud (App, then Settings, then Secrets), then reboot the app.
- [ ] Open the live link in incognito. Check every tab and the "Real video" feed.
- [ ] Optional: pick real drone patrol footage, re-cache `data/demo_video.json`, and push.
- [ ] Rewrite **AI tool usage** in the report with your real first prompt, your decisions and your corrections.
- [x] Move the video script out of the report (now `docs/VIDEO_SCRIPT.md`).
- [ ] Export the report as PDF.
- [ ] Rehearse the script once, then record 5 min in the portal with voiceover (80% demo, 20% process).
- [ ] Submit the 3 links: live app, PDF report, video.
- [ ] Rotate the Gemini key after the review period. It was shared in chat.
