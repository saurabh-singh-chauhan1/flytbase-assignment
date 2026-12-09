# Drone Security Analyst Agent – Report

**Saurabh Singh** · Live app: https://flytbase-assignment-a5j6fczznjjsxsjidtoupb.streamlit.app/

*If the app shows a "gone to sleep" screen, click the wake-up button. It is back in about 30 seconds.*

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

## Problems and how I handled them

| Problem | Why it is hard | What I did |
| --- | --- | --- |
| No real drone or dataset | Simulated data still has to tell a believable story | A hand-written 39-frame day with real incidents, a seeded generator for scale, a custom-frame input for live tests, and one real clip through Gemini |
| "Person loitering at main gate, 00:01" | One frame cannot show loitering, because loitering is about time | Dwell time across consecutive sightings in the same zone (at least 3 min). The 00:01 frame raises "person at night", and loitering fires at 00:04 "since 00:01" |
| One intruder across 5 frames gives 5 alerts | Alert fatigue makes operators ignore alerts | Per-entity cooldowns plus "most severe rule wins". Measured in Experiment C |
| Single-frame rules miss repeat visitors | Needs memory across the whole video | The entity tracker re-identifies by signature and keeps visits, dwell and a "flagged" status |
| Real video is noisy | A promo clip has interviews, B-roll and daytime shots | Prompt iteration (Experiment A) and a self-consistency check (Experiment B) |
| LLM answers can invent facts | A security log must be exact | The router answers from SQL and memory first. Gemini gets only open questions, grounded on a bounded memory dump |
| Gemini free tier returns HTTP 503 under load | The demo must not break | Retry with backoff, then fall back to lighter models. Without a key, the app uses cached output |

## Context and reasoning across the video

- **Repeat visitors**: the F150 at 17:40 is logged as "entry #2 today", matched to the 08:15 entry. The Civic's 3rd entry raises a MEDIUM alert.
- **Returning suspect**: the black-hoodie person tampered with the lock at 00:02. At 23:45 the agent raises "Previously flagged person is back (first seen 00:01)".
- **Loitering** is measured from dwell time across frames (00:01 to 00:04 = 3 min).
- **Noise control**: one alert per sighting and per-entity cooldowns. The curated day gives 9 alerts across 39 frames, with no daytime false positives (see Experiment C).
- **Summary**: "Between 00:00-23:50 the drone indexed 39 frames and tracked 11 unique objects (5 people, 5 vehicles, 1 animal; repeat visits: Silver Honda Civic 3x, Blue Ford F150 2x), raising 9 alerts; top concern: person in black hoodie appears to be tampering with main gate lock, 00:02." It is built from the same memory as the dashboard, so its counts match the "Unique objects" metric.
- **Follow-up questions**: the router covers objects, counts, time windows ("at 00:01", "between 20:00 and 21:00", "after 10 pm", "before 00:05"), alerts, entity history, telemetry and full text. A specific object in the question ("the person in the black hoodie") takes priority over a generic word ("person"). Gemini handles the rest, grounded on memory capped at 250 lines.

## Testing

27 pytest tests pass in under 1 s.

| Area | Example test | Checks |
| --- | --- | --- |
| Logging | `test_truck_logged_correctly` | "Blue Ford F150 spotted at garage, 12:00." |
| Alerts | `test_alert_raised_at_midnight` | Alert at 00:01, main gate |
| Context | `test_returning_suspect_uses_context` | Cites "first seen 00:01" |
| Precision | `test_no_alert_for_normal_daytime_traffic` | No security alerts 08:00 to 18:00 |
| Noise | `test_cooldown_prevents_alert_spam` | No duplicates per rule and entity |
| Index | `test_index_query_by_time/_by_object/_full_text` | Exact frame ids |
| Q&A | `test_qa_show_truck_events`, `test_qa_count` | 8 truck events; F150 entered 2x |
| Q&A time | `test_qa_after_and_before_time` | "after 10 pm" returns only 22:00 onwards, including the 23:45 suspect |
| Q&A entity | `test_qa_specific_person_beats_generic_word` | "the person in the black hoodie" returns only that person; "blue vehicle" returns the F150, not the person in blue uniform |
| Emergency | `test_custom_emergency_scenario` | Climb + 15% battery give intrusion + low battery |
| Real video | `test_vlm_output_flows_through_pipeline` | VLM JSON reaches tracker, rules and index |
| VLM check | `test_vlm_consistency_check_fixes_self_contradiction` | "Train passing" + action "stopped" gives no after-hours alert; the person is untouched |
| Scale | `test_scale_random_day` | 2,000 frames; bounded entities |

- **Dynamic inputs**: the "Custom frames" feed re-runs the agent on any `HH:MM | zone | description | battery=NN | alt=NN` lines.
- **Scale**: 20,000 frames in about 3.2 s on a laptop (0.16 ms/frame, median of 3 runs), with 36 entities and 1,917 alerts. Re-identification keeps the entity count flat as frames grow.
- **Regression check**: before changing the Q&A router I compared its answers on six existing questions before and after the change. That caught one regression ("show the blue vehicle" started returning the person in blue uniform), which was fixed and is now a test.

## Experiments: what I tried and measured

Scripts for B and C are in `experiments/`. They run offline on cached data and print the tables below.

**A. Gemini prompt iteration (real video).** The first prompt also described interview shots and B-roll from the promo clip. I tightened it to keep only aerial shots and to describe a returning subject with the same words, so re-ID can match them. Frames went from 55 to 31 and alerts from 8 to 4. Some B-roll still gets through: 3 of 31 frames are explicitly daytime shots. None of them raises an alert.

**B. Catching the VLM contradicting itself.** One of those 4 alerts was a false positive. Gemini described a freight train as "passing through the main gate crossing" but set its structured `action` to "stopped", so the after-hours vehicle rule fired. The root cause was the response schema: its `action` enum had no word for "moving through the scene", so the model had to pick a static one. I made two fixes:
1. I added `passing` to the schema enum, for future Gemini runs.
2. A consistency check in the VLM analyzer: if the action is static but the description says the same object is moving, it uses `passing`. This also repairs output that is already cached.

| Consistency check | Alerts on the real clip | Objects changed |
| --- | --- | --- |
| off | 4 | - |
| on | 3 | 2 of 13 (both train frames) |

Only the false "Train stopped near main gate after hours" alert disappears. The three person alerts stay.

**C. Which noise control matters?** I switched off each control in turn.

| Variant | Curated day: alerts (repeats) | 20,000-frame day: alerts | Distinct incidents (20k) |
| --- | --- | --- | --- |
| Full (cooldown + severity gate) | 9 (0) | 1,917 | 80 |
| No cooldown | 12 (2) | 4,116 | 80 |
| No severity gate | 9 (0) | 2,008 | 80 |
| Neither | 12 (2) | 4,355 | 80 |

- The cooldown does almost all the work: it halves alerts on the large day (4,116 to 1,917) and loses no incident.
- The severity gate adds only about 5%, and nothing on the curated day.
- Every variant kept all 9 curated-day incidents and raised no daytime security alert.
- Even with both controls, the 20k day still produces 1,917 alerts for only 80 distinct incidents. An operator should see incidents, not alerts, so grouping alerts into incidents is the next step.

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

- **Real video AI summary**: "A security drone spots and illuminates a trespasser by a campfire on the property's riverbank, guiding ground officers to the suspect." 31 frames indexed, 3 alerts.

**Real video: Gemini frame descriptions and the agent's output.** The clip is mapped to a wall-clock start of 23:58.

| Clip time | Gemini description | Structured object | Agent output |
| --- | --- | --- | --- |
| 00:04 | "Aerial shot of person in white shirt standing near campfire on riverbank at night." | person, white shirt, standing | HIGH: person at perimeter road at night. Track with camera, escalate if approaching |
| 00:21 | "Drone spotlight illuminating person in white shirt standing by the campfire." | person, white shirt, standing | Same entity, already flagged by the first alert, so no repeat alert |
| 01:00 | "Freight train passing through the main gate crossing area." | train, **stopped** | Corrected to `passing`, so no alert (Experiment B) |
| 01:15 | "Low angle view of person in grey shirt near warehouse building looking up at drone." | person, grey shirt, standing | CRITICAL: intrusion in restricted area. Call police, sound siren |
| 01:23 | "Thermal aerial view showing green illumination on riverbank around person." | none returned | Text fallback finds a generic "person": a second entity and a second night alert for the same man (a re-ID limit) |
- **Grounded LLM answer**: "Should I be worried about the person in the black hoodie?" got the reply "Yes... tamper with the main gate lock at 00:02 (frame 3)... returned at 23:45 (frame 37)... Recommendation: dispatch security."

## Scalability

Perception is the expensive part: the pipeline takes about 0.16 ms per frame, while a VLM call takes seconds.

| Concern | Prototype | At fleet scale |
| --- | --- | --- |
| Ingest | Python generator | MQTT/Kafka per drone, timestamp sync |
| Perception | Gemini per clip | 1 fps or motion sampling; edge YOLO gates VLM calls; GPU workers |
| Memory | In-process tracker | Redis per site; plate OCR + embeddings for re-ID |
| Index | SQLite + FTS5 | Postgres/Timescale + pgvector (CLIP), object storage for frames |
| LLM context | Bounded memory dump | Hierarchical summaries (minute, hour, day) + retrieval |
| Alerts | In-process rules | Stream processor, per-site configs, push to app/SMS/drone |

## AI tool usage

**Tools.** I used Claude Code in two sessions:
- a claude.ai Code session for the build, the Gemini integration and the first report draft
- Claude Code in VS Code for verification, fixes, experiments and this report

It wrote most of the code and documents: spec draft, simulator, analyzer, tracker, rules, index, Q&A router, dashboard, tests, Gemini integration and experiment scripts. Gemini 2.5 Flash runs inside the product, for video perception and open Q&A.

**Before the first prompt.** ⟦FILL: what you worked out yourself before prompting: how you read the brief, what you decided the hard parts were, any sketch or plan.⟧

**First prompt.** ⟦FILL: paste it word for word from the claude.ai session.⟧

**How I directed the work.** I worked in small steps and asked for a summary or a check before any change.
1. I had Claude read the project docs and summarise the state back to me before it changed anything. It asked before every push, because a push redeploys the live app.
2. I had every number in the report regenerated from the code instead of copied from the draft. Three were stale:
   - alerts on the 20k day were 1,917, not 2,031
   - pipeline time was 0.16 ms/frame on my laptop, not 0.09
   - the summary said "5 vehicles and 5 people" while the dashboard showed 11 unique objects

   I decided the summary had to match the dashboard, so it was fixed in code, not just in the report.
3. I had the build audited against the brief, line by line. The audit found two gaps a grader could hit:
   - "after/before" time questions returned nothing
   - "Should I be worried about the person in the black hoodie?" only worked through Gemini

   Both are fixed and tested.
4. Claude proposed two offline experiments, and I chose to run both (B and C). ⟦FILL (optional): why you wanted them.⟧

**Where the AI was wrong, and how it was caught.**
- *Gemini* labelled a passing train "stopped", which raised a false after-hours alert. It was spotted while checking the report's numbers, and the root cause turned out to be the schema, which had no "passing" action (Experiment B).
- *Gemini*'s first video prompt also described interview shots. ⟦CONFIRM: did you spot this yourself?⟧ The prompt was tightened (Experiment A).
- *Claude* introduced a regression in the Q&A router: "show the blue vehicle" returned the person in blue uniform. A before/after comparison on existing questions caught it, and it is now a test.
- *Claude* drafted two wrong claims for this report:
  - "5 of 31 daytime frames" (it is 3)
  - "no repeat alert because of the cooldown" (it is because the person was already flagged)

  Both were checked against the data and fixed before export.

**How I checked it.**
- 27 tests
- a headless run of every dashboard feed and tab after each change
- report numbers regenerated from code
- experiment scripts anyone can re-run
- ⟦CONFIRM: the live app clicked through in an incognito window⟧

**New to me.** ⟦FILL: which tools were new to you (e.g. SQLite FTS5, VLM structured output, Streamlit deploy) and how you learned them.⟧

## Limitations and next steps

1. Alerts vs incidents: 1,917 alerts collapse to 80 incidents on the 20k-frame day. Next: group alerts into incidents in the dashboard.
2. Re-ID: text attributes can merge two people in similar clothes, and a detection with no attributes becomes a new entity (the thermal frame above). Next: plate OCR plus CLIP embeddings in pgvector.
3. Zones on real video are guessed from pixels. Next: derive them from drone GPS and camera pose.
4. Batch clip analysis. Next: a streaming loop that calls the VLM only on motion or new objects, and re-caching the demo clip with the fixed schema.
5. Semantic search: "frames like this" via CLIP.
6. Operator feedback on alerts to tune per-site thresholds.
7. Actions: drone spotlight, speaker, follow; SMS or app push.
