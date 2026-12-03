// Cola de aprobación de shorts del auto-clipper. Sin dependencias; todo el texto entra con textContent.
(() => {
  const $ = (s, el = document) => el.querySelector(s);
  let filter = 'pendiente', polling = null, lastJobRunning = false;

  const api = async (method, path, body) => {
    const r = await fetch('/api/clipper' + path, { method, headers: { 'Content-Type': 'application/json' }, body: body ? JSON.stringify(body) : undefined });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.error || `Error ${r.status}`);
    return d;
  };
  const toast = (msg) => { const t = $('#toast'); t.textContent = msg; t.classList.add('on'); clearTimeout(toast.h); toast.h = setTimeout(() => t.classList.remove('on'), 2600); };
  const el = (tag, attrs = {}, ...kids) => {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) {
      if (k === 'class') e.className = v; else if (k === 'text') e.textContent = v;
      else if (k.startsWith('on')) e.addEventListener(k.slice(2), v); else if (v !== false && v != null) e.setAttribute(k, v === true ? '' : v);
    }
    for (const k of kids.flat()) if (k != null) e.append(k);
    return e;
  };
  const money = (x) => x == null ? '–' : (x === 0 ? 'US$ 0' : (x < 0.01 ? `US$ ${x.toFixed(4)}` : `US$ ${x.toFixed(2)}`));
  const secs = (x) => x == null ? '–' : `${Math.round(x)} s`;

  function renderStats(s) {
    const items = [
      [s.clips, 'clips generados'],
      [s.approval_rate == null ? '–' : `${Math.round(s.approval_rate * 100)} %`, 'aprobados'],
      [secs(s.mean_gen_seconds), 'generación por clip'],
      [money(s.mean_cost_usd), 'costo por clip'],
      [money(s.cost_per_approved_usd), 'costo por aprobado'],
      [s.views_total == null ? '–' : s.views_total.toLocaleString('es'), 'vistas cargadas'],
    ];
    $('#stats').replaceChildren(...items.map(([v, l]) => el('div', { class: 'cl-stat' }, el('b', { text: String(v) }), el('span', { text: l }))));
  }

  function renderJob(j) {
    const box = $('#job');
    if (!j) { box.hidden = true; return; }
    box.hidden = false;
    const what = j.task === 'regen' ? 'Regenerando' : 'Generando';
    const head = j.running ? `${what} «${j.target}»… ${Math.round(j.elapsed)} s` : (j.code === 0 ? `Listo: «${j.target}» en ${Math.round(j.elapsed)} s` : `Falló «${j.target}»`);
    box.replaceChildren(el('div', { class: j.running || j.code === 0 ? '' : 'err', text: head }), el('pre', { text: (j.log || '').trim().split('\n').slice(-8).join('\n') }));
    $('#make-btn').disabled = j.running;
    if (j.running && !polling) polling = setInterval(load, 2000);
    if (!j.running && polling) { clearInterval(polling); polling = null; }
    if (lastJobRunning && !j.running) toast(j.code === 0 ? 'Clip nuevo en la cola' : 'La generación falló: mirá el registro');
    lastJobRunning = j.running;
  }

  function card(c) {
    const media = c.video && c.status !== 'error'
      ? el('video', { src: `/media/_clipper/${c.id}/video.mp4`, poster: `/media/_clipper/${c.id}/thumb.jpg`, controls: true, preload: 'none', playsinline: true })
      : el('div', { class: 'novideo', text: c.status === 'error' ? (c.error || 'Error') : 'Generando…' });
    const fb = el('input', { type: 'text', placeholder: 'Qué cambiar (opcional)', 'aria-label': 'Qué cambiar al regenerar', maxlength: 500 });
    const act = (action, label) => async (ev) => {
      const b = ev.currentTarget; b.classList.add('busy'); b.disabled = true;
      try { await api('POST', `/${c.id}/${action}`, action === 'regen' ? { feedback: fb.value } : {}); toast(label); await load(); }
      catch (e) { toast(e.message); b.classList.remove('busy'); b.disabled = false; }
    };
    return el('article', { class: 'cl-card' }, media,
      el('div', { class: 'cl-body' },
        el('div', { class: 'row spread' }, el('span', { class: `cl-status ${c.status}`, text: c.status }), el('span', { class: 'muted small', text: new Date(c.created * 1000).toLocaleString('es') })),
        el('h3', { text: c.title || c.topic }),
        el('p', { class: 'cl-desc', text: c.description || '' }),
        el('div', { class: 'cl-tags' }, (c.hashtags || []).map((h) => el('span', { text: h }))),
        el('div', { class: 'cl-meta' },
          el('span', {}, 'Duración ', el('b', { text: c.duration ? `${c.duration.toFixed(1)} s` : '–' })),
          el('span', {}, 'Generado en ', el('b', { text: secs(c.gen_seconds) })),
          el('span', {}, 'Costo ', el('b', { text: money(c.cost_usd) })),
          c.views != null ? el('span', {}, 'Vistas ', el('b', { text: c.views.toLocaleString('es') })) : null),
        (c.warnings && c.warnings.length) ? el('ul', { class: 'cl-warn' }, c.warnings.map((w) => el('li', { text: w }))) : null,
        c.status === 'error' ? null : el('div', { class: 'cl-actions' },
          el('button', { class: 'primary', disabled: c.status === 'aprobado', onclick: act('approve', 'Aprobado') }, 'Aprobar'),
          fb, el('button', { onclick: act('regen', 'Regenerando') }, 'Regenerar'),
          el('button', { class: 'danger', disabled: c.status === 'descartado', onclick: act('discard', 'Descartado') }, 'Descartar'))));
  }

  async function load() {
    try {
      const d = await api('GET', filter ? `?status=${encodeURIComponent(filter)}` : '');
      renderStats(d.stats); renderJob(d.job);
      const list = $('#list');
      list.replaceChildren(...(d.clips.length ? d.clips.map(card) : [el('p', { class: 'cl-empty', text: filter === 'pendiente' ? 'No hay clips esperando aprobación.' : 'No hay clips en este estado.' })]));
    } catch (e) { toast(e.message); }
  }

  document.querySelectorAll('.cl-tabs button').forEach((b) => b.addEventListener('click', () => {
    document.querySelectorAll('.cl-tabs button').forEach((x) => x.setAttribute('aria-selected', String(x === b)));
    filter = b.dataset.s; load();
  }));
  $('#make').addEventListener('submit', async (ev) => {
    ev.preventDefault();
    const topic = $('#topic').value.trim(), script = $('#script').value.trim();
    if (!topic) return;
    try { renderJob((await api('POST', '/make', { topic, script: script || undefined }))); toast('Generando el clip'); $('#topic').value = ''; }
    catch (e) { toast(e.message); }
  });
  load();
})();
