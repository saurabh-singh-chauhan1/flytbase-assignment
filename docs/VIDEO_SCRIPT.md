# Video walkthrough script (5 min)

Not part of the report. Record in the portal in your own voice: about 4:00 of demo (80%), then 1:00 of process (20%).
Lines in quotes are suggestions. Say them your way; don't read them word for word.

## Before you hit record (10 min)

- [ ] Open the live app and wake it if it's asleep. Click through every feed once so everything is cached.
- [ ] In "Ask the agent", ask one open question to confirm Gemini answers (🤖 prefix). If it doesn't, use the rule-based answers and say "Gemini is rate-limited right now, so the router answers".
- [ ] **Close every unrelated browser tab, especially "API keys | Google AI Studio" and Gmail.** The screen recording will show them.
- [ ] Browser zoom 110–125% so the text is readable in the recording.
- [ ] VS Code open on this Claude Code session. Terminal ready in the repo folder.
- [ ] Your first prompt from the claude.ai session open in a tab, ready to show.
- [ ] Timer running. Do one full dry run.

Timing check: the suggested lines are about 3:10 of speech at a normal pace, which leaves about 1:50 for clicks, page loads and Gemini answers. If a rehearsal runs over 5:00, see the cut list at the bottom.

## Demo: 0:00–4:00

| Time | Click | Say |
| --- | --- | --- |
| 0:00–0:20 | App header, **Scripted day** feed | "I'm Saurabh. This is a drone security analyst agent. It turns a docked drone's video and telemetry into a searchable record of the day, and it alerts only when something needs a human." |
| 0:20–1:00 | **Overview**: summary sentence → Incidents (default view; open INC1) → Event log → Tracked objects | "This one sentence comes from the agent's memory: 39 frames, 11 objects, 12 alerts in 9 incidents, three of them from the site's door and motion sensors. The three midnight alerts at the gate are one critical incident, with a recommended action. The log reads like the brief: 'Blue Ford F150 spotted at garage, 12:00.' The tracker knows the F150 came twice and the Civic three times." |
| 1:00–1:35 | **Frame replay**: press **▶ Play** for a few frames, pause, then slide to frame 37 (23:45) | "At 00:02 a person in a black hoodie tampers with the gate lock. That's critical. At 23:45 the same person is back, and the agent says 'previously flagged, first seen 00:01'. That's context across the whole video, not a single frame." Mention the loitering example: "Loitering needs time, so it fires at 00:04 after 3 minutes, not on the first frame." |
| 1:35–1:55 | **Sensors + drone** tab: the verdict cards, then the 02:33 and 21:15 rows of the table | "Door and motion sensors are checked against what the drone sees within 2 minutes. At 02:33 the warehouse door opens while the drone sees the intruder: break-in confirmed. At 21:15 the garage door opens with no drone nearby, so the agent sends the drone to look. A parked car doesn't count as motion, and the dog explains another trip." |
| 1:55–2:15 | **Index search**: the Object box already says "truck" (8 detections); then type "lock" in the full-text box (finds the tampering frame) | "Every frame is indexed in SQLite with full-text search, so I can query by time, object, colour or zone. 'Show all truck events' gives 8 rows with exact frame ids." |
| 2:15–2:40 | **Ask the agent**: click "What objects were in the video?", then type "what happened after 10 pm?", then "Should I be worried about the person in the black hoodie?" | "Common questions are answered from the database by a router, so they're exact. Open questions go to Gemini, but only with the agent's memory as context, so it cites frames instead of inventing things." |
| 2:40–3:25 | Sidebar → **Real video (Gemini VLM)** (the Skydio clip loads by default): AI summary → **Video + detections** tab: press play and let it run to about 0:50, then click a coloured mark → Ask the agent: "Should I be worried about the person in the black hoodie?" | "This is real drone footage. On the left, YOLO with ByteTrack draws what a detector sees in every frame: cars, people, trucks, each with a track number. On the right is what the agent concluded from Gemini's frames, with the same rules as before; the coloured marks are frames that raised an alert. On another clip, two experiments cut the false alerts from 4 to 2: Gemini called a passing train 'stopped', and a thermal frame created a duplicate person. And if I ask about the hoodie person here, it says he isn't in this footage. It doesn't invent him." |
| 3:25–4:00 | **Custom frames** (default text) → incidents; then **Random day** slider to 20,000 | "I can type any scenario: tampering, a fence climb, low battery, flying too high. Each gets an alert and an action, grouped into incidents. At 20,000 frames it's under a millisecond per frame. The cooldown halves the alerts, and incidents turn 1,917 alerts into 334. That's what an operator would actually see." |

## Process: 4:00–5:00

| Time | Show | Say |
| --- | --- | --- |
| 4:00–4:20 | Your first prompt (claude.ai session) | What you did before prompting and why you phrased the first prompt that way. ⟦your own words⟧ |
| 4:20–4:45 | This VS Code session: scroll to your first message, then to "Check if everything is working against the uploaded PDF" | "I don't let the AI change things blind: it summarises first and asks before every push. I had it audit the build against the brief and re-measure every number. That's how the experiments caught false alerts, and even one of the AI's own bugs." |
| 4:45–5:00 | Terminal: `python -m pytest -q`, then `python experiments/vlm_consistency.py` | "49 tests and the experiments re-run in seconds, so every number in my report can be reproduced." |

## If something breaks while recording

- **Gemini error in Q&A:** carry on with the router answer and say the app degrades gracefully.
- **App asleep or slow:** pause the recording, wake it, and resume.
- **Over time:** cut the Index search segment first (25 s), then shorten Custom frames.
