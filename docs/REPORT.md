# Drone Security Analyst Agent – Report

**Saurabh Singh** · Live app: https://flytbase-assignment-a5j6fczznjjsxsjidtoupb.streamlit.app/

*If the app shows a "gone to sleep" screen, click the wake-up button. It is back in about 30 seconds.*

> **At a glance.** A drone security agent that turns telemetry and video frames (simulated text, or real footage through Gemini) into logged events, rule-based alerts grouped into incidents, a frame-by-frame SQLite index and grounded Q&A.
> - **Curated day:** 39 frames, 11 objects tracked, 9 alerts in 7 incidents, no daytime false positives. **Real clip:** 31 Gemini frames and 2 alerts, down from 4 after two fixes that the experiments found.
> - **Tried and measured:** prompt iteration, a VLM self-consistency check, a noise-control ablation, text parser vs Gemini, and short-range re-ID. 36 tests; 20,000 frames in about 3 s.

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

Every frame passes through one layered pipeline. Text frames and real video share it; only the perception layer changes.

![Architecture](architecture.png)

- **Perception.** A lexical parser reads text frames (offline, deterministic). Gemini 2.5 Flash watches real video and returns objects, attributes and actions through a JSON schema. Both return the same `Detection`.
- **Fusion.** Each frame joins its telemetry: drone ID, time, zone, altitude, battery.
- **Entity tracking.** Objects are re-identified by signature (e.g. `vehicle:blue:Ford:F150:truck`), with entries, visits, dwell time per zone, and a flag after any HIGH or CRITICAL alert. A detection with no attributes ("person") joins the object of the same kind seen in that zone within 2 minutes, only if exactly one fits. Identical objects in one frame stay separate.
- **Event engine.** Ordered, deterministic rules with per-entity cooldowns; the most severe rule wins per sighting. Alerts about one subject less than 45 minutes apart form one incident, and a returning suspect's incident links to the earlier one. Each alert carries simulated drone actions, and thresholds come from a per-site config.
- **Memory + index.** SQLite tables `frames`, `detections`, `events` and `alerts`, with FTS5 full-text search.
- **Agentic reasoning.** An intent router answers common questions from SQL and memory. Open questions go to Gemini, grounded in the agent's memory.
- **Next (dashed):** YOLO + ByteTrack in front of the VLM, and vector search over frames.

Key decision: the rules stay deterministic code and are never delegated to the LLM. Security alerts must be explainable, testable and instant. The LLM is used for perception (video) and language (open Q&A).

## Assumptions and tool choices

**Assumptions**
- A fixed property with 7 zones: dock, main gate, parking lot, garage, warehouse, back fence, perimeter road. The warehouse and back fence are restricted after hours.
- Business hours are 07:00 to 19:00, and night is 22:00 to 05:00. Telemetry is simulated per frame.
- Re-ID uses appearance attributes (colour + make + type, or outfit). A detection without them is matched by zone and time only.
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
| LLM answers can invent facts | A security log must be exact | The router answers from SQL and memory first. Gemini gets only open questions, grounded on a bounded memory dump |
| Gemini free tier returns HTTP 503 under load | The demo must not break | Retry with backoff, then fall back to lighter models. Without a key, the app uses cached output |

Alert fatigue, memory across the video, and noisy real footage are covered with measurements in the next sections and in the Experiments.

## Context and reasoning across the video

- **Repeat visitors**: the F150 at 17:40 is logged as "entry #2 today", matched to the 08:15 entry. The Civic's 3rd entry raises a MEDIUM alert.
- **Returning suspect**: the black-hoodie person tampered with the lock at 00:02. At 23:45 the agent raises "Previously flagged person is back (first seen 00:01)".
- **Loitering** is measured from dwell time across frames (00:01 to 00:04 = 3 min).
- **Noise control**: one alert per sighting, per-entity cooldowns, and incidents. The curated day gives 9 alerts in 7 incidents across 39 frames, with no daytime false positives (see Experiment C). The gate tampering, loitering and night alerts form one CRITICAL incident, and the suspect's return at 23:45 is a new incident linked to it.
- **Summary**: "Between 00:00-23:50 the drone indexed 39 frames and tracked 11 unique objects (5 people, 5 vehicles, 1 animal; repeat visits: Silver Honda Civic 3x, Blue Ford F150 2x), raising 9 alerts in 7 incidents; top concern: person in black hoodie appears to be tampering with main gate lock, 00:02." It is built from the same memory as the dashboard, so its counts match the "Unique objects" metric.
- **Follow-up questions**: the router covers objects, counts, incidents, time windows ("at 00:01", "between 20:00 and 21:00", "after 10 pm", "before 00:05"), alerts, entity history, telemetry and full text. A specific object in the question ("the person in the black hoodie") takes priority over a generic word ("person"). Gemini handles the rest, grounded on memory capped at 250 lines.

## Testing

36 pytest tests pass in under 1 s.

| Area | Test | Checks |
| --- | --- | --- |
| Logging (brief example) | `test_truck_logged_correctly` | "Blue Ford F150 spotted at garage, 12:00." |
| Alerts (brief example) | `test_alert_raised_at_midnight` | Alert at 00:01, main gate |
| Context | `test_returning_suspect_uses_context` | The 23:45 alert cites "first seen 00:01" |
| Precision | `test_no_alert_for_normal_daytime_traffic` | No security alerts from 08:00 to 18:00 |
| Incidents | `test_incidents_group_alerts_per_subject` | 9 alerts give 7 incidents; the grouping gap exceeds the cooldown |
| VLM check | `test_vlm_consistency_check_fixes_self_contradiction` | "Train passing" + action "stopped" gives no false alert |

The other 30 tests cover:
- the analyzer, including the words added after Experiment D
- look-alikes, ambiguous matches, and two drones (one intruder, one incident; battery alerts per drone)
- drone actions on alerts, and site thresholds
- index queries by time, object and text
- Q&A: counts, time windows such as "after 10 pm", and a specific person beating a generic word
- cooldowns
- an emergency scenario (fence climb at 15% battery)
- short-range re-ID
- the VLM pipeline
- a 2,000-frame scale run

- **Dynamic inputs**: the "Custom frames" feed re-runs the agent on any `HH:MM | zone | description | battery=NN | alt=NN | drone=drone-2` lines.
- **Scale**: 20,000 frames in about 3.2 s on a laptop (0.16 ms/frame, median of 3 runs), with 36 entities, 1,917 alerts and 334 incidents. Re-identification keeps the entity count flat as frames grow.
- **Regression checks**: every behaviour change was diffed against the previous version's output.
  - On the Q&A router, this caught "show the blue vehicle" returning the person in blue uniform. It was fixed and is now a test.
  - For the re-ID change, all 1,535 log and alert lines were diffed. Only the 3 real-clip lines that should change did change.

## Experiments: what I tried and measured

Scripts for B, C and D are in `experiments/`. They run offline on cached data and print the tables below.

**A. Gemini prompt iteration (real video).** The first prompt also described interview shots and B-roll from the promo clip. I tightened it to keep only aerial shots and to describe a returning subject with the same words, so re-ID can match them. Frames went from 55 to 31 and alerts from 8 to 4. Some B-roll still gets through: 3 of 31 frames are explicitly daytime shots. None of them raises an alert.

**B. Catching the VLM contradicting itself.** One of those 4 alerts was a false positive. Gemini described a freight train as "passing through the main gate crossing" but set its structured `action` to "stopped", so the after-hours vehicle rule fired. The root cause was the response schema: its `action` enum had no word for "moving through the scene", so the model had to pick a static one. I made two fixes:
1. I added `passing` to the schema enum, for future Gemini runs.
2. A consistency check in the VLM analyzer: if the action is static but the description says the same object is moving, it uses `passing`. This also repairs output that is already cached.

The check changes 2 of 13 Gemini objects (both train frames). The table also includes the short-range re-ID from E, because both fixes act on the same clip:

| Consistency check | Short-range re-ID | Alerts on the real clip | Unique objects |
| --- | --- | --- | --- |
| off | off | 4 | 5 |
| on | off | 3 | 5 |
| off | on | 3 | 4 |
| on | on (current) | **2** | 4 |

Each fix removes exactly one false alert: the "train stopped after hours" alert, and a duplicate night alert for the same man. The two real alerts stay: the person at night on the perimeter road, and the intrusion at the warehouse.

**C. Which noise control matters?** I switched off each control in turn.

| Variant | Curated day: alerts (repeats) | 20k day: alerts | 20k day: incidents | 20k day: (rule, object) pairs |
| --- | --- | --- | --- | --- |
| Full (cooldown + severity gate) | 9 (0) | 1,917 | 334 | 80 |
| No cooldown | 12 (2) | 4,116 | 304 | 80 |
| No severity gate | 9 (0) | 2,008 | 336 | 80 |
| Neither | 12 (2) | 4,355 | 304 | 80 |

- The cooldown does almost all the work: it halves alerts on the large day (4,116 to 1,917) and loses no (rule, object) pair.
- The severity gate adds only about 5%, and nothing on the curated day. Every variant kept all 9 curated-day pairs and raised no daytime security alert.
- Even with both controls, 1,917 alerts is too many for an operator. Grouping them into incidents brings it to 334 (83% fewer), and 9 to 7 on the curated day. The dashboard now shows incidents first.
- The ablation also caught a bug in my first grouping. With a 30-minute gap, equal to the rule cooldown, switching the cooldown *off* gave *fewer* incidents (559 vs 672). An ongoing situation that re-fired after its cooldown landed just past the gap and opened a new incident. The gap must exceed the cooldown, so I set it to 45 minutes, the tracker's "same visit" gap. A test now enforces this.

**D. Is the cheap text parser good enough?** When Gemini returns no objects for a frame, the agent falls back to the lexical parser on Gemini's own description. I ran the parser on all 31 cached descriptions and compared it with Gemini's structured objects.

| Measure | First parser | After adding the missing words |
| --- | --- | --- |
| Frames where Gemini returned objects: same object categories | 11 of 13 (85%) | 13 of 13 (100%) |
| Matched people: same outfit | 11 of 11 (100%) | 11 of 11 (100%) |
| Matched people: same action | 7 of 11 (64%) | 8 of 11 (73%) |
| Frames where Gemini returned nothing but the parser found an object | 2 of 18 | 2 of 18 |

- The parser is reliable for *who*: every outfit matched, and outfits drive re-ID.
- It was weak on *what is happening*: in all 4 action misses it found no action, because the text said "moving" or "looking up", or never stated the action.
- It missed objects outside its vocabulary: both train frames.
- I first held back, to avoid tuning the parser to one clip. The final version adds only general words: "train", "bus", "passing", "crossing", "driving", "moving". Plurals count only with a number ("two trucks"). The right column is on the same clip, so it is not an independent test. On the train frames the parser now says "passing" where Gemini said "stopped", and Experiment B shows the parser is right.

**E. Short-range re-identification.** In the real clip, a thermal frame said only "…around person", so the fallback produced an anonymous "Person". That became a second entity and a second night alert for the man in the white shirt, who had been seen 38 seconds earlier in the same zone. Now a detection with no identifying attributes joins the most recent object of the same kind in the same zone within 2 minutes, and the log says so: *"Person in white shirt spotted at perimeter road ("person" matched to E1 by zone and time)."* On the real clip, objects go from 5 to 4 and alerts from 3 to 2. The curated, random and custom feeds are unchanged.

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

- **Real video AI summary**: "A security drone spots and illuminates a trespasser by a campfire on the property's riverbank, guiding ground officers to the suspect." 31 frames indexed, 2 alerts, 2 incidents.

**Real video: Gemini frame descriptions and the agent's output.** The clip is mapped to a wall-clock start of 23:58.

| Clip time | Gemini description | Structured object | Agent output |
| --- | --- | --- | --- |
| 00:04 | "Aerial shot of person in white shirt standing near campfire on riverbank at night." | person, white shirt, standing | HIGH: person at perimeter road at night. Track with camera, escalate if approaching |
| 00:21 | "Drone spotlight illuminating person in white shirt standing by the campfire." | person, white shirt, standing | Same entity, already flagged by the first alert, so no repeat alert |
| 01:00 | "Freight train passing through the main gate crossing area." | train, **stopped** | Corrected to `passing`, so no alert (Experiment B) |
| 01:15 | "Low angle view of person in grey shirt near warehouse building looking up at drone." | person, grey shirt, standing | CRITICAL: intrusion in restricted area. Call police, sound siren |
| 01:23 | "Thermal aerial view showing green illumination on riverbank around person." | none returned | Text fallback finds a generic "person". Short-range re-ID joins it to the man in the white shirt (same zone, 38 s later), so there is no second entity or alert (Experiment E) |
- **Grounded LLM answers**: on the curated day, "Should I be worried about the person in the black hoodie?" got the reply "Yes... tamper with the main gate lock at 00:02 (frame 3)... returned at 23:45 (frame 37)... Recommendation: dispatch security."
- Asked the same question on the real clip, where there is no such person, it said: "The memory does not contain any record of a person in a black hoodie. It only tracks a person in a white shirt (23:58, frame 1) and a person in a grey shirt in a restricted area at the warehouse (23:59, frame 16). Recommendation: investigate the critical intrusion at the warehouse immediately." It did not invent anyone, and it pointed to the real threat.

## Scalability

Perception is the expensive part: the pipeline takes about 0.16 ms per frame, while a VLM call takes seconds.

| Concern | Prototype | At fleet scale |
| --- | --- | --- |
| Ingest | Python generator | MQTT/Kafka per drone, timestamp sync |
| Perception | Gemini per clip | 1 fps or motion sampling; edge YOLO gates VLM calls; GPU workers |
| Memory | In-process tracker | Redis per site; plate OCR + embeddings for re-ID |
| Index | SQLite + FTS5 | Postgres/Timescale + pgvector (CLIP), object storage for frames |
| LLM context | Bounded memory dump | Hierarchical summaries (minute, hour, day) + retrieval |
| Alerts | In-process rules, grouped into incidents | Stream processor, per-site configs, incidents pushed to app/SMS/drone |

Alerts never wait for an LLM. The rules run on detector output, and the LLM sits beside the pipeline: it answers questions on demand and writes summaries in the background.

## AI tool usage

**Tools.** I used Claude Code in two sessions:
- a claude.ai Code session for the build, the Gemini integration and the first report draft
- Claude Code in VS Code for verification, fixes, experiments and this report

It wrote most of the code and documents: spec draft, simulator, analyzer, tracker, rules, index, Q&A router, dashboard, tests, Gemini integration and experiment scripts. Gemini 2.5 Flash runs inside the product, for video perception and open Q&A.

**Before the first prompt.** I broke the brief into four hard parts:
1. video understanding: people, vehicles, attributes and actions
2. telemetry fusion: time, position, altitude, battery
3. persistent context: recognising an object seen before and answering questions about history
4. alerting: catching suspicious activity without flooding the operator

From that I planned separate modules (analysis, tracking, rules, index, orchestration) and a Streamlit dashboard. The order: a working end-to-end pipeline first, then reliability through tests and experiments.

**First prompt.**

> I have received an assignment to build an Agentic AI-based Drone Security Analyst Agent. Before starting the implementation, I want to understand the problem in depth.
>
> Let's first break down the assignment requirements, identify the major technical challenges, and explore possible approaches to solving them. Evaluate different models, tools, and architectural choices, highlighting their advantages, limitations, and trade-offs.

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
4. Claude proposed two offline experiments, and I chose to run both (B and C).
5. With time left, I asked for the report's listed limitations to be addressed and for a third experiment (D). Claude scoped what was feasible: incidents and short-range re-ID were built. GPS-based zones, CLIP search and a streaming VLM loop were left as next steps, with a reason for each.
6. On the last day I asked for the remaining limitations to be fixed. Claude built the ones the pipeline supports, with 7 tests, and left those that need pixels or GPS. A diff of every feed showed only Experiment D changed.

**Where the AI was wrong, and how it was caught.**
- *Gemini* labelled a passing train "stopped", which raised a false after-hours alert. It was spotted while checking the report's numbers, and the root cause turned out to be the schema, which had no "passing" action (Experiment B).
- *Gemini*'s first video prompt also described interview shots, so the prompt was tightened (Experiment A).
- *Claude* introduced a regression in the Q&A router: "show the blue vehicle" returned the person in blue uniform. A before/after comparison on existing questions caught it, and it is now a test.
- *Claude* drafted two wrong claims for this report:
  - "5 of 31 daytime frames" (it is 3)
  - "no repeat alert because of the cooldown" (it is because the person was already flagged)

  Both were checked against the data and fixed before export.
- *Claude* first set the incident gap equal to the 30-minute rule cooldown, which split ongoing situations into several incidents. The ablation exposed it (switching the cooldown off gave fewer incidents), and the gap was raised to 45 minutes with a test.

**How I checked it.**
- 36 tests
- a headless run of every dashboard feed and tab after each change
- report numbers regenerated from code
- experiment scripts anyone can re-run
- the live app clicked through in an incognito window, with the event log and tracked objects compared line by line against a local run

**New to me.**
- **VLMs with structured output.** Getting Gemini to return objects, attributes and actions as JSON, then validating it and handling inconsistent observations (Experiments A, B).
- **SQLite FTS5.** Full-text indexing of frames, so the agent retrieves history instead of relying on the latest input.
- **Entity tracking.** Keeping identities across frames from type, colour, make, clothing, zone and time, and seeing where that breaks when objects disappear and reappear.

## Limitations and next steps

Addressed in the final version, each with a test:
- **Look-alikes:** identical objects in one frame stay separate; an anonymous detection that fits two candidates is not merged.
- **Vocabulary:** the words missing in Experiment D were added.
- **Multi-drone:** a `drone_id` on every frame and alert. One intruder seen by two drones is one entity and one incident, with a handover log. Battery and altitude alerts are per drone.
- **Drone actions and per-site tuning:** simulated commands with each alert (spotlight, siren, follow, return to dock); thresholds in a site config, tuned after operators mark false alarms.

Still open:
1. Re-ID across visits is appearance-based: two identical F150s seen at different times merge. Next: ByteTrack within a visit; plate OCR and CLIP in pgvector across visits.
2. No pixel-level perception: no YOLO, no CLIP search, and zones on real video come from pixels, not GPS. Gemini watches the demo clip from a YouTube link, so there are no local pixels, and the free host has no room for a detector. Next: YOLO + ByteTrack on every frame with Gemini only on new tracks (same `Detection`), CLIP in pgvector, zones from GPS and camera pose.
3. Actions and feedback are simulated and kept per session. Next: a real payload API and per-site feedback storage.
