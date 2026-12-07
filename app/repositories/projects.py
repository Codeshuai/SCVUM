"""SQLite repository for project copies, sessions and review state."""
import hashlib
import json
import sqlite3
import threading
import time
from pathlib import Path

TTL = 24 * 3600


def digest(data):
    return hashlib.sha256(data).hexdigest()


class Store:
    def __init__(self, directory):
        Path(directory).mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.db = sqlite3.connect(str(Path(directory) / 'apipilot.sqlite3'), check_same_thread=False)
        self.db.execute('PRAGMA foreign_keys=ON')
        self.db.execute('PRAGMA secure_delete=ON')
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.executescript('''
            CREATE TABLE IF NOT EXISTS sessions (id TEXT PRIMARY KEY, authorized INTEGER, expires REAL);
            CREATE TABLE IF NOT EXISTS projects (id TEXT PRIMARY KEY, owner TEXT, created REAL, state TEXT);
            CREATE TABLE IF NOT EXISTS files (
                project TEXT REFERENCES projects(id) ON DELETE CASCADE,
                path TEXT, content BLOB, PRIMARY KEY(project, path));
        ''')
        self.db.commit()
        self.cleanup()
        for (state,) in self.db.execute('SELECT state FROM projects').fetchall():
            project = json.loads(state)
            if project.get('job', {}).get('status') in ('queued', 'running'):
                project['job'].update(status='interrupted', message='Server restarted; please run detection again.')
                self.save(project)

    def cleanup(self):
        with self.lock, self.db:
            cutoff = time.time() - TTL
            # Active jobs are retained until they finish, even at the expiry boundary.
            for pid, state in self.db.execute('SELECT id,state FROM projects WHERE created < ?', (cutoff,)).fetchall():
                if json.loads(state).get('job', {}).get('status') not in ('queued', 'running'):
                    self.db.execute('DELETE FROM projects WHERE id=?', (pid,))
            self.db.execute('DELETE FROM sessions WHERE expires < ?', (time.time(),))

    def session(self, owner, authorize=False):
        with self.lock, self.db:
            row = self.db.execute('SELECT authorized,expires FROM sessions WHERE id=?', (owner,)).fetchone()
            authorized = authorize or bool(row and row[0] and row[1] > time.time())
            self.db.execute('INSERT OR REPLACE INTO sessions VALUES (?,?,?)', (owner, int(authorized), time.time() + TTL))
            return authorized

    def get(self, pid, owner=None):
        with self.lock:
            row = self.db.execute('SELECT owner,state FROM projects WHERE id=?', (pid,)).fetchone()
            if not row or (owner is not None and row[0] != owner):
                raise KeyError(pid)
            return json.loads(row[1])

    def save(self, project):
        with self.lock, self.db:
            self.db.execute('UPDATE projects SET state=? WHERE id=?',
                            (json.dumps(project, ensure_ascii=False), project['id']))

    def create(self, project, owner, files):
        with self.lock, self.db:
            owned = [json.loads(row[0]) for row in self.db.execute(
                'SELECT state FROM projects WHERE owner=?', (owner,)).fetchall()]
            # The built-in catalog project is not a user upload. Keep the original
            # upload quota while still counting it toward overall service capacity.
            if not project.get('builtin_case') and sum(not p.get('builtin_case') for p in owned) >= 3:
                raise ValueError('Each session can keep at most 3 projects; please delete an existing project first.')
            if self.db.execute('SELECT count(*) FROM projects').fetchone()[0] >= 50:
                raise ValueError('Server project capacity is full; please contact the administrator.')
            self.db.execute('INSERT INTO projects VALUES (?,?,?,?)',
                            (project['id'], owner, time.time(), json.dumps(project, ensure_ascii=False)))
            self.db.executemany('INSERT INTO files VALUES (?,?,?)',
                                [(project['id'], path, data) for path, data in files])

    def replace_files(self, project, files):
        """Explicitly reload one owned template copy, atomically with its results."""
        with self.lock, self.db:
            self.db.execute('DELETE FROM files WHERE project=?', (project['id'],))
            self.db.executemany('INSERT INTO files VALUES (?,?,?)',
                                [(project['id'], path, data) for path, data in files])
            self.db.execute('UPDATE projects SET state=? WHERE id=?',
                            (json.dumps(project, ensure_ascii=False), project['id']))

    def projects(self, owner):
        with self.lock:
            return [json.loads(row[0]) for row in self.db.execute(
                'SELECT state FROM projects WHERE owner=? ORDER BY created DESC', (owner,)).fetchall()]

    def content(self, pid, path):
        with self.lock:
            row = self.db.execute('SELECT content FROM files WHERE project=? AND path=?', (pid, path)).fetchone()
            if row is None:
                raise KeyError(path)
            return row[0]

    def all_files(self, pid):
        with self.lock:
            return self.db.execute('SELECT path,content FROM files WHERE project=? ORDER BY path', (pid,)).fetchall()

    def update_content(self, project, path, expected_hash, updated):
        """Atomically update one file together with its invalidated project state."""
        with self.lock, self.db:
            previous = self.content(project['id'], path)
            if digest(previous) != expected_hash:
                raise ValueError('File was updated by another operation.')
            self.db.execute('UPDATE files SET content=? WHERE project=? AND path=?',
                            (updated, project['id'], path))
            self.db.execute('UPDATE projects SET state=? WHERE id=?',
                            (json.dumps(project, ensure_ascii=False), project['id']))

    def accept(self, project, path, proposal):
        with self.lock, self.db:
            previous = self.content(project['id'], path)
            if digest(previous) != proposal['base_hash']:
                raise ValueError('File has changed; please regenerate the proposal.')
            bom = b'\xef\xbb\xbf' if previous.startswith(b'\xef\xbb\xbf') else b''
            updated = bom + proposal['modified'].encode('utf-8')
            self.db.execute('UPDATE files SET content=? WHERE project=? AND path=?', (updated, project['id'], path))
            proposal['status'] = 'accepted'
            for item in project['findings']:
                if item['file'] == path:
                    item['status'] = 'accepted'
            for entry in project['files']:
                if entry['path'] == path:
                    entry['size'] = len(updated)
            self.db.execute('UPDATE projects SET state=? WHERE id=?', (json.dumps(project, ensure_ascii=False), project['id']))

    def delete(self, pid):
        with self.lock, self.db:
            self.db.execute('DELETE FROM projects WHERE id=?', (pid,))
