// Lapwing panel pages. All data comes from window.lapwing.call(...) → deskpilot_agent/panel_api.py.
// Text from the agent (logs, tool arguments, names) is always set with textContent, never as HTML.

const $ = (sel) => document.querySelector(sel);
const page = $('#page');
let current = 'overview';
let needsRestart = false;

function el(tag, props = {}, ...children) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k === 'class') n.className = v;
    else if (k === 'text') n.textContent = v;
    else if (k.startsWith('on')) n.addEventListener(k.slice(2), v);
    else if (v !== undefined && v !== null && v !== false) n.setAttribute(k, v === true ? '' : v);
  }
  for (const c of children.flat()) if (c != null) n.append(c instanceof Node ? c : document.createTextNode(String(c)));
  return n;
}

// Reads are cached so a page shows at once from what it showed last; show() then refreshes it in the background.
// Anything that changes something drops the cache.
const READS = new Set(['overview', 'models', 'phones', 'audit', 'log', 'settings', 'mcp_list']);
const CHECKS = new Set(['test_model', 'mcp_check']);
const cache = new Map();
let fromCache = null;  // while show() draws from the cache: the set of read keys that draw used

async function api(cmd, args) {
  const key = cmd + JSON.stringify(args || {});
  if (READS.has(cmd) && fromCache) {
    fromCache.add(key);
    if (cache.has(key)) return cache.get(key);
  }
  const r = await window.lapwing.call(cmd, args);
  if (!r || !r.ok) throw new Error((r && r.error) || 'no answer from the agent bridge');
  if (READS.has(cmd)) cache.set(key, r.result);
  else if (!CHECKS.has(cmd)) cache.clear();
  return r.result;
}

function toast(msg, ms = 3200) {
  const t = $('#toast');
  t.textContent = msg;
  t.classList.remove('hidden');
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => t.classList.add('hidden'), ms);
}

function changed(what) {
  needsRestart = true;
  $('#bannerText').textContent = `${what} saved. Restart the agent so it uses the change.`;
  $('#banner').classList.remove('hidden');
}

async function restart(btn) {
  const label = btn ? btn.textContent : '';
  if (btn) { btn.disabled = true; btn.textContent = 'Restarting…'; }
  try {
    await api('restart_agent');
    needsRestart = false;
    $('#banner').classList.add('hidden');
    toast('Agent restarted.');
  } catch (e) {
    toast(`Couldn't restart: ${e.message}`, 6000);
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = label; }
    refreshDot();
    if (current === 'overview') show('overview');
  }
}

function when(ts) {
  if (!ts) return '';
  const d = typeof ts === 'number' ? new Date(ts * 1000) : new Date(String(ts).replace(' ', 'T'));
  return isNaN(d) ? String(ts) : d.toLocaleString();
}

async function refreshDot() {
  try {
    const o = await api('overview');
    $('#agentDot').className = 'dot ' + (!o.agent.running ? 'bad' : o.agent.connected === false ? 'warn' : 'ok');
  } catch { $('#agentDot').className = 'dot bad'; }
}

// ---------------- pages ----------------

const pages = {
  async overview() {
    const o = await api('overview');
    const a = o.agent;
    const status = !a.running ? 'Not running' : a.connected === false ? 'Running, offline' : 'Running';
    const main = o.primary_model;
    const last = o.last_activity;
    return [
      el('h1', { text: 'Overview' }),
      el('p', { class: 'sub', text: `${o.computer}` }),
      el('div', { class: 'grid' },
        card('Agent', status, a.since ? `since ${when(a.since)}` : ''),
        card('Main model', main ? main.label : 'None with a key', main ? main.model : 'Add a key in Models & keys'),
        card('Phones', String(o.phones.length), o.phones.map((p) => p.name).join(', ') || 'none paired'),
        card('Server', o.paired ? 'Paired' : 'Not paired', o.server_url),
        card('MCP servers', String(o.mcp_servers), o.mcp_servers ? 'tools from connected apps' : 'none yet'),
        card('Last action', last ? last.tool : '—', last ? when(last.t) : ''),
      ),
      el('h2', { text: 'Models in order' }),
      el('div', { class: 'list' }, o.providers.map((p, i) => el('div', { class: 'item row' },
        el('span', { class: 'title', text: `${i + 1}. ${p.label}` }),
        el('span', { class: 'meta', text: p.model }),
        p.has_key ? el('span', { class: 'chip ok', text: 'key saved' }) : el('span', { class: 'chip bad', text: 'no key' }),
      ))),
    ];
  },

  async models() {
    const m = await api('models');
    let list = m.providers.map((p) => ({ ...p }));
    const firstUsable = () => list.findIndex((p) => p.has_key && !p.skipped_private);

    async function save(next, what = 'Models') {
      const r = await api('set_providers', { providers: next.map(({ name, model, api_base, needs_key, supports_vision }) =>
        ({ name, model, api_base, needs_key, supports_vision })) });
      changed(what);
      return r;
    }

    const wrap = el('div', { class: 'list' });
    function draw() {
      wrap.replaceChildren(...list.map((p, i) => {
        const keyInput = el('input', { type: 'password', placeholder: p.has_key ? 'Replace key…' : 'Paste API key…',
          autocomplete: 'off', spellcheck: 'false' });
        const result = el('span', { class: 'chip' });
        result.classList.add('hidden');
        return el('div', { class: 'item' },
          el('div', { class: 'row' },
            el('span', { class: 'title', text: p.label }),
            i === firstUsable() ? el('span', { class: 'chip main', text: 'Main model' }) : null,
            p.has_key ? el('span', { class: 'chip ok', text: p.needs_key ? 'key saved' : 'no key needed' })
              : el('span', { class: 'chip bad', text: 'no key' }),
            p.supports_vision ? el('span', { class: 'chip', text: 'sees screenshots' }) : null,
            p.skipped_private ? el('span', { class: 'chip warn', text: 'off in Private mode' }) : null,
            el('span', { class: 'grow' }),
            el('button', { class: 'btn', text: '↑', title: 'Move up', disabled: i === 0, onclick: async () => {
              [list[i - 1], list[i]] = [list[i], list[i - 1]]; draw(); await save(list, 'Model order'); } }),
            el('button', { class: 'btn', text: '↓', title: 'Move down', disabled: i === list.length - 1, onclick: async () => {
              [list[i + 1], list[i]] = [list[i], list[i + 1]]; draw(); await save(list, 'Model order'); } }),
            el('button', { class: 'btn', text: 'Make main', disabled: i === 0, onclick: async () => {
              list = [list[i], ...list.filter((_, j) => j !== i)]; draw(); await save(list, 'Main model'); } }),
          ),
          el('div', { class: 'meta', text: p.model }),
          p.note ? el('div', { class: 'note', text: p.note }) : null,
          el('div', { class: 'keyrow' },
            p.needs_key ? keyInput : null,
            p.needs_key ? el('button', { class: 'btn primary', text: 'Save key', onclick: async () => {
              const key = keyInput.value.trim();
              if (!key) return toast('Paste a key first.');
              try {
                await api('set_key', { name: p.name, key });
                keyInput.value = '';
                list.forEach((q) => { if (q.key_name === p.key_name) q.has_key = true; });
                draw(); changed('Key');
              } catch (e) { toast(e.message, 6000); }
            } }) : null,
            p.needs_key && p.key_page ? el('button', { class: 'btn', text: 'Get a key', onclick: () => window.lapwing.open(p.key_page) }) : null,
            el('button', { class: 'btn', text: 'Test', onclick: async (ev) => {
              ev.target.disabled = true; result.classList.remove('hidden'); result.className = 'chip'; result.textContent = 'Testing…';
              try {
                const t = await api('test_model', { name: p.name });
                result.className = 'chip ' + (t.ok ? 'ok' : 'bad');
                result.textContent = t.ok ? `Works (${t.seconds}s)` : t.error;
              } catch (e) { result.className = 'chip bad'; result.textContent = e.message; }
              ev.target.disabled = false;
            } }),
            result,
            p.has_key && p.needs_key ? el('button', { class: 'btn danger', text: 'Delete key', onclick: async () => {
              if (!confirm(`Delete the saved key for ${p.label}?`)) return;
              await api('set_key', { name: p.name, key: '' });
              list.forEach((q) => { if (q.key_name === p.key_name) q.has_key = false; });
              draw(); changed('Key');
            } }) : null,
            el('button', { class: 'btn danger', text: 'Remove', disabled: list.length === 1, onclick: async () => {
              list = list.filter((_, j) => j !== i); draw(); await save(list);
            } }),
          ),
        );
      }));
    }
    draw();

    const presets = el('select', {}, el('option', { value: '', text: 'Add a model…' }),
      m.presets.map((x) => el('option', { value: x.model, text: `${x.label} — ${x.note}` })));
    presets.addEventListener('change', async () => {
      const x = m.presets.find((y) => y.model === presets.value);
      if (!x) return;
      const entry = { ...x, needs_key: x.needs_key !== false, has_key: false, key_name: x.name };
      const same = list.findIndex((p) => p.name === x.name); // e.g. Claude Sonnet replaces Claude Opus in place
      if (same >= 0) list[same] = { ...entry, has_key: list[same].has_key };
      else list.push(entry);
      const r = await save(list, 'Model');
      list = r.providers.map((p) => ({ ...p }));
      m.presets = r.presets;
      draw();
      presets.replaceChildren(el('option', { value: '', text: 'Add a model…' }),
        m.presets.map((y) => el('option', { value: y.model, text: `${y.label} — ${y.note}` })));
    });

    return [
      el('h1', { text: 'Models & keys' }),
      el('p', { class: 'sub', text: 'The first model with a key is the main one; if it fails or hits a limit, the next one takes over. ' +
        'Keys go straight into this Mac\'s keychain and are never shown again.' }),
      m.using_defaults ? el('p', { class: 'sub', text: 'Using the built-in defaults. Any change here saves your own list.' }) : null,
      wrap,
      el('h2', { text: 'Add' }),
      presets,
    ];
  },

  async phones() {
    const r = await api('phones');
    const rows = r.phones.length ? r.phones.map((p) => el('div', { class: 'item row' },
      el('span', { class: 'title', text: p.name }),
      el('span', { class: 'meta', text: `added ${when(p.added)}` }),
      el('span', { class: 'grow' }),
      el('button', { class: 'btn danger', text: 'Remove', onclick: async () => {
        if (!confirm(`Remove ${p.name}? It will no longer be able to reach this computer.`)) return;
        await api('remove_phone', { id: p.id }); changed('Phone removed'); show('phones');
      } }),
    )) : [el('div', { class: 'empty', text: 'No phones paired yet.' })];
    return [
      el('h1', { text: 'Phones' }),
      el('p', { class: 'sub', text: 'Phones that can chat with and see this computer, end-to-end encrypted.' }),
      el('div', { class: 'list' }, rows),
      el('h2', { text: 'Add a phone' }),
      el('button', { class: 'btn primary', text: 'Pair a phone', onclick: pairPhone }),
    ];
  },

  async activity() {
    let tab = 'actions';
    const search = el('input', { placeholder: 'Search actions (tool, app, text)…', style: 'min-width:320px' });
    const body = el('div');
    async function draw() {
      if (tab === 'actions') {
        const { entries } = await api('audit', { limit: 300, query: search.value });
        if (!entries.length) return body.replaceChildren(el('div', { class: 'empty', text: 'No actions yet.' }));
        body.replaceChildren(el('table', {},
          el('thead', {}, el('tr', {}, ['Time', 'Action', 'Details', 'Result'].map((h) => el('th', { text: h })))),
          el('tbody', {}, entries.map((e) => el('tr', {},
            el('td', { text: when(e.t) }),
            el('td', {}, el('div', { text: e.tool }), el('span', { class: 'chip ' + (e.risk === 'high' ? 'bad' : e.risk === 'medium' ? 'warn' : ''), text: e.risk || '' })),
            el('td', { class: 'args', text: Object.entries(e.args || {}).map(([k, v]) => `${k}: ${typeof v === 'string' ? v : JSON.stringify(v)}`).join('\n') }),
            el('td', {},
              e.approved === false ? el('span', { class: 'chip bad', text: 'denied' })
                : e.ok === false ? el('span', { class: 'chip bad', text: 'failed' }) : el('span', { class: 'chip ok', text: 'done' }),
              el('div', { class: 'meta', text: e.summary || '' }),
              e.detail ? el('div', { class: 'meta', text: e.detail }) : null),
          )))));
      } else {
        const { lines } = await api('log', { limit: 400 });
        const pre = el('pre', { class: 'log', text: lines.join('\n') || 'No log yet.' });
        body.replaceChildren(pre);
        pre.scrollTop = pre.scrollHeight;
      }
    }
    const tabs = el('div', { class: 'tabs' },
      ['actions', 'log'].map((t) => el('button', { class: 'btn' + (t === tab ? ' primary' : ''), text: t === 'actions' ? 'Actions' : 'Agent log',
        onclick: (ev) => { tab = t; tabs.querySelectorAll('button').forEach((b) => b.classList.remove('primary')); ev.target.classList.add('primary');
          search.classList.toggle('hidden', t !== 'actions'); draw(); } })),
      el('span', { class: 'grow' }), search, el('button', { class: 'btn', text: 'Refresh', onclick: draw }));
    search.addEventListener('input', () => { clearTimeout(search.t); search.t = setTimeout(draw, 250); });
    await draw();
    return [el('h1', { text: 'Activity' }),
      el('p', { class: 'sub', text: 'Everything the agent did on this computer, newest first, and its log.' }), tabs, body];
  },

  async mcp() {
    const { servers } = await api('mcp_list');
    const name = el('input', { placeholder: 'name, e.g. files' });
    const kind = el('select', {}, el('option', { value: 'command', text: 'Local (command)' }), el('option', { value: 'url', text: 'Remote (URL)' }));
    const target = el('input', { class: 'mono', placeholder: 'npx -y @modelcontextprotocol/server-filesystem ~/Documents', style: 'flex:1;min-width:320px' });
    kind.addEventListener('change', () => { target.placeholder = kind.value === 'url' ? 'https://example.com/mcp' : 'npx -y @modelcontextprotocol/server-filesystem ~/Documents'; });
    const items = servers.length ? servers.map((s) => {
      const out = el('div', { class: 'meta' });
      return el('div', { class: 'item' },
        el('div', { class: 'row' },
          el('span', { class: 'title', text: s.name }),
          el('span', { class: 'chip', text: `approve: ${s.approve}` }),
          s.enabled ? null : el('span', { class: 'chip warn', text: 'disabled' }),
          el('span', { class: 'grow' }),
          el('button', { class: 'btn', text: 'Check', onclick: async (ev) => {
            ev.target.disabled = true; out.textContent = 'Connecting…';
            try {
              const r = (await api('mcp_check', { name: s.name })).servers[s.name];
              out.textContent = `${r.status}${r.tools.length ? '\n' + r.tools.join(', ') : ''}`;
            } catch (e) { out.textContent = e.message; }
            ev.target.disabled = false;
          } }),
          el('button', { class: 'btn danger', text: 'Remove', onclick: async () => {
            await api('mcp_remove', { name: s.name }); changed('MCP server removed'); show('mcp'); } }),
        ),
        el('div', { class: 'meta', text: s.url || [s.command, ...(s.args || [])].join(' ') }),
        out);
    }) : [el('div', { class: 'empty', text: 'No MCP servers. Their tools (calendar, notes, GitHub…) become agent tools.' })];
    return [
      el('h1', { text: 'MCP servers' }),
      el('p', { class: 'sub', text: 'Tools from apps you connect. Read-only tools run freely; others ask on your phone once per task.' }),
      el('div', { class: 'list' }, items),
      el('h2', { text: 'Add a server' }),
      el('div', { class: 'row' }, name, kind, target, el('button', { class: 'btn primary', text: 'Add', onclick: async () => {
        const v = target.value.trim();
        if (!name.value.trim() || !v) return toast('Give it a name and a command or URL.');
        const parts = v.match(/(?:[^\s"']+|"[^"]*"|'[^']*')+/g).map((p) => p.replace(/^["']|["']$/g, ''));
        const body = kind.value === 'url' ? { name: name.value.trim(), url: v } : { name: name.value.trim(), command: parts[0], args: parts.slice(1) };
        try { await api('mcp_save', body); changed('MCP server'); show('mcp'); } catch (e) { toast(e.message, 6000); }
      } })),
    ];
  },

  async settings() {
    const s = await api('settings');
    const fields = [
      ['max_agent_steps', 'Steps per task', 'number', 'How many tool steps one request may take before it pauses.'],
      ['approval_timeout_s', 'Approval timeout (s)', 'number', 'How long to wait for you to approve on the phone.'],
      ['context_budget_chars', 'Memory before summarizing', 'number', 'Long tasks get summarized past this size (characters).'],
      ['stream_fps', 'Live screen frame rate', 'number', 'Frames per second sent to the phone.'],
      ['stream_max_width', 'Live screen width (px)', 'number', 'Higher is sharper, uses more data.'],
      ['remote_control', 'Allow take-over from the phone', 'checkbox', 'Tap and type on this computer from the live screen.'],
      ['private_mode', 'Private mode', 'checkbox', 'Use only local models (Ollama); nothing leaves this computer.'],
      ['server_url', 'Server', 'text', 'The Lapwing server this computer is paired through.'],
    ];
    const inputs = {};
    const form = el('div', { class: 'form' }, fields.map(([k, label, type, hint]) => {
      const i = el('input', { type });
      if (type === 'checkbox') i.checked = !!s[k]; else i.value = s[k];
      inputs[k] = [i, type];
      return [el('label', { text: label }), i, el('div', { class: 'hint', text: hint })];
    }).flat());
    return [
      el('h1', { text: 'Settings' }),
      el('p', { class: 'sub', text: 'Saved to ~/.deskpilot/config.yaml.' }),
      form,
      el('div', { class: 'row', style: 'margin-top:18px' }, el('button', { class: 'btn primary', text: 'Save', onclick: async () => {
        const body = {};
        for (const [k, [i, type]] of Object.entries(inputs)) body[k] = type === 'checkbox' ? i.checked : type === 'number' ? Number(i.value) : i.value;
        try { await api('set_settings', body); changed('Settings'); } catch (e) { toast(e.message, 6000); }
      } })),
    ];
  },
};

function card(label, value, sub) {
  return el('div', { class: 'card' }, el('div', { class: 'label', text: label }), el('div', { class: 'value', text: value }),
    sub ? el('div', { class: 'meta', text: sub }) : null);
}

// ---------------- pairing ----------------

async function pairPhone() {
  const sheet = $('#sheet');
  const close = () => { window.lapwing.pairCancel(); $('#modal').classList.add('hidden'); };
  sheet.replaceChildren(el('h2', { text: 'Pair a phone' }), el('p', { class: 'sub', text: 'Getting a pairing code…' }),
    el('button', { class: 'btn', text: 'Cancel', onclick: close }));
  $('#modal').classList.remove('hidden');
  const r = await window.lapwing.pairStart();
  if ($('#modal').classList.contains('hidden')) return;
  if (r && r.ok) {
    sheet.replaceChildren(el('h2', { text: `Paired ✓ ${r.result.phone}` }),
      el('p', { class: 'sub', text: 'It can now reach this computer, end-to-end encrypted. Restart the agent to start using it.' }),
      el('button', { class: 'btn primary', text: 'Restart agent', onclick: async (ev) => { await restart(ev.target); close(); } }),
      el('button', { class: 'btn', text: 'Later', onclick: () => { close(); changed('Phone'); } }));
  } else {
    sheet.replaceChildren(el('h2', { text: 'Pairing stopped' }), el('p', { class: 'sub', text: (r && r.error) || 'Cancelled.' }),
      el('button', { class: 'btn', text: 'Close', onclick: close }));
  }
}

window.lapwing.onPair((ev) => {
  if (ev.event !== 'qr') return;
  const qr = el('div', { class: 'qr' });
  qr.innerHTML = ev.svg; // SVG made by our own bridge (segno), not by the agent or a web page
  const mins = Math.max(1, Math.round((ev.expires_at * 1000 - Date.now()) / 60000));
  $('#sheet').replaceChildren(el('h2', { text: 'Pair a phone' }),
    el('p', { class: 'sub', text: 'In the Lapwing app on your phone: Pair laptop → Scan.' }), qr,
    el('p', { class: 'sub', text: `Expires in about ${mins} min. No camera? Paste this link in the app:` }),
    el('input', { class: 'mono', value: ev.url, readonly: true, style: 'width:100%' }),
    el('div', { style: 'margin-top:12px' }, el('button', { class: 'btn', text: 'Cancel', onclick: () => {
      window.lapwing.pairCancel(); $('#modal').classList.add('hidden'); } })));
});

// ---------------- navigation ----------------

let showing = 0;

async function show(name, { quiet = false } = {}) {
  const seq = ++showing;
  current = name;
  document.querySelectorAll('.nav').forEach((b) => b.classList.toggle('active', b.dataset.page === name));
  // "Loading…" only if nothing can be drawn quickly (first visit, before the preload got there)
  const spinner = quiet ? null : setTimeout(() => {
    if (seq === showing) page.replaceChildren(el('p', { class: 'sub', text: 'Loading…' }));
  }, 120);
  const used = new Set();
  try {
    fromCache = used;
    const draw = pages[name]();
    fromCache = null;
    const nodes = await draw;
    if (seq !== showing) return;
    page.replaceChildren(...nodes.flat().filter(Boolean));
  } catch (e) {
    if (seq === showing) page.replaceChildren(el('h1', { text: 'Something went wrong' }), el('pre', { class: 'log', text: e.message }));
    return;
  } finally {
    fromCache = null;
    clearTimeout(spinner);
  }
  if (!quiet) refreshQuietly(name, seq, used);
}

// Fetch what the page showed again; redraw only if it changed and the user hasn't started using the page.
async function refreshQuietly(name, seq, keys) {
  let touched = false;
  const mark = () => { touched = true; };
  page.addEventListener('input', mark, { once: true });
  page.addEventListener('click', mark, { once: true });
  let changedAny = false;
  await Promise.all([...keys].map(async (key) => {
    const i = key.indexOf('{');
    const r = await window.lapwing.call(key.slice(0, i), JSON.parse(key.slice(i))).catch(() => null);
    if (!r || !r.ok) return;
    if (JSON.stringify(cache.get(key)) !== JSON.stringify(r.result)) changedAny = true;
    cache.set(key, r.result);
  }));
  page.removeEventListener('input', mark);
  page.removeEventListener('click', mark);
  const busy = page.contains(document.activeElement) && /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement.tagName);
  if (changedAny && !touched && !busy && seq === showing && current === name) show(name, { quiet: true });
}

// Warm the cache for every page right after the first one, so switching is instant from then on.
async function preload() {
  for (const name of Object.keys(pages)) {
    if (name === current) continue;
    fromCache = new Set();  // only for the page's first, synchronous read: later calls (Refresh, search) go fresh
    let draw;
    try { draw = pages[name](); } finally { fromCache = null; }
    await draw.catch(() => { /* shown when the page is opened */ });
  }
}

document.querySelectorAll('.nav').forEach((b) => b.addEventListener('click', () => show(b.dataset.page)));
$('#restartBtn').addEventListener('click', (ev) => restart(ev.target));
$('#bannerRestart').addEventListener('click', (ev) => restart(ev.target));
show('overview').then(preload);
refreshDot();
setInterval(refreshDot, 15000);
