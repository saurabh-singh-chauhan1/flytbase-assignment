"""Frame-by-frame index in SQLite (+ FTS5 full-text search over descriptions)."""
from __future__ import annotations

import sqlite3
from datetime import datetime

SCHEMA = """
CREATE TABLE IF NOT EXISTS frames (
    frame_id INTEGER PRIMARY KEY, ts TEXT NOT NULL, zone TEXT, x REAL, y REAL, lat REAL, lon REAL,
    altitude REAL, battery REAL, description TEXT, analyzer TEXT, n_detections INTEGER DEFAULT 0,
    drone_id TEXT DEFAULT 'drone-1'
);
CREATE INDEX IF NOT EXISTS idx_frames_ts ON frames(ts);
CREATE TABLE IF NOT EXISTS detections (
    id INTEGER PRIMARY KEY AUTOINCREMENT, frame_id INTEGER REFERENCES frames(frame_id), ts TEXT,
    entity_id TEXT, category TEXT, obj_type TEXT, color TEXT, make TEXT, model TEXT,
    action TEXT, zone TEXT, label TEXT, confidence REAL
);
CREATE INDEX IF NOT EXISTS idx_det_type ON detections(obj_type);
CREATE INDEX IF NOT EXISTS idx_det_ts ON detections(ts);
CREATE INDEX IF NOT EXISTS idx_det_entity ON detections(entity_id);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, frame_id INTEGER, entity_id TEXT, kind TEXT, message TEXT
);
CREATE TABLE IF NOT EXISTS alerts (
    id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, frame_id INTEGER, rule TEXT, severity TEXT,
    entity_id TEXT, zone TEXT, message TEXT, recommendation TEXT, drone_id TEXT DEFAULT 'drone-1', actions TEXT
);
CREATE TABLE IF NOT EXISTS sensor_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, zone TEXT, kind TEXT, what TEXT, verdict TEXT, detail TEXT,
    frame_id INTEGER, entity_id TEXT
);
CREATE VIRTUAL TABLE IF NOT EXISTS frames_fts USING fts5(description, content='frames', content_rowid='frame_id');
"""


def _iso(t: datetime | str | None) -> str | None:
    if t is None:
        return None
    return t.isoformat(sep=" ") if isinstance(t, datetime) else t


class FrameIndex:
    def __init__(self, path: str = ":memory:") -> None:
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)

    # ---- writes -----------------------------------------------------------
    def add_frame(self, frame, analyzer: str, n_det: int) -> None:
        t = frame.telemetry
        self.conn.execute(
            "INSERT INTO frames VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (frame.frame_id, _iso(frame.ts), t.zone, t.x, t.y, t.lat, t.lon, t.altitude_m, t.battery_pct,
             frame.description, analyzer, n_det, t.drone_id))
        self.conn.execute("INSERT INTO frames_fts(rowid, description) VALUES (?,?)", (frame.frame_id, frame.description))

    def add_detection(self, frame, det, entity_id: str) -> None:
        self.conn.execute(
            "INSERT INTO detections(frame_id, ts, entity_id, category, obj_type, color, make, model, action, zone, label, confidence)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (frame.frame_id, _iso(frame.ts), entity_id, det.category, det.obj_type, det.color, det.make, det.model,
             det.action, frame.telemetry.zone, det.label, det.confidence))

    def add_event(self, ts, frame_id, entity_id, kind, message) -> None:
        self.conn.execute("INSERT INTO events(ts, frame_id, entity_id, kind, message) VALUES (?,?,?,?,?)",
                          (_iso(ts), frame_id, entity_id, kind, message))

    def add_alert(self, ts, frame_id, rule, severity, entity_id, zone, message, recommendation,
                  drone_id: str = "drone-1", actions: str = "") -> None:
        self.conn.execute(
            "INSERT INTO alerts(ts, frame_id, rule, severity, entity_id, zone, message, recommendation, drone_id, actions)"
            " VALUES (?,?,?,?,?,?,?,?,?,?)",
            (_iso(ts), frame_id, rule, severity, entity_id, zone, message, recommendation, drone_id, actions))

    def add_sensor_event(self, ev) -> None:
        self.conn.execute("INSERT INTO sensor_events(ts, zone, kind, what, verdict, detail, frame_id, entity_id)"
                          " VALUES (?,?,?,?,?,?,?,?)",
                          (_iso(ev.ts), ev.zone, ev.kind, ev.what, ev.verdict, ev.detail, ev.frame_id, ev.entity_id))

    def commit(self) -> None:
        self.conn.commit()

    # ---- reads ------------------------------------------------------------
    def _rows(self, sql: str, params=()) -> list[dict]:
        return [dict(r) for r in self.conn.execute(sql, params).fetchall()]

    def query_detections(self, obj: str | None = None, color: str | None = None, zone: str | None = None,
                         start=None, end=None, category: str | None = None, action: str | None = None,
                         entity_id: str | None = None, limit: int = 1000) -> list[dict]:
        """Query by object (type/make/model/label), attributes, zone and time range."""
        sql = ("SELECT d.ts, d.frame_id, d.entity_id, d.label, d.category, d.obj_type, d.color, d.make, d.model,"
               " d.action, d.zone, f.description FROM detections d JOIN frames f USING(frame_id) WHERE 1=1")
        p: list = []
        if obj:
            o = obj.lower().rstrip("s") if obj.lower() not in ("bus",) else obj.lower()
            sql += " AND (lower(d.obj_type)=? OR lower(d.make)=? OR lower(d.model)=? OR lower(d.label) LIKE ? OR d.category=?)"
            p += [o, o, o, f"%{obj.lower()}%", {"people": "person", "persons": "person"}.get(obj.lower(), o)]
        for col, val in (("color", color), ("zone", zone), ("category", category), ("action", action), ("entity_id", entity_id)):
            if val:
                sql += f" AND lower(d.{col})=?"
                p.append(val.lower())
        if start:
            sql += " AND d.ts>=?"; p.append(_iso(start))
        if end:
            sql += " AND d.ts<=?"; p.append(_iso(end))
        sql += " ORDER BY d.ts LIMIT ?"; p.append(limit)
        return self._rows(sql, p)

    def query_frames(self, start=None, end=None, zone: str | None = None, text: str | None = None, limit: int = 1000) -> list[dict]:
        sql, p = "SELECT f.* FROM frames f", []
        if text:
            sql += " JOIN frames_fts ON frames_fts.rowid=f.frame_id WHERE frames_fts MATCH ?"
            p.append(" OR ".join(f'"{w}"' for w in text.split() if w.isalnum()) or '""')
        else:
            sql += " WHERE 1=1"
        if start:
            sql += " AND f.ts>=?"; p.append(_iso(start))
        if end:
            sql += " AND f.ts<=?"; p.append(_iso(end))
        if zone:
            sql += " AND lower(f.zone)=?"; p.append(zone.lower())
        sql += " ORDER BY f.ts LIMIT ?"; p.append(limit)
        return self._rows(sql, p)

    def alerts(self, severity: str | None = None) -> list[dict]:
        if severity:
            return self._rows("SELECT * FROM alerts WHERE severity=? ORDER BY ts", (severity.upper(),))
        return self._rows("SELECT * FROM alerts ORDER BY ts")

    def events(self) -> list[dict]:
        return self._rows("SELECT * FROM events ORDER BY ts, id")

    def sensor_events(self) -> list[dict]:
        return self._rows("SELECT ts, zone, kind, what, verdict, detail, frame_id, entity_id FROM sensor_events ORDER BY ts, id")

    def frames(self) -> list[dict]:
        return self._rows("SELECT * FROM frames ORDER BY ts")

    def object_counts(self) -> list[dict]:
        return self._rows("SELECT obj_type, category, COUNT(*) AS detections, COUNT(DISTINCT entity_id) AS unique_objects"
                          " FROM detections GROUP BY obj_type, category ORDER BY detections DESC")
