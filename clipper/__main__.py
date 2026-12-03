"""Línea de comandos del auto-clipper.

    python -m clipper make "tema"                       guion con Claude, voz, visuales y render -> cola de aprobación
    python -m clipper make "tema" --script guion.json   con un guion escrito a mano (sin API de LLM)
    python -m clipper list [--status pendiente]         la cola
    python -m clipper approve|discard <id>              decidir desde la terminal (o en el panel)
    python -m clipper regen <id> [--feedback "..."]     otra versión del mismo tema
    python -m clipper stats                             tiempo, costo y vistas
    python -m clipper views <id> 1234 [--url ...]       cargar vistas a mano (hasta que exista la fase 2)
    python -m clipper trends [--q "cs2 awp"]            temas sugeridos desde YouTube
    python -m clipper publish <id> --platform youtube   fase 2: muestra el pedido que se mandaría (no sube nada)
    python -m clipper panel                             abre el panel de aprobación en el navegador
"""
import argparse, json, os, subprocess, sys, time

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')

from . import config, db  # noqa: E402


def _fmt_money(x):
    return '-' if x is None else f'US$ {x:.4f}'


def cmd_make(a):
    from . import pipeline
    cid = pipeline.make(a.topic, script_path=a.script, llm=a.llm, model=a.model, tts=a.tts, voice=a.voice,
                        visuals_order=a.visuals.split(',') if a.visuals else None, music=a.music, clips_dir=a.clips,
                        seed=a.seed, feedback=a.feedback)
    print(cid)


def cmd_regen(a):
    from . import pipeline
    print(pipeline.regenerate(a.id, feedback=a.feedback, seed=a.seed))


def cmd_list(a):
    rows = db.list_clips(a.status)
    if not rows:
        print('La cola está vacía.'); return
    for r in rows:
        print(f"{r['id']:<44} {r['status']:<11} {r['duration'] or 0:5.1f} s  {_fmt_money(r['cost_usd']):>13}  {r['title'] or r['topic']}")


def cmd_decide(a, status):
    if not db.get(a.id):
        sys.exit(f'No existe el clip {a.id}')
    db.set_status(a.id, status)
    print(f'{a.id}: {status}')


def cmd_stats(a):
    s = db.summary()
    if a.json:
        print(json.dumps(s, ensure_ascii=False, indent=1)); return
    print(f"Clips: {s['clips']}  " + '  '.join(f'{k}: {v}' for k, v in s['by_status'].items()))
    print(f"Aprobación: {'-' if s['approval_rate'] is None else f'{s['approval_rate'] * 100:.0f} %'}")
    print(f"Generación promedio: {s['mean_gen_seconds'] or 0:.0f} s por clip  ·  duración promedio {s['mean_duration'] or 0:.0f} s")
    print(f"Costo total: {_fmt_money(s['total_cost_usd'])}  ·  por clip {_fmt_money(s['mean_cost_usd'])}  ·  "
          f"por clip aprobado {_fmt_money(s['cost_per_approved_usd'])}")
    if s['views_total'] is not None:
        print(f"Vistas (aprobados con dato): {s['views_total']}  ·  costo por 1000 vistas {_fmt_money(s['cost_per_1k_views_usd'])}")
    if s['by_provider']:
        print('Por paso y proveedor:')
        for p in s['by_provider']:
            print(f"  {p['step']:<8} {p['provider']:<40} {p['n']:>4} usos  {p['units'] or 0:>10.0f} {p['unit'] or '':<10} {_fmt_money(p['usd'])}")


def cmd_views(a):
    if not db.get(a.id):
        sys.exit(f'No existe el clip {a.id}')
    db.upsert(dict(id=a.id, views=a.views, views_at=time.time(), **({'published_url': a.url} if a.url else {})))
    print(f'{a.id}: {a.views} vistas')


def cmd_trends(a):
    from . import trends
    for t in trends.youtube(a.q, a.days, a.n):
        print(f"{t['views']:>10,}  {t['title']}  ({t['channel']})  {t['url']}")


def cmd_publish(a):
    from .publish import uploader
    clip = db.get(a.id)
    if not clip:
        sys.exit(f'No existe el clip {a.id}')
    print(json.dumps(uploader(a.platform).upload(clip, dry_run=True), ensure_ascii=False, indent=1))


def cmd_panel(a):
    url = f'http://127.0.0.1:{a.port}/clipper.html'
    print(f'Panel en {url}')
    args = [sys.executable, os.path.join(config.ENGINE, 'ui', 'server.py'), '--port', str(a.port), '--no-browser']
    p = subprocess.Popen(args, cwd=config.ROOT)
    if not a.no_browser:
        import webbrowser, threading
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        p.wait()
    except KeyboardInterrupt:
        p.terminate()


def main(argv=None):
    ap = argparse.ArgumentParser(prog='python -m clipper', description='Shorts verticales semiautomáticos con aprobación humana.')
    sub = ap.add_subparsers(dest='cmd', required=True)
    m = sub.add_parser('make', help='tema -> MP4 vertical en la cola')
    m.add_argument('topic')
    m.add_argument('--script', help='guion JSON escrito a mano (salta el LLM)')
    m.add_argument('--llm', choices=['anthropic', 'file']); m.add_argument('--model')
    m.add_argument('--tts', choices=['edge', 'elevenlabs']); m.add_argument('--voice')
    m.add_argument('--visuals', help='orden de proveedores, p. ej. own,pexels,card')
    m.add_argument('--clips', help='carpeta de clips propios (por defecto CLIPPER_CLIPS_DIR o entrada/)')
    m.add_argument('--music', help='generated | none | ruta a un archivo')
    m.add_argument('--seed', type=int); m.add_argument('--feedback')
    r = sub.add_parser('regen', help='otra versión de un clip'); r.add_argument('id'); r.add_argument('--feedback'); r.add_argument('--seed', type=int)
    ls = sub.add_parser('list', help='ver la cola'); ls.add_argument('--status')
    for name in ('approve', 'discard'):
        p = sub.add_parser(name); p.add_argument('id')
    s = sub.add_parser('stats', help='resumen de métricas'); s.add_argument('--json', action='store_true')
    v = sub.add_parser('views', help='cargar vistas a mano'); v.add_argument('id'); v.add_argument('views', type=int); v.add_argument('--url')
    t = sub.add_parser('trends', help='temas sugeridos desde YouTube')
    t.add_argument('--q'); t.add_argument('--days', type=int, default=7); t.add_argument('-n', type=int, default=15)
    pb = sub.add_parser('publish', help='fase 2: muestra el pedido de subida (no sube)')
    pb.add_argument('id'); pb.add_argument('--platform', default='youtube', choices=['youtube', 'tiktok', 'instagram'])
    pn = sub.add_parser('panel', help='panel de aprobación'); pn.add_argument('--port', type=int, default=8765); pn.add_argument('--no-browser', action='store_true')
    a = ap.parse_args(argv)
    try:
        {'make': cmd_make, 'regen': cmd_regen, 'list': cmd_list, 'approve': lambda a: cmd_decide(a, 'aprobado'),
         'discard': lambda a: cmd_decide(a, 'descartado'), 'stats': cmd_stats, 'views': cmd_views, 'trends': cmd_trends,
         'publish': cmd_publish, 'panel': cmd_panel}[a.cmd](a)
    except (RuntimeError, ValueError, KeyError, FileNotFoundError) as e:
        sys.exit(f'Error: {e}')


if __name__ == '__main__':
    main()
