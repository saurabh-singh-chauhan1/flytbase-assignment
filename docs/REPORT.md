# Drone Security Analyst Agent – Report

**Saurabh Singh** · Live app: https://flytbase-assignment-a5j6fczznjjsxsjidtoupb.streamlit.app/

*If the app shows a "gone to sleep" screen, click the wake-up button. It is back in about 30 seconds.*

> **At a glance.** A drone security agent that turns telemetry and video frames (simulated text, or real footage through Gemini) into logged events, rule-based alerts grouped into incidents, a frame-by-frame SQLite index and grounded Q&A. Site door and motion sensors are checked against what the drone sees.
> - **Curated day:** 39 frames, 11 objects tracked, 9 alerts in 7 incidents from the drone, no daytime false positives. With the site sensors on (the default), 8 sensor trips add 3 alerts, including a confirmed break-in: 12 alerts in 9 incidents. **Real clip:** 31 Gemini frames and 2 alerts, down from 4 after two fixes that the experiments found.
> - **Tried and measured:** prompt iteration, a VLM self-consistency check, a noise-control ablation, text parser vs Gemini, and short-range re-ID. 50 tests; 20,000 frames in about 3 s.

## Feature spec

The agent replaces a guard watching screens. It turns a docked drone's video and telemetry into a searchable record of the day, and alerts only when something needs a human.

**Value to a property owner:** 24/7 coverage without a monitoring desk; answers like "when did the blue F150 come in?" in seconds instead of scrubbing footage; few, high-signal alerts with context (repeat visitor, time of day, restricted zone) and a recommended action.

**Key requirements**
1. **Real-time alerting.** Rules run on every frame and fire on the frame where the condition becomes true, deduplicated per object and rule, with a severity and a recommendation.
2. **Frame-by-frame index.** Every frame is stored with timestamp, telemetry and objects, queryable by time, object, colour, zone or free text.
3. **Context across the whole video.** The agent knows when an object is one it saw earlier, and uses that in alerts, the summary and follow-up Q&A.

## Approach and architecture

Every frame passes through one layered pipeline. Text frames and real video share it; only the perception layer changes.

- **Perception.** A lexical parser reads text frames (offline, deterministic). Gemini 2.5 Flash watches real video and returns objects, attributes and actions through a JSON schema. Both return the same `Detection`.
- **Fusion.** Each frame joins its telemetry: drone ID, time, zone, altitude, battery.
- **Entity tracking.** Re-ID by signature (e.g. `vehicle:blue:Ford:F150:truck`), with entries, visits, dwell per zone, and a flag after any HIGH or CRITICAL alert. A detection with no attributes ("person") joins a same-kind object seen in that zone within 2 minutes, only if exactly one fits. Identical objects in one frame stay separate.
- **Event engine.** Ordered, deterministic rules with per-entity cooldowns; the most severe rule wins per sighting. Alerts about one subject under 45 minutes apart form one incident, linked to the subject's earlier incident. Each alert carries simulated drone actions; thresholds come from a per-site config. Uniformed police and security are logged but raise no night or loitering alert; intrusion and tampering still fire, since a uniform can be faked.
- **Sensor fusion.** A door contact or motion detector trip is checked against the drone's view of the same zone within 2 minutes, before or after. Door plus a person in view after hours: CRITICAL "break-in confirmed". Trip with no drone view: the drone is sent to look. Motion sensor tripping with nothing in view: flagged for maintenance after the 3rd time. Business hours: logged only.
- **Memory + index.** SQLite tables `frames`, `detections`, `events`, `alerts`, `sensor_events`, with FTS5 full-text search.
- **Agentic reasoning.** An intent router answers common questions from SQL and memory; open questions go to Gemini, grounded in memory.
- **Detector (offline).** YOLO11s + ByteTrack runs once per demo clip (`tools/yolo_boxes.py`); the dashboard draws the boxes over the video in step with playback. The agent still reasons on Gemini's frames.
- **Next (dashed):** YOLO in the loop, gating the VLM, and vector search over frames.

![Architecture](architecture.png)

Key decision: rules stay deterministic code, never delegated to the LLM, because alerts must be explainable, testable and instant. The LLM does perception (video) and language (open Q&A).

## Assumptions and tool choices

- A fixed property with 7 zones (dock, main gate, parking lot, garage, warehouse, back fence, perimeter road); warehouse and back fence are restricted after hours. Business hours 07:00–19:00, night 22:00–05:00.
- Telemetry is simulated per frame. Data: a hand-written 39-frame day, plus a seeded generator for scale (up to 20,000 frames).
- Re-ID uses appearance (colour + make + type, or outfit); a detection without it is matched by zone and time only.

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
| No real drone or dataset | Simulated data still has to tell a believable story | A hand-written 39-frame day, a seeded generator for scale, a custom-frame input, and one real clip through Gemini |
| "Person loitering at main gate, 00:01" | Loitering is about time; one frame cannot show it | Dwell time across sightings in one zone (≥ 3 min): 00:01 raises "person at night", 00:04 raises loitering "since 00:01" |
| LLM answers can invent facts | A security log must be exact | SQL and memory answer first; Gemini gets only open questions, grounded on a bounded memory dump |
| Gemini free tier returns HTTP 503 under load | The demo must not break | Retry with backoff, then lighter models; without a key, cached output |

## Context and reasoning across the video

- **Repeat visitors:** the F150 at 17:40 is "entry #2 today", matched to 08:15. The Civic's 3rd entry raises a MEDIUM alert.
- **Returning suspect:** the black-hoodie person tampered with the lock at 00:02; at 23:45 the agent raises "Previously flagged person is back (first seen 00:01)".
- **Noise control:** one alert per sighting, per-entity cooldowns, and incidents: 9 alerts in 7 incidents, no daytime false positives (Experiment C). Tampering, loitering and night alerts form one CRITICAL incident; the 23:45 return is a new incident linked to it.
- **Sensors + drone:** of the curated day's 8 trips, 4 are confirmed by the drone, 2 had no drone nearby (the drone is sent to look), 1 shows only a parked car, and 1 is the dog. The warehouse door opening while the drone sees the grey-jacket intruder becomes "Break-in confirmed", in the same incident as his fence climb. Motion the drone confirms adds no alert, since the drone's own rules already alert on the person.
- **Summary (sensors off):** "Between 00:00-23:50 the drone indexed 39 frames and tracked 11 unique objects (5 people, 5 vehicles, 1 animal; repeat visits: Silver Honda Civic 3x, Blue Ford F150 2x), raising 9 alerts in 7 incidents; top concern: person in black hoodie appears to be tampering with main gate lock, 00:02." Built from the same memory as the dashboard, so the counts match.
- **Follow-up questions:** the router covers objects, counts, incidents, time windows ("at 00:01", "between 20:00 and 21:00", "after 10 pm"), alerts, entity history, telemetry and full text. A specific object ("the person in the black hoodie") beats a generic word ("person"). Gemini handles the rest, on memory capped at 250 lines.

## Testing

50 pytest tests pass in under 2 s.

| Area | Test | Checks |
| --- | --- | --- |
| Logging (brief example) | `test_truck_logged_correctly` | "Blue Ford F150 spotted at garage, 12:00." |
| Alerts (brief example) | `test_alert_raised_at_midnight` | Alert at 00:01, main gate |
| Context | `test_returning_suspect_uses_context` | The 23:45 alert cites "first seen 00:01" |
| Precision | `test_no_alert_for_normal_daytime_traffic` | No security alerts from 08:00 to 18:00 |
| Incidents | `test_incidents_group_alerts_per_subject` | 9 alerts give 7 incidents; the grouping gap exceeds the cooldown |
| VLM check | `test_vlm_consistency_check_fixes_self_contradiction` | "Train passing" + action "stopped" gives no false alert |
| Sensor fusion | `test_door_plus_person_in_view_is_a_confirmed_break_in` | Door + intruder in view: CRITICAL, same incident as the fence climb |

The other 43 cover uniformed police and security (logged, but no night or loitering alert; climbing is still an intrusion), the video player (YOLO boxes embedded safely; stored boxes well-formed), site sensors (a trip waits 2 minutes for the drone; a sensor tripping with nothing in view is flagged; business hours only log; sensors off leave every result unchanged), the analyzer (including tampering wording such as "touching gate lock"), custom frames typed in any order, Gemini output from a second clip (the patrol drone is not an object; "Peugeot", "car" and "hatchback" seconds apart are one car, but never a guess between two), look-alikes and ambiguous matches, two drones (one intruder, one incident; battery per drone), drone actions, site thresholds, index queries, Q&A time windows and entity priority, cooldowns, an emergency (fence climb at 15% battery), short-range re-ID, the VLM pipeline and a 2,000-frame run.

- **Dynamic inputs:** the "Custom frames" feed re-runs the agent on any `HH:MM | zone | description | battery=NN | alt=NN | drone=drone-2` lines, starting from six ready-made scenarios (night intruder, door and motion sensors, vehicle casing the property, two-drone handover, low battery mid-chase, a quiet working day). A line like `23:05 | warehouse | sensor: side door opened` is a sensor trip. On real video (by default a Skydio X10 clip), the clip plays with YOLO boxes beside what the agent saw at that moment; the experiments below use a patrol-officer clip.
- **Scale:** 20,000 frames in about 3.2 s on a laptop (0.16 ms/frame, median of 3), with 36 entities, 1,917 alerts, 334 incidents. Re-ID keeps the entity count flat as frames grow.
- **Regression checks:** every behaviour change was diffed against the previous output. This caught "show the blue vehicle" returning the person in blue uniform (now a test), and a plural rule that turned background trucks into a tracked entity (fixed before commit).

## Experiments: what I tried and measured

Scripts for B, C and D are in `experiments/`; they run offline on cached data.

**A. Gemini prompt iteration.** The first prompt also described interview shots and B-roll. I kept only aerial shots and asked for consistent wording for a returning subject, so re-ID can match. Frames went from 55 to 31, alerts from 8 to 4. 3 of 31 frames are still daytime B-roll; none raises an alert.

**B. The VLM contradicting itself.** Gemini described a freight train as "passing through the main gate crossing" but set `action` to "stopped", so the after-hours vehicle rule fired. Root cause: the schema's `action` enum had no word for moving through the scene. Fixes: `passing` added to the enum, and a consistency check that uses `passing` when the action is static but the description says the object moves (this also repairs cached output). It changes 2 of 13 objects, both trains.

| Consistency check | Short-range re-ID (E) | Alerts on the real clip | Unique objects |
| --- | --- | --- | --- |
| off | off | 4 | 5 |
| on | off | 3 | 5 |
| off | on | 3 | 4 |
| on | on (current) | **2** | 4 |

Each fix removes exactly one false alert (the stopped train; a duplicate night alert for the same man). The two real alerts stay: person at night on the perimeter road, and the warehouse intrusion.

**C. Which noise control matters?** Each control switched off in turn.

| Variant | Curated: alerts (repeats) | 20k: alerts | 20k: incidents | 20k: (rule, object) pairs |
| --- | --- | --- | --- | --- |
| Full (cooldown + severity gate) | 9 (0) | 1,917 | 334 | 80 |
| No cooldown | 12 (2) | 4,116 | 304 | 80 |
| No severity gate | 9 (0) | 2,008 | 336 | 80 |
| Neither | 12 (2) | 4,355 | 304 | 80 |

- The cooldown does almost all the work: it halves alerts (4,116 to 1,917) and loses no (rule, object) pair. The severity gate adds about 5%. No variant raised a daytime security alert.
- 1,917 alerts is still too many for an operator; incidents bring it to 334 (83% fewer). The dashboard shows incidents first.
- It also caught a bug: with a 30-minute incident gap equal to the cooldown, switching the cooldown *off* gave *fewer* incidents (559 vs 672), because re-fires landed just past the gap. The gap is now 45 minutes, enforced by a test.

**D. Is the cheap text parser good enough?** When Gemini returns no objects, the agent parses Gemini's description instead. I compared the parser with Gemini's objects on all 31 frames.

| Measure | First parser | After adding missing words |
| --- | --- | --- |
| Frames with Gemini objects: same categories | 11 of 13 | 13 of 13 |
| Matched people: same outfit | 11 of 11 | 11 of 11 |
| Matched people: same action | 7 of 11 | 8 of 11 |
| Gemini returned nothing, parser found an object | 2 of 18 | 2 of 18 |

The parser is reliable for *who* (outfits drive re-ID) and weaker on *what is happening*. It first missed both trains and "moving". I added only general words ("train", "bus", "passing", "crossing", "driving", "moving"; plurals only with a number). The right column uses the same clip, so it is not an independent test.

**E. Short-range re-ID.** A thermal frame said only "…around person", which became a second entity and a second night alert for the man in the white shirt, seen 38 s earlier in the same zone. Now an attribute-less detection joins the latest same-kind object in that zone within 2 minutes, and the log says so: *"Person in white shirt spotted at perimeter road ("person" matched to E1 by zone and time)."* Real clip: objects 5 → 4, alerts 3 → 2. The other feeds are unchanged.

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

**Real video** (clip mapped to a 23:58 start). AI summary: "A security drone spots and illuminates a trespasser by a campfire on the property's riverbank, guiding ground officers to the suspect." 31 frames, 2 alerts, 2 incidents.

| Clip time | Gemini description | Structured object | Agent output |
| --- | --- | --- | --- |
| 00:04 | "Aerial shot of person in white shirt standing near campfire on riverbank at night." | person, white shirt, standing | HIGH: person at perimeter road at night |
| 00:21 | "Drone spotlight illuminating person in white shirt standing by the campfire." | person, white shirt, standing | Same entity, already flagged: no repeat alert |
| 01:00 | "Freight train passing through the main gate crossing area." | train, **stopped** | Corrected to `passing`: no alert (B) |
| 01:15 | "Low angle view of person in grey shirt near warehouse building looking up at drone." | person, grey shirt, standing | CRITICAL: intrusion in restricted area |
| 01:23 | "Thermal aerial view showing green illumination on riverbank around person." | none returned | Generic "person" joined to the white-shirt man: no second alert (E) |

**Grounded answers.** On the curated day, "Should I be worried about the person in the black hoodie?" got "Yes... tamper with the main gate lock at 00:02 (frame 3)... returned at 23:45 (frame 37)... Recommendation: dispatch security." On the real clip, with no such person, it said the memory has no person in a black hoodie, listed the two people it does track, and pointed to the warehouse intrusion. It did not invent anyone.

## Scalability

Perception is the expensive part: the pipeline takes 0.16 ms per frame, a VLM call takes seconds.

| Concern | Prototype | At fleet scale |
| --- | --- | --- |
| Ingest | Python generator | MQTT/Kafka per drone, timestamp sync |
| Perception | Gemini per clip | 1 fps or motion sampling; edge YOLO gates VLM calls; GPU workers |
| Memory | In-process tracker | Redis per site; plate OCR + embeddings for re-ID |
| Index | SQLite + FTS5 | Postgres/Timescale + pgvector (CLIP), object storage for frames |
| LLM context | Bounded memory dump | Hierarchical summaries (minute, hour, day) + retrieval |
| Alerts | In-process rules, grouped into incidents | Stream processor, per-site configs, incidents pushed to app/SMS/drone |

Alerts never wait for an LLM: rules run on detector output, and the LLM answers questions and writes summaries beside the pipeline.

## AI tool usage

**Tools used:** I primarily used Claude for development, debugging, code verification, experimentation, and report preparation. I also integrated Gemini 2.5 Flash into the application for video understanding and open-ended question answering.

**How I used Claude:** I treated Claude as a technical development assistant throughout the project. I initially used it to explore possible architectures, compare model and tool choices, and identify the key engineering challenges. During implementation, I used it to develop individual components, integrate the Gemini API, debug issues, improve entity tracking and alert logic, and generate test cases.

I did not simply accept the generated outputs. I reviewed the implementation, ran tests, compared results before and after changes, and asked Claude to investigate inconsistencies.

**How I used Gemini:** Gemini 2.5 Flash serves as the application's Vision-Language Model for analysing real video and extracting structured information about objects, attributes, and activities. It also handles open-ended questions grounded in the agent's stored memory.

**My approach:** I used AI assistance iteratively, making architectural and implementation decisions while validating the generated code and outputs. The objective was not just to build a working prototype, but to understand its behaviour, identify limitations, and improve its reliability through testing and experimentation.

**Before the first prompt.** I broke the brief into four hard parts: video understanding (people, vehicles, attributes, actions); telemetry fusion (time, position, altitude, battery); persistent context (recognising an object seen before, answering about history); and alerting without flooding the operator. From that I planned separate modules (analysis, tracking, rules, index, orchestration) and a Streamlit dashboard: a working end-to-end pipeline first, then reliability through tests and experiments.

**First prompt.**

> I have received an assignment to build an Agentic AI-based Drone Security Analyst Agent. Before starting the implementation, I want to understand the problem in depth.
>
> Let's first break down the assignment requirements, identify the major technical challenges, and explore possible approaches to solving them. Evaluate different models, tools, and architectural choices, highlighting their advantages, limitations, and trade-offs.

**How I directed the work.** Small steps, with a summary or a check before any change.
1. Claude summarised the project state before changing anything, and asked before every push, because a push redeploys the live app.
2. Every report number was regenerated from code. Three were stale (alerts on the 20k day 1,917 not 2,031; 0.16 ms/frame not 0.09; a summary of "5 vehicles and 5 people" against 11 objects on the dashboard). I had the summary fixed in code, not just in the report.
3. An audit against the brief, line by line, found two gaps: "after/before" time questions returned nothing, and the black-hoodie question worked only through Gemini. Both fixed and tested.
4. Claude proposed two offline experiments; I chose to run both (B, C).
5. I asked for the listed limitations to be addressed and for Experiment D. Incidents and short-range re-ID were built; GPS zones, CLIP and a streaming VLM were left as next steps, with reasons.
6. On the last day I asked for the remaining limitations to be fixed. Claude built look-alikes, vocabulary, multi-drone, drone actions and per-site thresholds, with 7 tests, and left what needs pixels or GPS. A diff of every feed showed only Experiment D changed. I then had the report tightened from 9 pages to 7.
7. I tested the live app myself with my own frames and a second YouTube clip. That found a missed tampering phrase, frames typed out of order, Gemini listing the patrol drone as a vehicle, and one car named three ways in seconds. Each was fixed with a test, and a diff showed every other feed unchanged. I then asked for a brighter UI, frame playback, the video playing in sync with the agent's detections, door and motion sensors checked against the drone's view, and YOLO boxes over the real clip. A diff showed every feed unchanged with the sensors off.

**Where the AI was wrong, and how it was caught.**
- *Gemini* labelled a passing train "stopped", raising a false after-hours alert. Found while checking report numbers; the root cause was the schema (B). Its first prompt also described interview shots (A).
- *Claude* broke the Q&A router: "show the blue vehicle" returned the person in blue uniform. A before/after comparison caught it; it is now a test.
- *Claude* drafted two wrong report claims ("5 of 31 daytime frames", it is 3; "no repeat alert because of the cooldown", it is because the person was already flagged). Both checked against data and fixed.
- *Claude* set the incident gap equal to the cooldown, splitting ongoing situations. The ablation exposed it (C).
- *Claude*'s first plural rule turned background trucks in the real clip into a tracked "Truck". The diff against the previous output caught it; plurals now need a number.
- *Claude*'s timeline drew one Plotly line per alert, which is quadratic: a 20,000-frame day took over 10 minutes to render. A headless click-through of every input caught it; drawing all lines in one call brought it to 4 s.

**How I checked it.** 50 tests; a headless run of every dashboard feed and tab after each change; a diff of every feed's output before and after; report numbers regenerated from code; re-runnable experiment scripts; and the live app clicked through in an incognito window, compared line by line with a local run.

**New to me.**
- **VLMs with structured output.** Getting Gemini to return objects, attributes and actions as JSON, then validating it and handling inconsistent observations (A, B).
- **SQLite FTS5.** Full-text indexing of frames, so the agent retrieves history instead of relying on the latest input.
- **Entity tracking.** Keeping identities across frames from type, colour, make, clothing, zone and time, and seeing where that breaks when objects disappear and reappear.

## Limitations and next steps

Addressed in the final version, each with a test: **look-alikes** (identical objects in one frame stay separate; an anonymous detection that fits two candidates is not merged); **vocabulary** (Experiment D's missing words); **multi-drone** (`drone_id` on every frame and alert; one intruder seen by two drones is one entity and one incident, with a handover log; battery and altitude alerts per drone); **drone actions and per-site tuning** (simulated commands with each alert; thresholds in a site config, tuned after operators mark false alarms).

Still open:
1. Re-ID across visits is appearance-based: two identical F150s seen at different times merge. Next: ByteTrack within a visit; plate OCR and CLIP in pgvector across visits.
2. Pixel-level perception is offline only: the app holds no pixels (Gemini reads the YouTube link) and the free host has no room for a detector, so YOLO boxes are computed once per clip. ByteTrack IDs switch when the aerial camera moves, so the agent does not count from them yet. Zones on real video come from pixels, not GPS. Next: YOLO + ByteTrack in the loop with Gemini only on new tracks (same `Detection`), camera-motion compensation, CLIP in pgvector, zones from GPS.
3. Actions, sensors and feedback are simulated and per session. Next: a real payload API, sensor feeds over MQTT that re-task the drone to unseen trips, and per-site feedback storage.
