"""Cola de aprobación y métricas en SQLite (output/clipper/clipper.db).

clips: un renglón por clip generado, con estado, textos propuestos, tiempos de cada paso, costo total y, para la
       fase 2, dónde se publicó y cuántas vistas tuvo (por ahora se cargan a mano: `python -m clipper views <id> 1234`).
costs: el detalle del costo de cada clip (paso, proveedor, unidades, USD).

Estados: pendiente -> aprobado | descartado | regenerado (se pidió otra versión: la nueva apunta a esta con `parent`);
         error (falló algún paso; el mensaje queda en `error`).
"""
import json, os, sqlite3, time
from . import config

STATES = ('pendiente', 'aprobado', 'descartado', 'regenerado', 'error', 'generando')

SCHEMA = """
CREATE TABLE IF NOT EXISTS clips (
  id TEXT PRIMARY KEY, created REAL, topic TEXT, status TEXT, title TEXT, description TEXT, hashtags TEXT,
  parent TEXT, folder TEXT, video TEXT, thumb TEXT, duration REAL, gen_seconds REAL, cost_usd REAL,
  steps TEXT, providers TEXT, warnings TEXT, error TEXT, feedback TEXT, decided REAL,
  published_url TEXT, views INTEGER, views_at REAL
);
CREATE TABLE IF NOT EXISTS costs (
  clip_id TEXT, step TEXT, provider TEXT, units REAL, unit TEXT, usd REAL
);
CREATE INDEX IF NOT EXISTS costs_clip ON costs(clip_id);
"""
JSON_COLS = ('hashtags', 'steps', 'providers', 'warnings')


def path():
    return os.path.join(config.home(), 'clipper.db')


def connect(db_path=None):
    c = sqlite3.connect(db_path or path(), timeout=10)
    c.row_factory = sqlite3.Row
    c.executescript(SCHEMA)
    return c


def _row(r):
    d = dict(r)
    for k in JSON_COLS:
        if d.get(k):
            try:
                d[k] = json.loads(d[k])
            except ValueError:
                pass
    return d


def upsert(clip, db_path=None):
    d = dict(clip)
    for k in JSON_COLS:
        if k in d and not isinstance(d[k], str) and d[k] is not None:
            d[k] = json.dumps(d[k], ensure_ascii=False)
    with connect(db_path) as c:
        cols = [r[1] for r in c.execute('PRAGMA table_info(clips)')]
        d = {k: v for k, v in d.items() if k in cols}
        keys = ', '.join(d); qs = ', '.join('?' for _ in d)
        upd = ', '.join(f'{k}=excluded.{k}' for k in d if k != 'id')
        c.execute(f'INSERT INTO clips ({keys}) VALUES ({qs}) ON CONFLICT(id) DO UPDATE SET {upd}', list(d.values()))


def add_cost(clip_id, step, provider, units, unit, usd, db_path=None):
    with connect(db_path) as c:
        c.execute('INSERT INTO costs VALUES (?,?,?,?,?,?)', (clip_id, step, provider, units, unit, usd))


def get(clip_id, db_path=None):
    with connect(db_path) as c:
        r = c.execute('SELECT * FROM clips WHERE id=?', (clip_id,)).fetchone()
        if not r:
            return None
        d = _row(r)
        d['costs'] = [dict(x) for x in c.execute('SELECT step, provider, units, unit, usd FROM costs WHERE clip_id=?', (clip_id,))]
        return d


def list_clips(status=None, db_path=None):
    with connect(db_path) as c:
        q = 'SELECT * FROM clips' + (' WHERE status=?' if status else '') + ' ORDER BY created DESC'
        return [_row(r) for r in c.execute(q, (status,) if status else ())]


def set_status(clip_id, status, db_path=None, **extra):
    if status not in STATES:
        raise ValueError(f'Estado inválido: {status}')
    upsert(dict(id=clip_id, status=status, decided=time.time(), **extra), db_path)


def summary(db_path=None):
    """Resumen para medir si el canal rinde: cuántos clips, cuánto tardan, cuánto cuestan y cuántas vistas traen."""
    with connect(db_path) as c:
        rows = [dict(r) for r in c.execute('SELECT status, gen_seconds, cost_usd, views, duration FROM clips')]
        by_prov = [dict(r) for r in c.execute(
            'SELECT step, provider, COUNT(*) n, SUM(units) units, MAX(unit) unit, SUM(usd) usd FROM costs GROUP BY step, provider ORDER BY usd DESC')]
    done = [r for r in rows if r['status'] not in ('error', 'generando')]
    appr = [r for r in rows if r['status'] == 'aprobado']
    total_cost = sum(r['cost_usd'] or 0 for r in rows)
    mean = lambda xs: round(sum(xs) / len(xs), 3) if xs else None
    viewed = [r for r in appr if r['views'] is not None]
    return dict(
        clips=len(rows),
        by_status={s: sum(1 for r in rows if r['status'] == s) for s in STATES if any(r['status'] == s for r in rows)},
        approval_rate=round(len(appr) / len(done), 3) if done else None,
        mean_gen_seconds=mean([r['gen_seconds'] for r in done if r['gen_seconds']]),
        mean_duration=mean([r['duration'] for r in done if r['duration']]),
        total_cost_usd=round(total_cost, 4),
        mean_cost_usd=mean([r['cost_usd'] or 0 for r in done]),
        cost_per_approved_usd=round(total_cost / len(appr), 4) if appr else None,
        views_total=sum(r['views'] for r in viewed) if viewed else None,
        cost_per_1k_views_usd=round(total_cost / sum(r['views'] for r in viewed) * 1000, 4) if viewed and sum(r['views'] for r in viewed) else None,
        by_provider=by_prov,
    )
