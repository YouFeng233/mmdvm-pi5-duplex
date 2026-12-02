"""Password authentication and bounded sessions; no default account."""
import hashlib
import hmac
import re
import secrets
import sqlite3
import threading
import time

class AuthError(ValueError):
    pass

class Auth:
    def __init__(self, path, clock=time.time):
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.db.execute("CREATE TABLE IF NOT EXISTS users (name TEXT PRIMARY KEY, salt TEXT NOT NULL, password TEXT NOT NULL)")
        self.db.execute("CREATE TABLE IF NOT EXISTS sessions (digest TEXT PRIMARY KEY, name TEXT NOT NULL, csrf TEXT NOT NULL, created REAL NOT NULL, touched REAL NOT NULL)")
        # A daemon restart invalidates browser sessions.
        self.db.execute("DELETE FROM sessions")
        self.db.commit()
        self.lock = threading.RLock()
        self.clock = clock
        self.failures = {}
        self.dummy_salt = secrets.token_bytes(16)
    @staticmethod
    def derive(password, salt):
        return hashlib.scrypt(password.encode(), salt=salt, n=32768, r=8, p=1, maxmem=67108864, dklen=32).hex()
    def needs_setup(self):
        with self.lock:
            return not self.db.execute("SELECT 1 FROM users LIMIT 1").fetchone()
    def bootstrap(self, name, password):
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_-]{3,32}", name):
            raise AuthError("账号须为 3–32 个字母、数字、下划线或连字符")
        if not isinstance(password, str) or not 12 <= len(password) <= 256:
            raise AuthError("密码须为 12–256 个字符")
        salt = secrets.token_bytes(16)
        hashed = self.derive(password, salt)
        with self.lock:
            if not self.needs_setup():
                raise AuthError("管理员已创建")
            self.db.execute("INSERT INTO users VALUES (?,?,?)", (name, salt.hex(), hashed))
            self.db.commit()
    def login(self, name, password, peer):
        if not isinstance(name, str) or not isinstance(password, str) or len(name) > 32 or len(password) > 256:
            raise AuthError("账号或密码错误")
        with self.lock:
            now = self.clock()
            self.failures = {k: [t for t in v if now - t < 300] for k, v in self.failures.items() if any(now - t < 300 for t in v)}
            if len(self.failures.get(peer, [])) >= 5:
                raise AuthError("尝试过多，请在五分钟后重试")
            row = self.db.execute("SELECT salt,password FROM users WHERE name=?", (name,)).fetchone()
            salt = bytes.fromhex(row[0]) if row else self.dummy_salt
            candidate = self.derive(password, salt)
            if not row or not hmac.compare_digest(candidate, row[1]):
                if len(self.failures) > 2048:
                    self.failures.clear()
                self.failures.setdefault(peer, []).append(now)
                raise AuthError("账号或密码错误")
            self.failures.pop(peer, None)
            token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
            self.db.execute("DELETE FROM sessions WHERE created < ? OR touched < ?", (now - 28800, now - 1800))
            self.db.execute("INSERT INTO sessions VALUES (?,?,?,?,?)", (hashlib.sha256(token.encode()).hexdigest(), name, csrf, now, now))
            self.db.commit()
            return token, csrf
    def session(self, token):
        if not token or len(token) > 128:
            return None
        digest = hashlib.sha256(token.encode()).hexdigest()
        with self.lock:
            row = self.db.execute("SELECT name,csrf,created,touched FROM sessions WHERE digest=?", (digest,)).fetchone()
            now = self.clock()
            if not row or now - row[2] > 28800 or now - row[3] > 1800:
                return None
            self.db.execute("UPDATE sessions SET touched=? WHERE digest=?", (now, digest))
            self.db.commit()
            return {"name": row[0], "csrf": row[1]}
    def logout(self, token):
        with self.lock:
            self.db.execute("DELETE FROM sessions WHERE digest=?", (hashlib.sha256(token.encode()).hexdigest(),))
            self.db.commit()
