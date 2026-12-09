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
