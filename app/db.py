"""
Lớp truy cập cơ sở dữ liệu mỏng, chạy được với SQLite (mặc định) hoặc PostgreSQL.

  DATABASE_URL=sqlite:///instance/tamsoat.db                 (mặc định)
  DATABASE_URL=postgresql://user:pass@host:5432/tamsoat      (cần: pip install psycopg2-binary)

SQL viết với dấu hỏi (?) làm tham số; khi chạy PostgreSQL sẽ tự đổi thành %s.
"""
import os
import sqlite3
from datetime import datetime, timezone

from flask import current_app, g


def now_iso():
    return datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id {PK},
    username TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'user',
    code TEXT NOT NULL UNIQUE,
    full_name TEXT,
    email TEXT,
    phone TEXT,
    is_active INTEGER NOT NULL DEFAULT 1,
    must_change_pw INTEGER NOT NULL DEFAULT 0,
    device_token TEXT UNIQUE,
    birth_year INTEGER,
    male INTEGER,
    height_cm DOUBLE PRECISION,
    weight_kg DOUBLE PRECISION,
    sbp DOUBLE PRECISION,
    dm INTEGER,
    htn INTEGER,
    notes TEXT,
    is_synthetic INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS intake_runs (
    sid TEXT PRIMARY KEY, user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    clinical TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS measurements (
    id {PK},
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    measured_at TEXT NOT NULL,
    source TEXT NOT NULL,
    status TEXT NOT NULL,
    session_id TEXT,
    sqi DOUBLE PRECISION,
    features TEXT NOT NULL,
    auto_class INTEGER,
    p_cvd DOUBLE PRECISION,
    af_flag INTEGER NOT NULL DEFAULT 0,
    level TEXT,
    result TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_meas_user_time ON measurements(user_id, measured_at);
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT
);
CREATE TABLE IF NOT EXISTS sheet_sessions (
    session_id TEXT PRIMARY KEY,
    code TEXT,
    n_rows INTEGER,
    t_max DOUBLE PRECISION,
    phases TEXT,
    first_seen_at TEXT NOT NULL,
    last_change_at TEXT NOT NULL,
    state TEXT NOT NULL,
    detail TEXT,
    user_id INTEGER,
    measurement_id INTEGER,
    data_changed INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS notifications (
    id {PK},
    created_at TEXT NOT NULL,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    measurement_id INTEGER REFERENCES measurements(id) ON DELETE CASCADE,
    session_id TEXT,
    severity INTEGER NOT NULL DEFAULT 0,
    level TEXT,
    body TEXT NOT NULL,
    ack_at TEXT,
    ack_by TEXT
);
CREATE INDEX IF NOT EXISTS ix_notif_created ON notifications(created_at);
CREATE TABLE IF NOT EXISTS chat_messages (
    id {PK},
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    author TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_chat_user ON chat_messages(user_id, id);
CREATE TABLE IF NOT EXISTS audit_log (
    id {PK},
    ts TEXT NOT NULL,
    actor TEXT,
    action TEXT NOT NULL,
    detail TEXT
);
"""


class Database:
    def __init__(self, url):
        self.url = url
        self.kind = 'pg' if url.startswith(('postgres://', 'postgresql://')) else 'sqlite'
        if self.kind == 'pg':
            import psycopg2
            import psycopg2.extras
            self.conn = psycopg2.connect(url, cursor_factory=psycopg2.extras.RealDictCursor)
        else:
            path = url.replace('sqlite:///', '', 1)
            os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
            # timeout + WAL: luồng đồng bộ nền và các yêu cầu web cùng ghi/đọc mà không khóa nhau
            self.conn = sqlite3.connect(path, timeout=20, check_same_thread=False)
            self.conn.row_factory = sqlite3.Row
            self.conn.execute('PRAGMA foreign_keys=ON')
            self.conn.execute('PRAGMA journal_mode=WAL')

    def _sql(self, sql):
        return sql.replace('?', '%s') if self.kind == 'pg' else sql

    def execute(self, sql, params=()):
        cur = self.conn.cursor()
        cur.execute(self._sql(sql), tuple(params))
        return cur

    def query(self, sql, params=()):
        return [dict(r) for r in self.execute(sql, params).fetchall()]

    def one(self, sql, params=()):
        r = self.execute(sql, params).fetchone()
        return dict(r) if r else None

    def scalar(self, sql, params=()):
        r = self.one(sql, params)
        return next(iter(r.values())) if r else None

    def insert(self, table, row):
        cols = ', '.join(row)
        marks = ', '.join('?' for _ in row)
        if self.kind == 'pg':
            return self.execute(f'INSERT INTO {table} ({cols}) VALUES ({marks}) RETURNING id', row.values()).fetchone()['id']
        return self.execute(f'INSERT INTO {table} ({cols}) VALUES ({marks})', row.values()).lastrowid

    def update(self, table, row_id, row):
        sets = ', '.join(f'{c} = ?' for c in row)
        self.execute(f'UPDATE {table} SET {sets} WHERE id = ?', [*row.values(), row_id])

    def create_schema(self):
        pk = 'SERIAL PRIMARY KEY' if self.kind == 'pg' else 'INTEGER PRIMARY KEY AUTOINCREMENT'
        for stmt in SCHEMA.format(PK=pk).split(';'):
            if stmt.strip():
                self.execute(stmt)
        self.conn.commit()
        # nâng cấp CSDL tạo bởi các phiên bản trước
        self.ensure_column('sheet_sessions', 'sqi_report', 'TEXT')
        self.ensure_column('sheet_sessions', 'on_sheet', 'INTEGER DEFAULT 1')
        self.ensure_column('sheet_sessions', 'sample_hash', 'TEXT')
        self.ensure_column('sheet_sessions', 'demo_source', 'TEXT')
        self.ensure_column('measurements', 'session_id', 'TEXT')
        self.ensure_column('users', 'patient_no', 'INTEGER')
        self.ensure_column('users', 'origin', "TEXT NOT NULL DEFAULT 'admin'")
        self.ensure_column('users', 'can_login', 'INTEGER NOT NULL DEFAULT 1')
        self.try_execute('CREATE INDEX IF NOT EXISTS ix_meas_session ON measurements(user_id, session_id)')
        # một phiên trên Google Sheet chỉ được nhập một lần, kể cả khi nhiều tiến trình cùng đồng bộ
        self.try_execute('CREATE UNIQUE INDEX IF NOT EXISTS ux_meas_session_id ON measurements(session_id) WHERE session_id IS NOT NULL')
        self.try_execute('CREATE UNIQUE INDEX IF NOT EXISTS ux_users_patient_no ON users(patient_no) WHERE patient_no IS NOT NULL')
        # Bảo toàn hồ sơ, lịch sử đo và số thứ tự đã cấp khi nâng cấp.
        for row in self.query("SELECT id,patient_no,full_name FROM users WHERE role='user' AND patient_no BETWEEN 1 AND 9"):
            n = row['patient_no']
            if row['full_name'] == f'Người bệnh {n}':
                self.update('users', row['id'], {'full_name': f'Người bệnh {n:02d}'})
        self.conn.commit()

    def commit(self):
        self.conn.commit()

    def rollback(self):
        self.conn.rollback()

    def has_column(self, table, col):
        try:
            self.execute(f'SELECT {col} FROM {table} LIMIT 1')
            return True
        except Exception:
            self.conn.rollback()
            return False

    def ensure_column(self, table, col, decl):
        if not self.has_column(table, col):
            self.execute(f'ALTER TABLE {table} ADD COLUMN {col} {decl}')
            self.conn.commit()

    def try_execute(self, sql):
        """Chạy câu lệnh nâng cấp CSDL; bỏ qua nếu thất bại (ví dụ dữ liệu cũ trùng khóa)."""
        try:
            self.execute(sql)
            self.conn.commit()
            return True
        except Exception:
            self.conn.rollback()
            return False

    def close(self, rollback=False):
        try:
            self.conn.rollback() if rollback else self.conn.commit()
        finally:
            self.conn.close()


def get_db():
    if 'db' not in g:
        g.db = Database(current_app.config['DATABASE_URL'])
    return g.db


def close_db(exc=None):
    db = g.pop('db', None)
    if db is not None:
        db.close(rollback=exc is not None)


def audit(action, detail='', actor=None):
    get_db().insert('audit_log', dict(ts=now_iso(), actor=actor, action=action, detail=str(detail)[:500]))


def purge_bad_signal(db):
    """
    Loại các phiên tín hiệu kém khỏi dữ liệu (một lần, cho CSDL của phiên bản trước): xóa lần đo "cần đo lại" và thông
    báo của chúng, phiên trên sheet chuyển sang "Loại – tín hiệu kém", xóa người bệnh tự tạo không còn lần đo nào
    (kể cả người được tạo sẵn cho phiên đang đo), rồi đánh số lại Người bệnh 1, 2, 3…
    Trả về (số lần đo bị xóa, số người bệnh bị xóa).
    """
    from .services import renumber_patients
    bad = db.query("SELECT id, session_id FROM measurements WHERE status != 'ok'")
    for m in bad:
        db.execute('DELETE FROM notifications WHERE measurement_id = ?', [m['id']])
        db.execute('DELETE FROM measurements WHERE id = ?', [m['id']])
        if m['session_id']:
            db.execute("UPDATE sheet_sessions SET state = 'rejected', measurement_id = NULL, user_id = NULL "
                       "WHERE session_id = ?", [m['session_id']])
    db.execute("UPDATE sheet_sessions SET state = 'rejected' WHERE state = 'retake'")
    empty = db.query("""SELECT id FROM users WHERE role = 'user' AND origin = 'gsheet'
                        AND NOT EXISTS (SELECT 1 FROM measurements m WHERE m.user_id = users.id)""")
    for u in empty:
        db.execute('DELETE FROM notifications WHERE user_id = ?', [u['id']])
        db.execute('UPDATE sheet_sessions SET user_id = NULL WHERE user_id = ?', [u['id']])
        db.execute('DELETE FROM users WHERE id = ?', [u['id']])
    renumber_patients(db)
    return len(bad), len(empty)
