"""Bind each new Sheet run to a stable user id and a clinical snapshot."""
import json
import re
import secrets
from .db import now_iso
from .services import PROFILE_FIELDS

RESERVED=re.compile(r'DO-[A-F0-9]{16}',re.I)

def issue(db,u):
    sid='DO-'+secrets.token_hex(8).upper()
    db.execute('INSERT INTO intake_runs (sid,user_id,clinical,created_at) VALUES (?,?,?,?)',
               [sid,u['id'],json.dumps({k:u.get(k) for k in PROFILE_FIELDS}),now_iso()])
    return sid

def resolve(db,sid):
    if not RESERVED.fullmatch(sid): return None
    return db.one("""SELECT r.*,u.code FROM intake_runs r JOIN users u ON u.id=r.user_id
                     WHERE r.sid=? AND u.role='user' AND u.is_active=1 AND u.is_synthetic=0""",[sid])
