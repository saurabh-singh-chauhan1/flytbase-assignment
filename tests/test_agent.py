from datetime import datetime

import pytest

from drone_agent import SecurityAgent, parse_custom_frames, random_day, scripted_day
from drone_agent.analyzer import Analyzer


@pytest.fixture(scope="module")
def agent():
    a = SecurityAgent()
    a.run(scripted_day())
    return a


def alerts_by_rule(agent, rule):
    return [a for a in agent.alerts if a.rule == rule]


# --- analyzer -------------------------------------------------------------
def test_analyzer_parses_vehicle_attributes():
    (d,) = Analyzer().analyze("Blue Ford F150 truck entering through main gate")
    assert (d.category, d.obj_type, d.color, d.make, d.model, d.action) == ("vehicle", "truck", "blue", "Ford", "F150", "entering")


def test_analyzer_multiple_objects_in_one_frame():
    dets = Analyzer().analyze("White delivery van parked at warehouse, person in brown uniform unloading boxes")
    assert {d.category for d in dets} == {"vehicle", "person"}


def test_analyzer_empty_frame_has_no_detections():
    assert Analyzer().analyze("No activity at back fence") == []


# --- logging --------------------------------------------------------------
def test_truck_logged_correctly(agent):
    assert "Blue Ford F150 spotted at garage, 12:00." in [m for _, m in agent.logs]


def test_truck_entered_twice_tracked_as_one_entity(agent):
    f150 = agent.tracker.find("blue ford f150")[0]
    assert f150.entries == 2
    assert len([e for e in agent.tracker.entities.values() if "F150" in e.label]) == 1


# --- alerts ---------------------------------------------------------------
def test_alert_raised_at_midnight(agent):
    night = [a for a in agent.alerts if a.ts.hour == 0 and a.ts.minute == 1]
    assert night and "main gate" in night[0].message


def test_loitering_alert_mentions_start_time(agent):
    (a,) = alerts_by_rule(agent, "loitering")
    assert "loitering at main gate since 00:01" in a.message and a.severity == "HIGH"


def test_fence_climb_is_critical(agent):
    (a,) = alerts_by_rule(agent, "intrusion")
    assert a.severity == "CRITICAL" and a.ts.strftime("%H:%M") == "02:30"


def test_returning_suspect_uses_context(agent):
    (a,) = alerts_by_rule(agent, "returning_suspect")
    assert "first seen 00:01" in a.message


def test_repeat_vehicle_alert_on_third_entry(agent):
    (a,) = alerts_by_rule(agent, "repeat_vehicle")
    assert "Silver Honda Civic" in a.message and a.ts.strftime("%H:%M") == "18:15"


def test_no_alert_for_normal_daytime_traffic(agent):
    day = [a for a in agent.alerts if 8 <= a.ts.hour < 18 and a.rule not in ("low_battery", "altitude")]
    assert day == []


def test_drone_safety_alerts(agent):
    assert alerts_by_rule(agent, "low_battery") and alerts_by_rule(agent, "altitude")


def test_cooldown_prevents_alert_spam(agent):
    keys = [(a.rule, a.entity_id) for a in agent.alerts if a.rule == "night_person"]
    assert len(keys) == len(set(keys))


# --- index ----------------------------------------------------------------
def test_index_query_by_object(agent):
    rows = agent.index.query_detections(obj="truck")
    assert rows and all(r["obj_type"] == "truck" for r in rows)


def test_index_query_by_time(agent):
    d = datetime(2026, 12, 8)
    rows = agent.index.query_frames(start=d.replace(hour=0), end=d.replace(hour=0, minute=10))
    assert [r["frame_id"] for r in rows] == [1, 2, 3, 4, 5, 6]


def test_index_full_text(agent):
    rows = agent.index.query_frames(text="lock")
    assert len(rows) == 1 and rows[0]["frame_id"] == 3


def test_every_frame_indexed(agent):
    assert len(agent.index.frames()) == len(scripted_day())


# --- Q&A + summary --------------------------------------------------------
def test_qa_show_truck_events(agent):
    ans = agent.ask("show all truck events")
    assert ans.intent == "index" and len(ans.rows) == 8


def test_qa_objects(agent):
    ans = agent.ask("What objects were in the video?")
    assert "Blue Ford F150" in ans.text and "Dog" in ans.text


def test_qa_count(agent):
    assert "entered 2 time(s)" in agent.ask("How many times did the blue Ford F150 enter?").text


def test_qa_after_and_before_time(agent):
    after = agent.ask("What happened after 10 pm?")  # 12-hour clock, open-ended window
    assert after.rows and all(r["ts"][11:16] >= "22:00" for r in after.rows)
    assert any(r["ts"][11:16] == "23:45" for r in after.rows)  # the returning suspect
    before = agent.ask("show events before 00:05")
    assert before.rows and all(r["ts"][11:16] <= "00:05" for r in before.rows)
    assert len(agent.ask("What happened at 00:01?").rows) == 5  # a bare time stays a +/-5 min window


def test_qa_specific_person_beats_generic_word(agent):
    ans = agent.ask("Should I be worried about the person in the black hoodie?")
    assert ans.rows and {r["label"] for r in ans.rows} == {"Person in black hoodie"}
    # ...but only within its category: "blue" also matches the person in blue uniform
    assert {r["label"] for r in agent.ask("show the blue vehicle").rows} == {"Blue Ford F150"}


def test_summary_is_one_sentence(agent):
    s = agent.summary()
    assert s.count(". ") == 0 and s.endswith(".") and "alert" in s
    assert f"tracked {len(agent.tracker.entities)} unique objects" in s  # matches the dashboard count


# --- dynamic / emergency inputs -------------------------------------------
def test_custom_emergency_scenario():
    frames = parse_custom_frames("""
    01:00 | warehouse | Person in black mask climbing warehouse wall
    01:01 | warehouse | Person in black mask standing near warehouse door | battery=15
    """)
    a = SecurityAgent()
    a.run(frames)
    rules = {x.rule for x in a.alerts}
    assert {"intrusion", "low_battery"} <= rules


def test_scale_random_day():
    a = SecurityAgent()
    a.run(random_day(2000, seed=3))
    assert len(a.index.frames()) == 2000
    assert len(a.tracker.entities) < 200  # re-identification keeps entity count bounded


# --- real-video (VLM) path, offline using cached Gemini output -----------
def test_vlm_output_flows_through_pipeline():
    from drone_agent.vlm import VLMAnalyzer, video_to_frames
    video = {"summary": "x", "frames": [
        {"t": "00:01", "zone": "back fence", "description": "Person in dark jacket climbing back fence",
         "objects": [{"category": "person", "type": "person", "outfit": "dark jacket", "action": "climbing"}]},
        {"t": "00:05", "zone": "parking lot", "description": "White pickup truck parked",
         "objects": [{"category": "vehicle", "type": "pickup truck", "color": "white", "action": "parked"}]},
    ]}
    a = SecurityAgent(analyzer=VLMAnalyzer())
    a.run(video_to_frames(video))
    assert any(x.rule == "intrusion" for x in a.alerts)
    assert a.index.query_detections(obj="truck")[0]["color"] == "white"
    assert "dark jacket" in a.context()


def test_vlm_consistency_check_fixes_self_contradiction():
    """Description says the train is passing, structured action says stopped: trust the description."""
    from datetime import datetime
    from drone_agent.vlm import VLMAnalyzer, video_to_frames
    video = {"summary": "x", "frames": [
        {"t": "00:01", "zone": "main gate", "description": "Freight train passing through the main gate crossing",
         "objects": [{"category": "vehicle", "type": "train", "action": "stopped"}]},
        {"t": "00:02", "zone": "main gate", "description": "Person in red jacket standing at main gate",
         "objects": [{"category": "person", "type": "person", "outfit": "red jacket", "action": "standing"}]},
    ]}
    start = datetime(2026, 12, 9, 23, 58)
    raw, checked = VLMAnalyzer(consistency_check=False), VLMAnalyzer()
    a_raw, a_chk = SecurityAgent(analyzer=raw), SecurityAgent(analyzer=checked)
    a_raw.run(video_to_frames(video, start)); a_chk.run(video_to_frames(video, start))
    assert any(x.rule == "vehicle_after_hours" for x in a_raw.alerts)      # the false positive, without the check
    assert not any(x.rule == "vehicle_after_hours" for x in a_chk.alerts)  # gone with the check
    assert [c[1:3] for c in checked.corrections] == [("train", "stopped")]  # only the train; the person is untouched
    assert any(x.rule == "night_person" for x in a_chk.alerts)


# --- incidents and short-range re-ID ----------------------------------------
def test_incidents_group_alerts_per_subject(agent):
    incs = agent.incidents()
    assert len(agent.alerts) == 9 and len(incs) == 7
    first = incs[0]  # night person + tampering + loitering at the gate, 00:01-00:04
    assert first.subject == "Person in black hoodie" and len(first.alerts) == 3 and first.severity == "CRITICAL"
    back = next(i for i in incs if i.start.strftime("%H:%M") == "23:45")
    assert back.related == first.incident_id  # the returning suspect links to the first incident
    assert {i.subject for i in incs if i.entity_id is None} == {"Drone"}  # safety alerts grouped under the drone
    assert "9 alerts in 7 incidents" in agent.summary()
    # the grouping gap must exceed the default rule cooldown, or one ongoing situation splits into several incidents
    from drone_agent.agent import INCIDENT_GAP
    from drone_agent.rules import Rule
    assert INCIDENT_GAP > Rule("x", "HIGH", "detection", lambda c: None).cooldown


def test_attributeless_detection_joins_recent_entity_in_same_zone():
    frames = parse_custom_frames("""
    23:00 | perimeter road | Person in white shirt standing near the fence
    23:01 | perimeter road | Person seen near the fence
    23:30 | perimeter road | Person seen near the fence
    """)
    a = SecurityAgent()
    a.run(frames)
    labels = sorted(e.label for e in a.tracker.entities.values())
    # 23:01 joins the white-shirt person (same zone, 1 min later); 23:30 is too late, so it stays anonymous
    assert labels == ["Person", "Person in white shirt"]
    assert sum(x.rule == "night_person" for x in a.alerts) == 2  # not 3: no duplicate alert at 23:01


# --- limitations addressed: vocabulary, look-alikes, multi-drone, actions, site config -------------------
def test_parser_covers_experiment_d_gaps():
    (t,) = Analyzer().analyze("Freight train passing through the main gate crossing area.")
    assert (t.category, t.obj_type, t.action) == ("vehicle", "train", "passing")
    (p,) = Analyzer().analyze("Person in white shirt moving near campfire")
    assert p.action == "walking"
    assert Analyzer().analyze("Parking lot full of trucks") == []  # background plural is not an object


def test_two_identical_trucks_in_one_frame_stay_two_entities():
    a = SecurityAgent()
    a.run(parse_custom_frames("08:00 | garage | Two blue Ford F150 trucks parked at garage\n"
                              "08:05 | garage | Two blue Ford F150 trucks parked at garage"))
    trucks = [e for e in a.tracker.entities.values() if e.category == "vehicle"]
    assert len(trucks) == 2 and all(len(e.sightings) == 2 for e in trucks)
    assert any("kept apart" in m for _, m in a.logs)


def test_ambiguous_anonymous_detection_is_not_guessed():
    a = SecurityAgent()
    a.run(parse_custom_frames(
        "10:00 | main gate | Person in red jacket standing at main gate, person in black hoodie standing at main gate\n"
        "10:01 | main gate | Person standing at main gate"))
    assert len(a.tracker.entities) == 3  # the anonymous person joins neither candidate
    assert any("2 candidates in zone, not merged" in m for _, m in a.logs)


def test_two_drones_one_intruder_one_incident_and_per_drone_safety():
    a = SecurityAgent()
    a.run(parse_custom_frames(
        "00:01 | main gate | Person in black hoodie standing near main gate | drone=drone-1 | battery=60\n"
        "00:02 | perimeter road | Person in black hoodie walking on perimeter road | drone=drone-2 | battery=60\n"
        "00:03 | dock | Nothing | drone=drone-1 | battery=18\n"
        "00:03 | garage | No activity | drone=drone-1 | battery=17\n"
        "00:04 | garage | No activity | drone=drone-2 | battery=16"))
    assert a.drones == ["drone-1", "drone-2"]
    assert len(a.tracker.entities) == 1
    assert any("handed over from drone-1 to drone-2" in m for _, m in a.logs)
    assert len([x for x in a.alerts if x.rule == "night_person"]) == 1  # second drone does not re-alert
    assert {x.drone_id for x in a.alerts if x.rule == "low_battery"} == {"drone-1", "drone-2"}
    subjects = {i.subject for i in a.incidents()}
    assert {"Person in black hoodie", "Drone drone-1", "Drone drone-2"} <= subjects
    assert {r["drone_id"] for r in a.index.frames()} == {"drone-1", "drone-2"}


def test_random_day_with_two_drones_alternates():
    frames = random_day(10, 1, drones=2)
    assert [f.telemetry.drone_id for f in frames[:4]] == ["drone-1", "drone-2", "drone-1", "drone-2"]


def test_alerts_carry_drone_actions(agent):
    (a,) = [x for x in alerts_by_rule(agent, "intrusion") if x.ts.hour == 2][:1]
    assert "siren" in a.actions
    row = next(r for r in agent.index.alerts() if r["rule"] == "intrusion")
    assert "siren" in row["actions"]


def test_site_config_tunes_thresholds(agent):
    from drone_agent.rules import SiteConfig
    strict = SecurityAgent(config=SiteConfig(loiter_min=10, repeat_visits=5))
    strict.run(scripted_day())
    assert not [x for x in strict.alerts if x.rule in ("loitering", "repeat_vehicle")]
    assert alerts_by_rule(agent, "loitering") and alerts_by_rule(agent, "repeat_vehicle")  # default config fires both


def test_hands_on_a_lock_is_tampering():
    for text in ("Person in black hoodie touching gate lock", "Man forcing the padlock", "Person cutting the chain"):
        (d,) = Analyzer().analyze(text)
        assert d.action == "tampering", text
    (d,) = Analyzer().analyze("Person in blue uniform opening main gate")  # staff opening the gate is not tampering
    assert d.action == "opening"


def test_custom_frames_any_order_and_bad_times():
    frames = parse_custom_frames("14:30 | garage | White van parked\n02:10 | back fence | Person climbing fence\n"
                                 "00:05 | main gate | Person in black hoodie standing")
    assert [f.ts.strftime("%H:%M") for f in frames] == ["00:05", "02:10", "14:30"]
    assert [f.frame_id for f in frames] == [1, 2, 3]
    a = SecurityAgent()
    a.run(frames)
    assert a.summary().startswith("Between 00:05-14:30")
    for bad in ("25:00 | garage | van", "ab:cd | garage | van", "12:00 | garage"):
        with pytest.raises(ValueError):
            parse_custom_frames(bad)


def test_vlm_ignores_patrol_drone_and_merges_car_synonyms():
    """A promo clip: Gemini listed the patrol drone itself, and one silver car as both 'car' and 'hatchback'."""
    from drone_agent.vlm import VLMAnalyzer, video_to_frames
    video = {"summary": "x", "frames": [
        {"t": "00:24", "zone": "perimeter road", "description": "Silver Peugeot parked on perimeter road",
         "objects": [{"category": "vehicle", "type": "car", "color": "silver", "make": "Peugeot", "action": "parked"}]},
        {"t": "00:26", "zone": "warehouse", "description": "Orange drone passing over silver car",
         "objects": [{"category": "vehicle", "type": "drone", "color": "orange", "action": "passing"},
                     {"category": "vehicle", "type": "car", "color": "silver", "action": "parked"}]},
        {"t": "00:33", "zone": "perimeter road", "description": "Silver hatchback parked",
         "objects": [{"category": "vehicle", "type": "hatchback", "color": "silver", "action": "parked"}]},
    ]}
    a = SecurityAgent(analyzer=VLMAnalyzer())
    a.run(video_to_frames(video, datetime(2026, 12, 8, 23, 58)))
    assert [e.label for e in a.tracker.entities.values()] == ["Silver Peugeot"]  # one car, named once
    assert a.summary().startswith("Between 23:58:24-23:58:33")


def test_partial_vehicle_match_never_guesses():
    a = SecurityAgent()
    a.run(parse_custom_frames("22:00 | parking lot | Silver Toyota Camry parked\n"
                              "22:01 | parking lot | Silver Honda Civic parked\n"
                              "22:02 | parking lot | Silver car parked"))   # two silver cars could be meant
    assert len(a.tracker.entities) == 3
    b = SecurityAgent()
    b.run(parse_custom_frames("22:00 | parking lot | Silver Toyota Camry parked\n"
                              "22:30 | parking lot | Silver car parked"))   # 30 min later: too long to assume
    assert len(b.tracker.entities) == 2
