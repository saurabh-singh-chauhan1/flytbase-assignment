# Drone Security Analyst Agent: Spec & Architecture (draft)

## Value to property owner
- 24/7 eyes on the property without a guard watching screens.
- Turns raw video and telemetry into a searchable history ("when did the F150 come in?").
- Real-time alerts only when something matters, with context (repeat visitor, time of day, zone).

## Key requirements
1. **Real-time alerting**: rule-based alerts (loitering >N frames in a zone, person in restricted zone at night, unknown vehicle repeat visits, drone safety: low battery or geofence breach) raised within 1 frame of the condition.
2. **Frame-by-frame index**: every frame stored with timestamp, drone position and zone, and detected objects with attributes; queryable by time range, object type, attribute, or zone.
3. **Context across the whole video**: entity memory (same vehicle seen twice is the same entity), day summary, and follow-up Q&A over the index.

## Architecture
```
Telemetry sim ─┐
               ├─> Ingest/Sync (align by timestamp) ─> Frame Analyzer (text parse or VLM caption)
Video frames ──┘                                            │
                                                            v
                                              Entity Tracker / Memory (re-ID: color+make+type)
                                                 │                   │
                                                 v                   v
                                      Rules Engine ─> Alerts    Index (SQLite: frames, detections, events, alerts)
                                                 │                   │
                                                 v                   v
                                           Dashboard <── Query / Q&A agent (LLM over index + summary)
```
- **Ingest**: a generator yields `(t, telemetry, frame_desc)`. Swap it for MQTT or a video stream in production.
- **Analyzer**: a regex/keyword detector is the baseline. Swap it for a VLM (BLIP/LLaVA/Claude vision) to caption real frames.
- **Storage**: SQLite plus FTS5 for the prototype. At scale, Postgres+pgvector or a vector DB holds CLIP embeddings for semantic search, and object storage holds the frames.
- **Alerts**: declarative rules (YAML/dict) are evaluated per frame against the current frame plus the tracker state.
- **Scale**: per-drone stream partitioning (Kafka), stateless analyzers that scale horizontally, sampled frames (e.g. 1 fps or on motion), and hierarchical summaries (minute, hour, day) to keep LLM context bounded.
