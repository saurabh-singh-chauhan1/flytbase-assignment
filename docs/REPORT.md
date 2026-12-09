# Drone Security Analyst Agent – Report

Live app: https://flytbase-assignment-a5j6fczznjjsxsjidtoupb.streamlit.app/

## Feature spec

The agent replaces a guard watching screens. It turns a docked drone's video and telemetry into a searchable record of the day, and it raises an alert only when something needs a human.

**Value to a property owner**
- 24/7 coverage without staffing a monitoring desk.
- Answers like "when did the blue F150 come in?" in seconds instead of scrubbing footage.
- Few, high-signal alerts with context (repeat visitor, time of day, restricted zone) and a recommended action.

**Key requirements**
1. **Real-time alerting.** Rules are evaluated on every frame and fire on the frame where the condition becomes true. Alerts are deduplicated per object and rule, and carry a severity plus a recommendation.
2. **Frame-by-frame index.** Every frame is stored with its timestamp, telemetry and detected objects. It can be queried by time range, object, colour, zone or free text.
3. **Context across the whole video.** The agent knows when a vehicle or person it sees is one it saw earlier. It uses that memory in its alerts, in a one-sentence summary, and in follow-up Q&A.

## Approach and architecture

Every frame goes through one pipeline: analyse it, update memory, check the rules, and index it. Simulated text frames and real video use the same pipeline, and only the analyzer changes.

![Architecture](architecture.png)

- **Analyzer** turns a frame into structured detections: category, type, colour, make/model, outfit and action. The baseline is a deterministic lexical parser. On real video, Gemini returns the same fields through a JSON schema.
- **Entity tracker** re-identifies objects by signature (e.g. `vehicle:blue:Ford:F150:truck`). It counts entries and visits, measures dwell time per zone, and marks entities flagged by a HIGH or CRITICAL alert.
- **Rules engine** runs ordered, declarative rules with per-entity cooldowns. Only the most severe rule fires per sighting.
- **Index**: SQLite tables `frames`, `detections` (one row per object), `events` and `alerts`, plus FTS5 full-text search.
- **Summary + Q&A**: an intent router answers common questions from SQL and memory. Open questions go to Gemini with a bounded dump of the agent's memory.

Key decision: the rules stay deterministic code and are never delegated to the LLM. Security alerts must be explainable, testable and instant. The LLM is used for perception (video) and language (open Q&A).

## Assumptions and tool choices

**Assumptions**
- A fixed property with 7 zones: dock, main gate, parking lot, garage, warehouse, back fence, perimeter road. The warehouse and back fence are restricted after hours.
- Business hours are 07:00 to 19:00, and night is 22:00 to 05:00. Telemetry is simulated per frame.
- Re-ID uses appearance attributes only (colour + make + type, or outfit).
- Simulated data: a hand-written 39-frame day, plus a seeded random generator for scale (up to 20,000 frames).

| Choice | Picked | Why | Alternative considered |
| --- | --- | --- | --- |
| Perception on real video | Gemini 2.5 Flash, native video | Whole clip with temporal context, structured JSON, YouTube links work | CLIP (retrieval only, no actions), BLIP (per-frame captions, no temporal context) |
| Baseline analyzer | Lexical parser | Offline, deterministic, testable | LLM per frame (slow, costly, non-deterministic) |
| Alerts | Rules in Python | Explainable, testable, instant | LLM judgement (hard to audit) |
| Index | SQLite + FTS5 | Zero-ops, SQL by time/object, full text | Vector DB (next, for semantic search) |
| Q&A | Intent router + Gemini fallback | Exact for common questions, reasoning for open ones | Pure LLM (can invent facts) |
| UI + hosting | Streamlit Community Cloud | Python-native, free, deploys from GitHub | React + FastAPI (more work) |

## Context and reasoning across the video

- **Repeat visitors**: the F150 at 17:40 is logged as "entry #2 today", matched to the 08:15 entry. The Civic's 3rd entry raises a MEDIUM alert.
- **Returning suspect**: the black-hoodie person tampered with the lock at 00:02. At 23:45 the agent raises "Previously flagged person is back (first seen 00:01)".
- **Loitering** is measured from dwell time across frames (00:01 to 00:04 = 3 min).
- **Noise control**: one alert per sighting and per-entity cooldowns. The curated day gives 9 alerts across 39 frames, with no daytime false positives.
- **Summary**: "Between 00:00-23:50 the drone indexed 39 frames and tracked 5 vehicles and 5 people (Silver Honda Civic came 3x; Blue Ford F150 came 2x), raising 9 alerts; top concern: person in black hoodie appears to be tampering with main gate lock, 00:02."
- **Follow-up questions**: the router covers objects, counts, time windows, alerts, entity history, telemetry and full text. Gemini handles the rest, grounded on memory capped at 250 lines.

## Testing

24 pytest tests pass in under 0.5 s.

| Area | Example test | Checks |
| --- | --- | --- |
| Logging | `test_truck_logged_correctly` | "Blue Ford F150 spotted at garage, 12:00." |
| Alerts | `test_alert_raised_at_midnight` | Alert at 00:01, main gate |
| Context | `test_returning_suspect_uses_context` | Cites "first seen 00:01" |
| Precision | `test_no_alert_for_normal_daytime_traffic` | No security alerts 08:00 to 18:00 |
| Noise | `test_cooldown_prevents_alert_spam` | No duplicates per rule and entity |
| Index | `test_index_query_by_time/_by_object/_full_text` | Exact frame ids |
| Q&A | `test_qa_show_truck_events`, `test_qa_count` | 8 truck events; F150 entered 2x |
| Emergency | `test_custom_emergency_scenario` | Climb + 15% battery give intrusion + low battery |
| Real video | `test_vlm_output_flows_through_pipeline` | VLM JSON reaches tracker, rules and index |
| Scale | `test_scale_random_day` | 2,000 frames; bounded entities |

- **Dynamic inputs**: the "Custom frames" feed re-runs the agent on any `HH:MM | zone | description | battery=NN | alt=NN` lines.
- **Scale**: 20,000 frames in 1.85 s (0.09 ms/frame), 36 entities, 2,031 alerts.
- **Real video**: the first Gemini prompt also described interviews. A tightened prompt cut frames from 55 to 31 and alerts from 8 to 4.

## Results

| Time | Severity | Alert | Recommendation |
| --- | --- | --- | --- |
| 00:01 | HIGH | Person in black hoodie at main gate at night | Track, escalate if approaching |
| 00:02 | CRITICAL | Tampering with main gate lock | Dispatch security, save clip |
| 00:04 | HIGH | Loitering at main gate since 00:01 (3 min) | Spotlight + speaker, notify guard |
| 02:30 | CRITICAL | Intrusion: person climbing back fence | Call police, siren |
| 18:15 | MEDIUM | Silver Honda Civic entered 3 times | Check plate vs visitor list |
| 18:20 | WARNING | Battery low (19%) | Return to dock |
| 20:30 | MEDIUM | Motorcycle stopped near perimeter after hours | Zoom on plate |
| 20:30 | WARNING | Altitude 135 m outside 20-120 m | Check ceiling/geofence |
| 23:45 | HIGH | Previously flagged person is back | Treat as reconnaissance |

- **Real video AI summary**: "A security drone spots and illuminates a trespasser by a campfire on the property's riverbank, guiding ground officers to the suspect." 31 frames indexed, 4 alerts.
- **Grounded LLM answer**: "Should I be worried about the person in the black hoodie?" got the reply "Yes... tamper with the main gate lock at 00:02 (frame 3)... returned at 23:45 (frame 37)... Recommendation: dispatch security."

## Scalability

Perception is the expensive part: the pipeline takes 0.09 ms per frame, while a VLM call takes seconds.

| Concern | Prototype | At fleet scale |
| --- | --- | --- |
| Ingest | Python generator | MQTT/Kafka per drone, timestamp sync |
| Perception | Gemini per clip | 1 fps or motion sampling; edge YOLO gates VLM calls; GPU workers |
| Memory | In-process tracker | Redis per site; plate OCR + embeddings for re-ID |
| Index | SQLite + FTS5 | Postgres/Timescale + pgvector (CLIP), object storage for frames |
| LLM context | Bounded memory dump | Hierarchical summaries (minute, hour, day) + retrieval |
| Alerts | In-process rules | Stream processor, per-site configs, push to app/SMS/drone |

## AI tool usage

> REWRITE IN YOUR OWN WORDS. Graders weigh this heavily.

- **First prompt**: [paste it, plus what you worked out before prompting]
- **Decisions I made**: Python + Streamlit (real tests, free hosting); Gemini for video; [video choice and why]
- **What AI generated**: spec draft, simulator, analyzer, tracker, rules, index, Q&A router, dashboard, tests, Gemini integration (Claude Code). Gemini 2.5 Flash runs inside the product.
- **Where I corrected it**: [e.g. tightened the Gemini prompt after it described interview shots]
- **How I checked it**: 24 tests, dashboard screenshots, a 20k-frame scale run, a grounded Q&A spot-check
- **New to me**: [e.g. FTS5, VLM structured output, Streamlit deploy]

## Limitations and next steps

1. Re-ID: text attributes can merge two people in similar clothes. Next: plate OCR plus CLIP embeddings in pgvector.
2. Zones on real video are guessed from pixels. Next: derive them from drone GPS and camera pose.
3. Batch clip analysis. Next: a streaming loop that calls the VLM only on motion or new objects.
4. Semantic search: "frames like this" via CLIP.
5. Operator feedback on alerts to tune per-site thresholds.
6. Actions: drone spotlight, speaker, follow; SMS or app push.

## Video walkthrough script (5 min). Delete before exporting the PDF

| Time | Show | Say |
| --- | --- | --- |
| 0:00–0:20 | Header + summary | What it does for an owner; summary comes from memory |
| 0:20–1:10 | Alerts + event log | Midnight incident: night, tampering, loitering; recommendations |
| 1:10–1:50 | Frame replay at 00:02, then 23:45 | Telemetry + map; agent remembers the suspect |
| 1:50–2:20 | Index search (truck, "lock") | Query by time/object/zone/text |
| 2:20–2:55 | Ask the agent | Router vs Gemini grounded answers |
| 2:55–3:35 | Real video feed | AI summary, VLM frames, same rules on real footage |
| 3:35–4:00 | Custom frames + Random 20k | Live emergency; 0.09 ms/frame; scale plan |
| 4:00–5:00 | IDE/terminal, first prompt | Your process, corrections, testing |
