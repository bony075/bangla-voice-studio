"""SQLite storage. Every query is parameterised; WAL lets the app, CLI and MCP server share one library."""
from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS voices(
  id TEXT PRIMARY KEY, name TEXT NOT NULL, transcript TEXT NOT NULL DEFAULT '', notes TEXT NOT NULL DEFAULT '',
  consent_at REAL NOT NULL, consent_text TEXT NOT NULL, options TEXT NOT NULL DEFAULT '{}', analysis TEXT NOT NULL DEFAULT '{}',
  created REAL NOT NULL, updated REAL NOT NULL);
CREATE TABLE IF NOT EXISTS clips(
  id TEXT PRIMARY KEY, voice_id TEXT NOT NULL REFERENCES voices(id) ON DELETE CASCADE, position INTEGER NOT NULL,
  original TEXT NOT NULL, prepared TEXT NOT NULL, source_name TEXT NOT NULL, transcript TEXT NOT NULL DEFAULT '', analysis TEXT NOT NULL DEFAULT '{}');
CREATE TABLE IF NOT EXISTS jobs(
  id TEXT PRIMARY KEY, title TEXT NOT NULL, voice_id TEXT, voice_name TEXT NOT NULL, engine TEXT NOT NULL, mode TEXT NOT NULL,
  source_text TEXT NOT NULL, spoken_text TEXT NOT NULL, settings TEXT NOT NULL, status TEXT NOT NULL, stage TEXT NOT NULL DEFAULT '',
  progress REAL NOT NULL DEFAULT 0, error TEXT, cancel INTEGER NOT NULL DEFAULT 0, output TEXT, duration REAL, elapsed REAL, batch TEXT,
  owner TEXT, heartbeat REAL, created REAL NOT NULL, updated REAL NOT NULL);
CREATE TABLE IF NOT EXISTS chunks(
  job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE, position INTEGER NOT NULL, text TEXT NOT NULL, pause TEXT NOT NULL,
  start REAL, slot REAL, status TEXT NOT NULL DEFAULT 'pending', seed INTEGER, path TEXT, duration REAL, metrics TEXT NOT NULL DEFAULT '{}', PRIMARY KEY(job_id, position));
CREATE TABLE IF NOT EXISTS dictionary(term TEXT PRIMARY KEY, spoken TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS ratings(
  id TEXT PRIMARY KEY, created REAL NOT NULL, sentence TEXT NOT NULL, engine TEXT NOT NULL, path TEXT NOT NULL, scores TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS jobs_created ON jobs(created DESC);
"""
_JSON = {"options", "analysis", "settings", "metrics", "scores"}


def new_id() -> str:
    return uuid.uuid4().hex[:12]


def _row(r):
    return {k: (json.loads(r[k]) if k in _JSON and r[k] is not None else r[k]) for k in r.keys()}


class Database:
    def __init__(self, path: Path):
        self.path, self._local = path, threading.local()
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    @property
    def conn(self) -> sqlite3.Connection:
        c = getattr(self._local, "conn", None)
        if c is None:
            c = sqlite3.connect(self.path, timeout=30)
            c.row_factory = sqlite3.Row
            c.execute("PRAGMA journal_mode=WAL")
            c.execute("PRAGMA foreign_keys=ON")
            self._local.conn = c
        return c

    def all(self, sql, *args):
        return [_row(r) for r in self.conn.execute(sql, args)]

    def one(self, sql, *args):
        r = self.conn.execute(sql, args).fetchone()
        return _row(r) if r else None

    def run(self, sql, *args) -> int:
        with self.conn as c:
            return c.execute(sql, args).rowcount

    def insert(self, table, **f):
        f = {k: json.dumps(v, ensure_ascii=False) if k in _JSON else v for k, v in f.items()}
        self.run(f"INSERT INTO {table}({','.join(f)}) VALUES({','.join('?' * len(f))})", *f.values())

    def update(self, table, where: dict, **f):
        """Column and table names come from this program, never from user input."""
        f = {k: json.dumps(v, ensure_ascii=False) if k in _JSON else v for k, v in f.items()}
        return self.run(f"UPDATE {table} SET {','.join(k + '=?' for k in f)} WHERE {' AND '.join(k + '=?' for k in where)}", *f.values(), *where.values())

    def setting(self, key, default=None):
        r = self.one("SELECT value FROM settings WHERE key=?", key)
        return json.loads(r["value"]) if r else default

    def set_setting(self, key, value):
        self.run("INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", key, json.dumps(value, ensure_ascii=False))

    def touch(self, table, id_, **f):
        return self.update(table, {"id": id_}, updated=time.time(), **f)
