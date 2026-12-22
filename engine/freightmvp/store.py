"""بخش ۲-۲، ۴-۴ و ۱۱: پایگاه داده SQLite، بایگانی خام تغییرناپذیر (WORM) و لاگ ممیزی زنجیره‌ای."""
import json
import os
import sqlite3
from contextlib import contextmanager
import stat
import threading

from .util import utcnow, iso, sha256_hex, jdump, jload

SCHEMA = """
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS sources(
  source_id TEXT PRIMARY KEY, name TEXT, tier TEXT, url_pattern TEXT, access_method TEXT, owner TEXT,
  status TEXT DEFAULT 'unverified', terms_url TEXT, legal_reviewed_at TEXT, responsible TEXT,
  alpha REAL, beta REAL, verified_n REAL DEFAULT 0, fake_n REAL DEFAULT 0, reviewed_n REAL DEFAULT 0,
  evidence_n INTEGER DEFAULT 0, importance REAL DEFAULT 1.0, lambda_hat REAL, visits_n INTEGER DEFAULT 0,
  changes_n INTEGER DEFAULT 0, mean_interval_h REAL, last_visit TEXT, next_visit TEXT, etag TEXT,
  last_modified TEXT, content_hash TEXT, notes TEXT);
CREATE TABLE IF NOT EXISTS publishers(
  publisher_id TEXT PRIMARY KEY, source_id TEXT, verified_n REAL DEFAULT 0, fake_n REAL DEFAULT 0,
  reviewed_n REAL DEFAULT 0, broker_n REAL DEFAULT 0, first_seen TEXT);
CREATE TABLE IF NOT EXISTS raw_snapshots(
  snapshot_id TEXT PRIMARY KEY, source_id TEXT, url TEXT, fetched_at TEXT, published_at TEXT, sha256 TEXT,
  storage_uri TEXT, status_code INTEGER, headers_json TEXT, kind TEXT);
CREATE TABLE IF NOT EXISTS evidence(
  evidence_id TEXT PRIMARY KEY, snapshot_id TEXT, source_id TEXT, publisher_id TEXT, tier TEXT, url TEXT,
  lang TEXT, text TEXT, norm_text TEXT, title TEXT, fields_json TEXT, class TEXT, class_json TEXT,
  status TEXT DEFAULT 'new', simhash TEXT, phones TEXT, meta_json TEXT, published_at TEXT, created_at TEXT,
  rule_conf REAL, rejected_json TEXT, llm_used INTEGER DEFAULT 0, international INTEGER, iran_related INTEGER);
CREATE INDEX IF NOT EXISTS ix_ev_status ON evidence(status);
CREATE INDEX IF NOT EXISTS ix_ev_pub ON evidence(published_at);
CREATE TABLE IF NOT EXISTS opportunities(
  opp_id TEXT PRIMARY KEY, kind TEXT DEFAULT 'demand', evidence_ids_json TEXT, fields_json TEXT,
  n_independent INTEGER, r_source REAL, v_issuer REAL, completeness REAL, consistency REAL, risk_n INTEGER,
  p_valid REAL, freshness REAL, value REAL, score REAL, status TEXT, route TEXT, label TEXT, explanation TEXT,
  components_json TEXT, sanctions TEXT, sanctions_json TEXT, risk_flags_json TEXT, checks_json TEXT,
  violations_json TEXT, international INTEGER, iran_related INTEGER, model_version TEXT, rules_version TEXT,
  weights_version TEXT, first_seen TEXT, created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS organizations(
  national_id TEXT PRIMARY KEY, name TEXT, name_latin TEXT, verified_level TEXT, official_phones TEXT,
  official_emails TEXT, domain TEXT, codal_member INTEGER DEFAULT 0, chamber_member INTEGER DEFAULT 0,
  domain_age_years REAL DEFAULT 0, source TEXT);
CREATE TABLE IF NOT EXISTS verifications(
  id INTEGER PRIMARY KEY AUTOINCREMENT, opp_id TEXT, check_type TEXT, result TEXT, evidence_uri TEXT, checked_at TEXT);
CREATE TABLE IF NOT EXISTS feedback(
  id INTEGER PRIMARY KEY AUTOINCREMENT, opp_id TEXT, label TEXT, reviewer TEXT, notes TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS audit_log(
  entry_id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, actor TEXT, action TEXT, payload TEXT,
  payload_hash TEXT, prev_hash TEXT, hash TEXT);
CREATE TABLE IF NOT EXISTS review_pairs(a TEXT, b TEXT, sim REAL, created_at TEXT, PRIMARY KEY(a, b));
CREATE TABLE IF NOT EXISTS phone_first_seen(phone TEXT PRIMARY KEY, first_seen TEXT);
CREATE TABLE IF NOT EXISTS telegram_channels(
  username TEXT PRIMARY KEY, ref TEXT, title TEXT, kind TEXT, status TEXT DEFAULT 'new', max_id INTEGER,
  min_id INTEGER, upd_hi INTEGER, upd_cursor INTEGER, reached_start INTEGER DEFAULT 0, posts_n INTEGER DEFAULT 0,
  cargo_n INTEGER DEFAULT 0, first_post_at TEXT, last_post_at TEXT, last_update_at TEXT, last_error TEXT,
  last_run_new INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS telegram_posts(
  channel TEXT, msg_id INTEGER, date TEXT, text TEXT, views INTEGER, forwarded_from TEXT, author TEXT,
  reply_to INTEGER, edited INTEGER DEFAULT 0, edit_date TEXT, hashtags TEXT, links TEXT, media TEXT,
  prev_text TEXT, fetched_at TEXT, sha256 TEXT, is_cargo INTEGER DEFAULT 0, cls TEXT, fields_json TEXT,
  lang TEXT, international INTEGER, iran_related INTEGER, run_id TEXT, PRIMARY KEY(channel, msg_id));
CREATE TABLE IF NOT EXISTS alerts_sent(
  opp_id TEXT, channel TEXT, kind TEXT, sent_at TEXT, PRIMARY KEY(opp_id, channel, kind));
CREATE TABLE IF NOT EXISTS alert_errors(id INTEGER PRIMARY KEY AUTOINCREMENT, channel TEXT, error TEXT, at TEXT);
CREATE TABLE IF NOT EXISTS shipments(company TEXT, date TEXT, mode TEXT, tons REAL, source TEXT);
CREATE TABLE IF NOT EXISTS events(
  id TEXT PRIMARY KEY, company TEXT, company_key TEXT, type TEXT, rung INTEGER, date TEXT, direction TEXT,
  source TEXT, payload TEXT);
CREATE TABLE IF NOT EXISTS codal_monthly(
  company TEXT, company_key TEXT, period TEXT, export_ton REAL, domestic_ton REAL, production_ton REAL,
  export_amount REAL, rawmat_import_ton REAL, rawmat_import_amount REAL, version TEXT, imported_at TEXT,
  PRIMARY KEY(company_key, period));
CREATE TABLE IF NOT EXISTS model_versions(
  version TEXT PRIMARY KEY, kind TEXT, params_json TEXT, metrics_json TEXT, created_at TEXT, active INTEGER DEFAULT 0, notes TEXT);
CREATE TABLE IF NOT EXISTS daily_top(day TEXT, opp_id TEXT, max_score REAL, route TEXT, PRIMARY KEY(day, opp_id));
CREATE TABLE IF NOT EXISTS api_cache(key TEXT PRIMARY KEY, url TEXT, body BLOB, status INTEGER, fetched_at TEXT, expires TEXT);
CREATE TABLE IF NOT EXISTS ime_trades(
  day TEXT, symbol TEXT, commodity TEXT, producer TEXT, hall TEXT, volume_ton REAL, price REAL, delivery TEXT,
  is_export INTEGER, contract TEXT, raw TEXT, PRIMARY KEY(day, symbol, producer, hall));
CREATE TABLE IF NOT EXISTS llm_cache(req_hash TEXT PRIMARY KEY, model TEXT, prompt_version TEXT, response TEXT, at TEXT);
"""


# v2.6.1: نمایه‌های پرسش‌های پرتکرار (پردازش، صف بررسی، پروفایل تماس، بازدهی کانال)
INDEXES = """
CREATE INDEX IF NOT EXISTS ix_ev_pubr ON evidence(publisher_id, published_at);
CREATE INDEX IF NOT EXISTS ix_ev_src ON evidence(source_id);
CREATE INDEX IF NOT EXISTS ix_ev_phones ON evidence(phones);
CREATE INDEX IF NOT EXISTS ix_ev_status_pub ON evidence(status, published_at);
CREATE INDEX IF NOT EXISTS ix_opp_route ON opportunities(kind, route, status, score);
CREATE INDEX IF NOT EXISTS ix_opp_created ON opportunities(created_at);
CREATE INDEX IF NOT EXISTS ix_tgp_date ON telegram_posts(channel, date);
CREATE INDEX IF NOT EXISTS ix_fb_opp ON feedback(opp_id);
CREATE INDEX IF NOT EXISTS ix_raw_sha ON raw_snapshots(sha256);
"""


class Store:
    def __init__(self, db_path: str, archive_dir: str):
        os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)
        os.makedirs(archive_dir, exist_ok=True)
        self.db_path, self.archive_dir = db_path, archive_dir
        self.lock = threading.RLock()
        self.db = sqlite3.connect(db_path, check_same_thread=False, timeout=30)
        self.db.row_factory = sqlite3.Row
        self._defer = 0
        for pr in ("PRAGMA journal_mode=WAL", "PRAGMA synchronous=NORMAL", "PRAGMA busy_timeout=30000",
                   "PRAGMA temp_store=MEMORY"):
            try:      # v2.6.1: WAL = خواندن همزمان رابط وب هنگام نوشتن جمع‌آور؛ روی فایل‌سیستم شبکه‌ای ممکن است پشتیبانی نشود
                self.db.execute(pr)
            except sqlite3.DatabaseError:
                pass
        self.db.executescript(SCHEMA)
        self._migrate()
        self.db.executescript(INDEXES)
        # v2.6.1: همه جدول‌ها یک‌بار و بیرون از هر تراکنش ساخته می‌شوند
        from .crm import SCHEMA as CRM_SCHEMA
        from .digest import SCHEMA as DIGEST_SCHEMA
        from .auth import SCHEMA as AUTH_SCHEMA
        from .ocr import SCHEMA as OCR_SCHEMA
        from .bot import SCHEMA as BOT_SCHEMA
        self.db.executescript(CRM_SCHEMA + DIGEST_SCHEMA + AUTH_SCHEMA + OCR_SCHEMA + BOT_SCHEMA)
        self.db.commit()
        if not self.get_meta("installed_at"):
            self.set_meta("installed_at", iso(utcnow()))

    @classmethod
    def from_cfg(cls, cfg):
        return cls(cfg["paths"]["db"], cfg["paths"]["archive"])

    def _migrate(self):
        """ستونهای عکس فوری ویژگیها در لحظه برچسب (برای یادگیری بدون نشت و سنجش کالیبراسیون)."""
        cols = {r["name"] for r in self.q("PRAGMA table_info(feedback)")}
        for c, t in (("features_json", "TEXT"), ("p_at_label", "REAL"), ("route_at_label", "TEXT"),
                     ("age_days", "REAL"), ("mode", "TEXT"), ("score_at_label", "REAL")):
            if c not in cols:
                self.x(f"ALTER TABLE feedback ADD COLUMN {c} {t}")
        # v2.6: نوع پست اعلام بار و شمار مسیرها؛ منشأ ورود (kashf_import / web / api)
        cols = {r["name"] for r in self.q("PRAGMA table_info(telegram_posts)")}
        for c, t in (("post_kind", "TEXT"), ("segments_n", "INTEGER"), ("intl_reason", "TEXT"), ("origin_src", "TEXT"),
                     ("intl_segments", "INTEGER")):
            if c not in cols:
                self.x(f"ALTER TABLE telegram_posts ADD COLUMN {c} {t}")
        cols = {r["name"] for r in self.q("PRAGMA table_info(telegram_channels)")}
        for c, t in (("section", "TEXT"), ("category", "TEXT"), ("lang_country", "TEXT"), ("list_type", "TEXT"),
                     ("members_listed", "INTEGER"), ("discovery_src", "TEXT"), ("note", "TEXT"), ("priority", "TEXT")):
            if c not in cols:
                self.x(f"ALTER TABLE telegram_channels ADD COLUMN {c} {t}")

    # ---------------------------------------------------------- پایه
    def q(self, sql, args=()):
        with self.lock:
            return [dict(r) for r in self.db.execute(sql, args).fetchall()]

    def one(self, sql, args=()):
        r = self.q(sql, args)
        return r[0] if r else None

    def x(self, sql, args=()):
        with self.lock:
            cur = self.db.execute(sql, args)
            if not self._defer:
                self.db.commit()
            return cur

    def xmany(self, sql, rows):
        with self.lock:
            cur = self.db.executemany(sql, rows)
            if not self._defer:
                self.db.commit()
            return cur

    @contextmanager
    def batch(self):
        """تراکنش یکجا: درون آن x() کامیت نمی‌کند (۱۰ تا ۵۰ برابر سریع‌تر برای ورود انبوه)؛ خطا → rollback."""
        with self.lock:
            self._defer += 1
            try:
                yield self
            except BaseException:
                self._defer -= 1
                if not self._defer:
                    self.db.rollback()
                raise
            self._defer -= 1
            if not self._defer:
                self.db.commit()

    def upsert(self, table, row: dict, key):
        keys = [key] if isinstance(key, str) else list(key)
        cols = list(row)
        sets = ",".join(f"{c}=excluded.{c}" for c in cols if c not in keys) or f"{keys[0]}=excluded.{keys[0]}"
        sql = (f"INSERT INTO {table}({','.join(cols)}) VALUES({','.join('?' * len(cols))}) "
               f"ON CONFLICT({','.join(keys)}) DO UPDATE SET {sets}")
        self.x(sql, [row[c] for c in cols])

    def get_meta(self, k, default=None):
        r = self.one("SELECT value FROM meta WHERE key=?", (k,))
        return r["value"] if r else default

    def set_meta(self, k, v):
        self.upsert("meta", {"key": k, "value": v if isinstance(v, str) else jdump(v)}, "key")

    # ---------------------------------------------------------- بایگانی خام
    def archive_raw(self, source_id, url, payload: bytes, published_at=None, kind="page", status=200, headers=None):
        sha = sha256_hex(payload)
        rel = os.path.join(sha[:2], sha[2:4], sha + ".bin")
        path = os.path.join(self.archive_dir, rel)
        if not os.path.exists(path):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            tmp = path + ".tmp"
            with open(tmp, "wb") as f:
                f.write(payload)
                f.flush()
                if not self._defer:   # در تراکنش یکجا نقطه پایداری همان commit پایانی است؛ ورود دوباره idempotent است
                    try:
                        os.fsync(f.fileno())
                    except Exception:  # برخی فایل‌سیستم‌ها/محیط‌ها fsync ندارند
                        pass
            os.replace(tmp, path)
            os.chmod(path, stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)  # فقط خواندنی (WORM محلی)
        sid = "SN-" + sha256_hex(f"{source_id}|{url}|{sha}")[:20]
        self.x("INSERT OR IGNORE INTO raw_snapshots VALUES(?,?,?,?,?,?,?,?,?,?)",
               (sid, source_id, url, iso(utcnow()), iso(published_at), sha, "file://" + rel, status,
                jdump(headers or {}), kind))
        return sid, sha

    def read_raw(self, snapshot_id) -> bytes:
        r = self.one("SELECT * FROM raw_snapshots WHERE snapshot_id=?", (snapshot_id,))
        if not r:
            raise KeyError(snapshot_id)
        with open(os.path.join(self.archive_dir, r["storage_uri"].replace("file://", "")), "rb") as f:
            data = f.read()
        if sha256_hex(data) != r["sha256"]:
            raise ValueError(f"دست‌خوردگی نسخه خام {snapshot_id}: هش منطبق نیست")
        return data

    def verify_archive(self):
        bad, n = [], 0
        for r in self.q("SELECT snapshot_id FROM raw_snapshots"):
            n += 1
            try:
                self.read_raw(r["snapshot_id"])
            except (ValueError, OSError, KeyError) as e:
                bad.append((r["snapshot_id"], str(e)))
        return n, bad

    # ---------------------------------------------------------- ممیزی زنجیره‌ای
    def audit(self, actor: str, action: str, payload=None):
        with self.lock:
            body = jdump(payload or {})
            ph = sha256_hex(body)
            last = self.db.execute("SELECT hash FROM audit_log ORDER BY entry_id DESC LIMIT 1").fetchone()
            prev = last[0] if last else "0" * 64
            ts = iso(utcnow())
            h = sha256_hex(f"{prev}|{ts}|{actor}|{action}|{ph}")
            self.db.execute("INSERT INTO audit_log(ts,actor,action,payload,payload_hash,prev_hash,hash) "
                            "VALUES(?,?,?,?,?,?,?)", (ts, actor, action, body, ph, prev, h))
            if not self._defer:
                self.db.commit()
            return h

    def audit_verify(self):
        """h_n = SHA256(h_(n−1) | ts | actor | action | payload_hash) — هر تغییر/حذف زنجیره را می‌شکند."""
        prev, n = "0" * 64, 0
        for r in self.q("SELECT * FROM audit_log ORDER BY entry_id"):
            n += 1
            if r["prev_hash"] != prev or sha256_hex(r["payload"]) != r["payload_hash"]:
                return False, n, r["entry_id"]
            h = sha256_hex(f"{prev}|{r['ts']}|{r['actor']}|{r['action']}|{r['payload_hash']}")
            if h != r["hash"]:
                return False, n, r["entry_id"]
            prev = h
        return True, n, None

    # ---------------------------------------------------------- منابع و منتشرکننده‌ها
    def ensure_source(self, source_id, tier="D", name=None, cfg=None, **kw):
        if not self.one("SELECT 1 FROM sources WHERE source_id=?", (source_id,)):
            pri = (cfg or {}).get("tiers", {}).get(tier, {"alpha": 1, "beta": 1})
            row = {"source_id": source_id, "name": name or source_id, "tier": tier,
                   "alpha": kw.pop("alpha", pri["alpha"]), "beta": kw.pop("beta", pri["beta"])}
            row.update({k: v for k, v in kw.items() if v not in (None, "")})
            self.upsert("sources", row, "source_id")
        return self.one("SELECT * FROM sources WHERE source_id=?", (source_id,))

    def ensure_publisher(self, publisher_id, source_id, seen_at=None):
        self.x("INSERT OR IGNORE INTO publishers(publisher_id, source_id, first_seen) VALUES(?,?,?)",
               (publisher_id, source_id, iso(seen_at or utcnow())))

    def org_lookup(self, national_id=None, name=None):
        r = None
        if national_id:
            r = self.one("SELECT * FROM organizations WHERE national_id=?", (national_id,))
        if not r and name:
            from .verify import _name_sim
            best = None
            for o in self.q("SELECT * FROM organizations"):
                s = max(_name_sim(name, o["name"]), _name_sim(name, o.get("name_latin") or ""))
                if s >= 0.85 and (not best or s > best[0]):
                    best = (s, o)
            r = best[1] if best else None
        if r:
            r = dict(r)
            r["official_phones"] = jload(r.get("official_phones"), []) or []
            r["official_emails"] = jload(r.get("official_emails"), []) or []
        return r

    def add_org(self, national_id, name, **kw):
        row = {"national_id": national_id, "name": name}
        for k in ("official_phones", "official_emails"):
            if k in kw:
                kw[k] = json.dumps(kw[k], ensure_ascii=False)
        row.update(kw)
        self.upsert("organizations", row, "national_id")
