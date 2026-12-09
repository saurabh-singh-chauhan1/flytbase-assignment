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
| 0:20–1:00 | **Overview**: summary sentence → Alerts table → Event log → Tracked objects | "This one sentence comes from the agent's memory: 39 frames, 11 objects, 9 alerts, and the top concern. Each alert has a severity and a recommended action. The log reads like the brief: 'Blue Ford F150 spotted at garage, 12:00.' The tracker knows the F150 came twice and the Civic three times, and the third visit raises an alert." |
| 1:00–1:35 | **Frame replay**: slide to frame 3 (00:02), then frame 37 (23:45) | "At 00:02 a person in a black hoodie tampers with the gate lock. That's critical. At 23:45 the same person is back, and the agent says 'previously flagged, first seen 00:01'. That's context across the whole video, not a single frame." Mention the loitering example: "Loitering needs time, so it fires at 00:04 after 3 minutes, not on the first frame." |
| 1:35–2:00 | **Index search**: the Object box already says "truck" (8 detections); then type "lock" in the full-text box (finds the tampering frame) | "Every frame is indexed in SQLite with full-text search, so I can query by time, object, colour or zone. 'Show all truck events' gives 8 rows with exact frame ids." |
| 2:00–2:40 | **Ask the agent**: click "What objects were in the video?", then type "what happened after 10 pm?", then "Should I be worried about the person in the black hoodie?" | "Common questions are answered from the database by a router, so they're exact. Open questions go to Gemini, but only with the agent's memory as context, so it cites frames instead of inventing things." |
| 2:40–3:25 | Sidebar → **Real video (Gemini VLM)**: AI summary, then the alerts, then frame replay at the train frame | "This is real drone footage. Gemini watches the clip and returns structured frames, and the same rules run on them. One thing I found: Gemini described a train as *passing*, but its structured field said *stopped*, so a false alert fired. The cause was my schema: it had no word for 'passing'. I added it and a consistency check. Alerts went from 4 to 3, and only the false one disappeared." |
| 3:25–4:00 | **Custom frames** (default text) → alerts; then **Random day** slider to 20,000 | "I can type any scenario: someone tampers with the gate and climbs the fence while the drone is low on battery and flying too high. Each gets an alert and an action. At 20,000 frames it's under a millisecond per frame. The cooldown halves alerts without losing an incident, but 1,917 alerts are still only 80 incidents, so grouping them is my next step." |

## Process: 4:00–5:00

| Time | Show | Say |
| --- | --- | --- |
| 4:00–4:20 | Your first prompt (claude.ai session) | What you did before prompting and why you phrased the first prompt that way. ⟦your own words⟧ |
| 4:20–4:45 | This VS Code session: scroll to your first message, then to "Check if everything is working against the uploaded PDF" | "I don't let the AI change things blind. I made it summarise the state first and ask before every push. Then I had it audit the build line by line against the brief, which found two Q&A gaps and the train false positive." |
| 4:45–5:00 | Terminal: `python -m pytest -q`, then `python experiments/vlm_consistency.py` | "27 tests and the experiments re-run in seconds, so every number in my report can be reproduced." |

## If something breaks while recording

- **Gemini error in Q&A:** carry on with the router answer and say the app degrades gracefully.
- **App asleep or slow:** pause the recording, wake it, and resume.
- **Over time:** cut the Index search segment first (25 s), then shorten Custom frames.
