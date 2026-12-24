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
const READS = new Set(['overview', 'models', 'phones', 'audit', 'log', 'settings', 'mcp_list', 'policy_get']);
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
    toast('Agent restarted');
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
  if (isNaN(d)) return String(ts);
  const time = d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  const days = Math.round((new Date().setHours(0, 0, 0, 0) - new Date(d).setHours(0, 0, 0, 0)) / 864e5);
  if (days === 0) return `Today ${time}`;
  if (days === 1) return `Yesterday ${time}`;
  return `${d.toLocaleDateString([], { day: 'numeric', month: 'short', ...(days > 300 ? { year: 'numeric' } : {}) })}, ${time}`;
}

// Every 15 s: the sidebar dot, and the Overview page itself if it's open and something changed
async function refreshDot() {
  const before = JSON.stringify(cache.get('overview{}'));
  try {
    const o = await api('overview');
    $('#agentDot').className = 'dot ' + (!o.agent.running ? 'bad' : o.agent.connected === false ? 'warn' : 'ok');
    const typing = page.contains(document.activeElement) && /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement.tagName);
    if (current === 'overview' && !typing && JSON.stringify(o) !== before) show('overview', { quiet: true });
  } catch { $('#agentDot').className = 'dot bad'; }
}

// ---------------- building blocks: grouped lists, like the system settings app ----------------

function group(title, rows, foot) {
  return [
    title ? el('div', { class: 'group-title', text: title }) : null,
    el('div', { class: 'group' }, rows.filter(Boolean)),
    foot ? el('div', { class: 'group-foot', text: foot }) : null,
  ].filter(Boolean);
}

// label (with optional sub line) on the left, value or controls on the right; `go` makes the row open a page
function row(label, value, { sub, go, cls } = {}) {
  const r = el('div', { class: 'rowi' + (go ? ' link' : '') + (cls ? ' ' + cls : '') },
    el('div', { class: 'label' }, typeof label === 'string' ? el('div', { text: label }) : label,
      sub ? el('div', { class: 'sub', text: sub }) : null),
    el('div', { class: 'value' }, value == null ? [] : [value].flat().map((v) => typeof v === 'string' ? el('span', { text: v }) : v),
      go ? el('span', { class: 'chev', text: '›' }) : null));
  if (go) r.addEventListener('click', () => show(go));
  return r;
}

const status = (kind, text) => el('span', { class: 'status ' + kind, text });
const btn = (text, onclick, cls = '') => el('button', { class: 'btn ' + cls, text, onclick });

function agentState(a) {
  if (!a.running) return ['bad', 'Not running'];
  if (a.connected === false) return ['warn', 'Running, offline'];
  return ['ok', a.since ? `Running · connected ${when(a.since).replace(/^Today /, 'at ')}` : 'Running'];
}

// ---------------- pages ----------------

const pages = {
  async overview() {
    const o = await api('overview');
    const [kind, state] = agentState(o.agent);
    const main = o.primary_model;
    const last = o.last_activity;
    const phones = o.phones.map((p) => p.name).join(', ');
    return [
      el('div', { class: 'hero' }, el('img', { src: 'lapwing.png', alt: '' }),
        el('div', {}, el('div', { class: 'name', text: o.computer }), el('div', { class: 'state' }, status(kind, state)))),
      group('', [
        row('Main model', main ? main.label : 'None with a key', { go: 'models' }),
        row('Devices', phones || 'None paired', { go: 'phones' }),
        row('Connected apps', o.mcp_servers ? String(o.mcp_servers) : 'None', { go: 'mcp' }),
        row('Last action', last ? `${last.tool} · ${when(last.t)}` : 'None yet', { go: 'activity' }),
      ]),
      group('Models, in the order they\'re tried', o.providers.map((p) => row(p.label,
        p.has_key ? status('ok', p.needs_key ? 'Key saved' : 'No key needed') : status('bad', 'No key')))),
      group('Server', [row(o.paired ? 'Paired' : 'Not paired', el('span', { class: 'mono', text: o.server_url }))]),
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

    const wrap = el('div');
    function draw() {
      wrap.replaceChildren(...list.flatMap((p, i) => {
        const keyInput = el('input', { type: 'password', placeholder: p.has_key ? 'Paste the new key' : 'Paste API key',
          autocomplete: 'off', spellcheck: 'false' });
        const result = el('span', { class: 'muted' });
        const title = el('div', { class: 'keyline' }, el('span', { class: 'what', text: p.label }),
          i === firstUsable() ? el('span', { class: 'badge', text: 'Main' }) : null);
        const about = el('div', {}, title,
          p.note ? el('div', { class: 'sub', text: p.note }) : null,
          el('div', { class: 'sub mono', text: p.model + (p.supports_vision ? '' : ' · text only') + (p.skipped_private ? ' · off in Private mode' : '') }));
        const keyRow = p.needs_key ? row(el('div', { class: 'keyline' }, keyInput, btn('Save key', async () => {
          const key = keyInput.value.trim();
          if (!key) return toast('Paste a key first');
          try {
            await api('set_key', { name: p.name, key });
            keyInput.value = '';
            list.forEach((q) => { if (q.key_name === p.key_name) q.has_key = true; });
            draw(); changed('Key');
          } catch (e) { toast(e.message, 6000); }
        }, 'default'), p.key_page ? btn('Get a key', () => window.lapwing.open(p.key_page), 'plain') : null)) : null;
        if (keyRow && p.has_key) keyRow.classList.add('hidden');  // shown by "Replace key"
        return group(i === 0 ? 'Tried in this order. If one fails or hits a limit, the next takes over.' : '', [
          row(about, el('span', { class: 'arrows' },
            btn('↑', async () => { [list[i - 1], list[i]] = [list[i], list[i - 1]]; draw(); await save(list, 'Model order'); }, 'icon'),
            btn('↓', async () => { [list[i + 1], list[i]] = [list[i], list[i + 1]]; draw(); await save(list, 'Model order'); }, 'icon'),
          )),
          row(p.has_key ? status('ok', p.needs_key ? 'Key saved' : 'No key needed') : status('bad', 'No key yet'), [
            result,
            btn('Test', async (ev) => {
              ev.target.disabled = true; result.className = 'muted'; result.textContent = 'Testing…';
              try {
                const t = await api('test_model', { name: p.name });
                result.className = t.ok ? 'ok-text' : 'bad-text';
                result.textContent = t.ok ? `Works, ${t.seconds}s` : t.error;
              } catch (e) { result.className = 'bad-text'; result.textContent = e.message; }
              ev.target.disabled = false;
            }),
            i !== 0 ? btn('Make main', async () => { list = [list[i], ...list.filter((_, j) => j !== i)]; draw(); await save(list, 'Main model'); }) : null,
            btn('⋯', async () => {
              const choice = await window.lapwing.menu([
                p.needs_key ? { id: 'key', label: p.has_key ? 'Replace key…' : 'Paste key…' } : null,
                p.needs_key && p.key_page ? { id: 'get', label: 'Get a key in the browser' } : null,
                p.has_key && p.needs_key ? { id: 'delete', label: 'Delete saved key' } : null,
                '-',
                list.length > 1 ? { id: 'remove', label: `Remove ${p.label}` } : null,
              ].filter(Boolean));
              if (choice === 'key') { keyRow.classList.remove('hidden'); keyInput.focus(); }
              if (choice === 'get') window.lapwing.open(p.key_page);
              if (choice === 'delete') {
                if (!confirm(`Delete the saved key for ${p.label}?`)) return;
                await api('set_key', { name: p.name, key: '' });
                list.forEach((q) => { if (q.key_name === p.key_name) q.has_key = false; });
                draw(); changed('Key');
              }
              if (choice === 'remove') { list = list.filter((_, j) => j !== i); draw(); await save(list); }
            }, 'icon'),
          ]),
          keyRow,
        ]);
      }));
      wrap.querySelectorAll('.arrows .btn').forEach((b, k) => { b.disabled = k === 0 || k === list.length * 2 - 1; });
    }
    draw();

    const presets = el('select', {});
    const fill = () => presets.replaceChildren(el('option', { value: '', text: 'Choose a model…' }),
      ...m.presets.map((x) => el('option', { value: x.model, text: `${x.label}  ·  ${x.note}` })));
    fill();
    presets.addEventListener('change', async () => {
      const x = m.presets.find((y) => y.model === presets.value);
      if (!x) return;
      const entry = { ...x, needs_key: x.needs_key !== false, has_key: false, key_name: x.name };
      const same = list.findIndex((p) => p.name === x.name); // Claude Sonnet replaces Claude Opus in place
      if (same >= 0) list[same] = { ...entry, has_key: list[same].has_key };
      else list.push(entry);
      const r = await save(list, 'Model');
      list = r.providers.map((p) => ({ ...p }));
      m.presets = r.presets;
      draw(); fill();
    });

    return [
      wrap,
      group('Add a model', [row('Model', presets)],
        `Keys go straight into this computer's ${window.lapwingPlatform === 'win32' ? 'Credential Manager' : 'keychain'} and are never shown again.` +
        (m.using_defaults ? ' You\'re using the built-in defaults; any change here saves your own list.' : '')),
    ];
  },

  async phones() {
    const [r, inv] = await Promise.all([api('phones'), api('invite_list')]);
    const devices = r.phones.filter((p) => p.kind !== 'guest');
    const guestRows = inv.invites.map((i) => {
      const left = Math.max(0, Math.round((i.expires * 1000 - Date.now()) / 60000));
      const what = i.apps.length ? `may use ${i.apps.join(', ')}` : 'can watch only';
      return row(i.guest ? `${i.guest} is watching` : 'Invite not used yet', btn(i.guest ? 'Stop' : 'Cancel', async (ev) => {
        ev.target.disabled = true;
        await api('invite_stop', { id: i.id });
        changed(i.guest ? `${i.guest} is out` : 'Invite cancelled'); show('phones', { quiet: true });
      }, i.guest ? 'danger' : ''), { sub: `${what} · ends in ${left} min` });
    });
    const rows = devices.length ? devices.map((p) => row(p.name, btn('Remove', async () => {
      if (!confirm(`Remove ${p.name}? It will no longer be able to reach this computer.`)) return;
      await api('remove_phone', { id: p.id }); changed(`${KIND_NAMES[p.kind] || 'Device'} removed`); show('phones');
    }, 'danger'), { sub: `${KIND_NAMES[p.kind] || 'Phone'} · ${p.added_by ? `added by ${p.added_by},` : 'paired'} ${when(p.added)}` }))
      : [el('div', { class: 'empty', text: 'Pair your phone, or a web browser on another computer, to reach this computer and see its screen.' })];
    return [
      group('Paired devices', rows, 'Everything between a device and this computer is end-to-end encrypted.'),
      el('div', { class: 'actions' }, btn('Pair a browser…', pairBrowser), btn('Pair a phone…', pairPhone, 'default')),
      group('Guests', guestRows.length ? guestRows : [el('div', { class: 'empty', text: 'Let someone see your screen for a while, from a link: no account, and you let them in here when they open it.' })],
        'A guest sees your screen (Lapwing itself is always hidden) and can use only the apps you pick. No files, folders or agent.'),
      el('div', { class: 'actions' }, btn('Invite someone…', inviteSomeone)),
    ];
  },

  async permissions() {
    const r = await api('policy_get');
    if (!r.phones.length) {
      return group('', [el('div', { class: 'empty', text: 'Pair a phone or a browser first (Devices). Then choose here what it may see and use on this computer.' })]);
    }
    const out = [levelGuide()];
    if (r.tampered) {
      out.push(el('div', { class: 'notice alert' }, el('span', { text: 'The rules file was changed outside Lapwing, so every phone is locked out of all folders and apps. Choose the rules again below.' })));
    }
    for (const p of r.phones) out.push(...phoneRules(p, r));
    out.push(el('div', { class: 'group-foot', text: confirmHint(r) }));
    return out;
  },

  async activity() {
    let tab = 'actions';
    const search = el('input', { type: 'text', placeholder: 'Search actions' });
    const body = el('div');
    async function draw() {
      if (tab === 'actions') {
        const { entries } = await api('audit', { limit: 300, query: search.value });
        if (!entries.length) {
          return body.replaceChildren(...group('', [el('div', { class: 'empty', text: search.value ? 'No actions match.' : 'Actions the agent takes will show up here.' })]));
        }
        body.replaceChildren(...group('', entries.map((e) => {
          const args = Object.entries(e.args || {}).map(([k, v]) => `${k}: ${typeof v === 'string' ? v : JSON.stringify(v)}`).join('\n');
          if (!e.tool && e.policy) return policyRow(e);
          const result = e.approved === false ? status('bad', 'Denied') : e.ok === false ? status('bad', 'Failed') : status('ok', 'Done');
          return row(el('div', {}, el('div', { class: 'what', text: e.tool + (e.risk && e.risk !== 'low' ? ` · ${e.risk} risk` : '') }),
            args ? el('div', { class: 'args selectable', text: args }) : null,
            e.summary || e.detail ? el('div', { class: 'sub', text: [e.summary, e.detail].filter(Boolean).join(' · ') }) : null),
          [result, el('span', { class: 'muted', text: when(e.t) })], { cls: 'act' });
        })));
      } else {
        const { lines } = await api('log', { limit: 400 });
        const pre = el('pre', { class: 'log', text: lines.join('\n') || 'The agent hasn\'t written a log yet.' });
        body.replaceChildren(el('div', { class: 'group' }, pre));
        pre.scrollTop = pre.scrollHeight;
      }
    }
    const seg = el('div', { class: 'segmented' }, [['actions', 'Actions'], ['log', 'Agent log']].map(([t, label]) =>
      el('button', { class: t === tab ? 'on' : '', text: label, onclick: (ev) => {
        tab = t; seg.querySelectorAll('button').forEach((b) => b.classList.toggle('on', b === ev.target));
        search.classList.toggle('hidden', t !== 'actions'); draw(); } })));
    search.addEventListener('input', () => { clearTimeout(search.t); search.t = setTimeout(draw, 250); });
    await draw();
    return [el('div', { class: 'toolbar' }, seg, search, btn('Refresh', draw)), body];
  },

  async mcp() {
    const { servers } = await api('mcp_list');
    const name = el('input', { type: 'text', placeholder: 'files', class: 'wide' });
    const kind = el('select', {}, el('option', { value: 'command', text: 'Runs on this computer' }), el('option', { value: 'url', text: 'Remote URL' }));
    const target = el('input', { type: 'text', class: 'wide mono', placeholder: 'npx -y @modelcontextprotocol/server-filesystem ~/Documents' });
    kind.addEventListener('change', () => { target.placeholder = kind.value === 'url' ? 'https://example.com/mcp' : 'npx -y @modelcontextprotocol/server-filesystem ~/Documents'; });
    const rows = servers.length ? servers.map((s) => {
      const out = el('span', { class: 'muted' });
      return row(el('div', {}, el('div', { class: 'what', text: s.name + (s.enabled ? '' : ' · off') }),
        el('div', { class: 'args selectable', text: s.url || [s.command, ...(s.args || [])].join(' ') })), [
        out,
        btn('Check', async (ev) => {
          ev.target.disabled = true; out.textContent = 'Connecting…';
          try {
            const r = (await api('mcp_check', { name: s.name })).servers[s.name];
            out.textContent = r.tools.length ? `${r.status} · ${r.tools.length} tools` : r.status;
            out.title = r.tools.join(', ');
          } catch (e) { out.textContent = e.message; }
          ev.target.disabled = false;
        }),
        btn('Remove', async () => { await api('mcp_remove', { name: s.name }); changed('Connected app removed'); show('mcp'); }, 'danger'),
      ], { cls: 'act' });
    }) : [el('div', { class: 'empty', text: 'Connect apps like your calendar, notes or GitHub, and their tools become the agent\'s tools.' })];
    return [
      group('Connected apps (MCP servers)', rows, 'Read-only tools run freely. Anything else asks on your phone, once per task.'),
      group('Add an app', [
        row('Name', name),
        row('Type', kind),
        row(kind.value === 'url' ? 'URL' : 'Command', target),
      ]),
      el('div', { class: 'actions' }, btn('Add', async () => {
        const v = target.value.trim();
        if (!name.value.trim() || !v) return toast('Give it a name and a command or URL');
        const parts = v.match(/(?:[^\s"']+|"[^"]*"|'[^']*')+/g).map((p) => p.replace(/^["']|["']$/g, ''));
        const body = kind.value === 'url' ? { name: name.value.trim(), url: v } : { name: name.value.trim(), command: parts[0], args: parts.slice(1) };
        try { await api('mcp_save', body); changed('Connected app'); show('mcp'); } catch (e) { toast(e.message, 6000); }
      }, 'default')),
    ];
  },

  async settings() {
    const s = await api('settings');
    const inputs = {};
    const field = (k, type) => {
      const i = el('input', { type, class: type === 'checkbox' ? 'switch' : type === 'text' ? 'wide mono' : '' });
      if (type === 'checkbox') i.checked = !!s[k]; else i.value = s[k];
      inputs[k] = [i, type];
      return i;
    };
    return [
      group('Agent', [
        row('Steps per task', field('max_agent_steps', 'number'), { sub: 'How many steps one request may take before it pauses.' }),
        row('Approval timeout', [field('approval_timeout_s', 'number'), 'seconds'], { sub: 'How long to wait for you to approve on your phone.' }),
        row('Memory before summarizing', [field('context_budget_chars', 'number'), 'characters'], { sub: 'Long tasks are summarized past this size.' }),
      ]),
      group('Live screen', [
        row('Frame rate', [field('stream_fps', 'number'), 'fps']),
        row('Width', [field('stream_max_width', 'number'), 'px'], { sub: 'Sharper uses more data.' }),
        row('Allow take-over from your phone', field('remote_control', 'checkbox'), { sub: 'Tap and type on this computer from the live screen.' }),
      ]),
      group('Privacy', [
        row('Private mode', field('private_mode', 'checkbox'), { sub: 'Use only local models (Ollama). Nothing leaves this computer.' }),
      ]),
      group('Connection', [row('Server', field('server_url', 'text'))], 'Saved in ~/.deskpilot/config.yaml.'),
      el('div', { class: 'actions' }, btn('Save', async () => {
        const body = {};
        for (const [k, [i, type]] of Object.entries(inputs)) body[k] = type === 'checkbox' ? i.checked : type === 'number' ? Number(i.value) : i.value;
        try { await api('set_settings', body); changed('Settings'); } catch (e) { toast(e.message, 6000); }
      }, 'default')),
    ];
  },
};

// ---------------- permissions ----------------

const LEVEL_NAMES = {
  folder: { none: 'Hidden', view: 'See names', read: 'Read', write: 'Change' },
  app: { none: 'Hidden', view: 'See only', read: 'Open and read', write: 'Use fully' },
};
// what each level lets the phone (and the agent working for it) do, in plain words
const LEVEL_HELP = {
  folder: {
    none: 'Invisible to the phone: not listed, not searched, not opened.',
    view: 'Sees the names, sizes and dates of files here, but can’t open them.',
    read: 'Opens and reads files here, and can have them sent to the phone. Can’t change anything.',
    write: 'Reads, creates, edits, renames and moves files here.',
  },
  app: {
    none: 'Blacked out on the live screen and in screenshots. The agent and take-over can’t touch it.',
    view: 'Visible on the screen, but no clicking or typing in it, and the agent can’t read inside it.',
    read: 'The agent can open it and read what’s in its window. No clicking or typing.',
    write: 'Click, type and use it like you would, from the agent or by taking control.',
  },
};
const DELETE_HELP = 'Also allow deleting files here. Unticked, nothing here can be deleted.';
const PRESETS = [['owner', 'Full access'], ['trusted', 'Trusted'], ['viewer', 'View only'], ['guest', 'Guest']];
const PRESET_HELP = {
  owner: 'Every folder and app, plus commands and scripts (those still ask on the phone before they run).',
  custom: 'Your own folder and app rules, below.',
  trusted: 'Change files in your home folder (no deleting) and use any app. No shell or scripts.',
  viewer: 'See file names and the screen; no clicking, typing or changing anything.',
  guest: 'Only Downloads/Lapwing, for files sent from the phone. Apps can be seen, not used.',
};

function confirmHint(r) {
  const how = r.touch_id ? 'Touch ID' : window.lapwingPlatform === 'win32' ? 'Windows Hello' : 'your password';
  return `Making rules stricter applies at once. Giving a phone more access asks for ${how}` +
    (r.touch_id ? '.' : ', and only while no phone has the Lapwing app open (a connected phone could be controlling this screen).');
}

function levelSelect(kind, value, onchange) {
  const s = el('select', { onchange: () => onchange(s.value) },
    Object.entries(LEVEL_NAMES[kind]).map(([v, label]) => el('option', { value: v, text: label })));
  s.value = value;
  return s;
}

async function confirmed(btnEl, work, waitText) {
  const label = btnEl ? btnEl.textContent : '';
  if (btnEl) { btnEl.disabled = true; btnEl.textContent = waitText || 'Saving…'; }
  try {
    await work();
    return true;
  } catch (e) {
    toast(e.message, 7000);
    return false;
  } finally {
    if (btnEl) { btnEl.disabled = false; btnEl.textContent = label; }
  }
}

// the legend at the top of the Permissions page: what each choice means
function levelGuide() {
  const table = (title, kind, extra) => el('div', { class: 'guide-col' }, el('div', { class: 'guide-title', text: title }),
    ...Object.entries(LEVEL_NAMES[kind]).map(([v, name]) => el('div', { class: 'guide-row' },
      el('div', { class: 'guide-name', text: name }), el('div', { class: 'guide-text', text: LEVEL_HELP[kind][v] }))),
    ...(extra ? [extra] : []));
  const presets = el('div', { class: 'guide-col' }, el('div', { class: 'guide-title', text: 'Access' }),
    ...PRESETS.map(([k, name]) => el('div', { class: 'guide-row' },
      el('div', { class: 'guide-name', text: name }), el('div', { class: 'guide-text', text: PRESET_HELP[k] }))));
  const d = el('details', { class: 'guide' },
    el('summary', { text: 'What do Hidden, See names, Read, Change and the rest mean?' }),
    el('div', { class: 'guide-body' },
      presets,
      table('Folders', 'folder', el('div', { class: 'guide-row' }, el('div', { class: 'guide-name', text: '+ Delete' }),
        el('div', { class: 'guide-text', text: 'With Change, may also delete files there. Without it, nothing can be deleted.' }))),
      table('Apps', 'app'),
      el('div', { class: 'guide-note', text: 'A folder inside another follows its own rule, so you can open ~/Documents for reading and hide ~/Documents/Private. '
        + 'Folders and apps that aren’t listed are hidden. Commands, scripts and terminal tools work only with Full access, since they could get around every rule. '
        + 'Whatever you choose, the agent checks it before every action and refuses what isn’t allowed; after 5 refusals in 10 minutes the phone is paused.' })));
  try { d.open = localStorage.getItem('guideOpen') !== '0'; } catch { d.open = true; }
  d.addEventListener('toggle', () => { try { localStorage.setItem('guideOpen', d.open ? '1' : '0'); } catch { /* fine */ } });
  return d;
}

function phoneRules(p, r) {
  const draft = { folders: structuredClone(p.folders), apps: structuredClone(p.apps), apps_default: p.apps_default };
  const current = p.full_access ? 'owner' : p.preset;
  const head = el('div', { class: 'rules-phone' }, el('h2', { text: p.kind === 'browser' ? `${p.name} · browser` : p.name }),
    p.paused ? status('bad', 'Paused') : status('ok', p.full_access ? 'Full access' : current === 'custom' ? 'Custom rules' : PRESETS.find(([k]) => k === current)?.[1] || current));
  const out = [head];

  if (p.paused) {
    out.push(...group('', [row('Paused', btn('Resume…', async (ev) => {
      if (await confirmed(ev.target, () => api('policy_resume', { phone: p.id }), 'Confirm on this computer…')) toast(`${p.name} can use this computer again`);
      show('permissions', { quiet: true });
    }, 'default'), { sub: p.paused_reason || 'Nothing reaches this computer from this phone until you resume it.' })]));
  }

  const seg = el('div', { class: 'segmented' }, PRESETS.map(([k, label]) => el('button', {
    class: k === current ? 'on' : '', text: label, title: PRESET_HELP[k],
    onclick: async (ev) => {
      if (k === current) return;
      if (await confirmed(ev.target, () => api('policy_set', { phone: p.id, preset: k }), 'Confirm…')) toast(`${p.name}: ${label}`);
      show('permissions', { quiet: true });
    },
  })));
  out.push(...group('Access', [row(seg, null, { sub: PRESET_HELP[current] || PRESET_HELP.custom })]));
  if (p.full_access) {
    out.push(el('div', { class: 'actions' }, btn('Pause this phone', async (ev) => {
      if (await confirmed(ev.target, () => api('policy_pause', { phone: p.id }))) toast(`${p.name} is paused`);
      show('permissions', { quiet: true });
    })));
    return out;
  }

  const save = btn('Save rules', async (ev) => {
    if (await confirmed(ev.target, () => api('policy_set', { phone: p.id, ...draft }), 'Confirm on this computer…')) toast('Rules saved');
    show('permissions', { quiet: true });
  }, 'default');
  save.disabled = true;
  const dirty = () => { save.disabled = false; };

  const folderRows = el('div', { class: 'group' });
  const drawFolders = () => folderRows.replaceChildren(...Object.keys(draft.folders).sort().map((path) => {
    const rule = draft.folders[path];
    const del = el('input', { type: 'checkbox', onchange: () => { rule.delete = del.checked; dirty(); drawFolders(); } });
    del.checked = !!rule.delete;
    return row(el('div', { class: 'mono selectable', text: path === '~' ? 'Home folder (~)' : path }), [
      rule.level === 'write' ? el('label', { class: 'check', title: DELETE_HELP }, del, 'Delete') : null,
      levelSelect('folder', rule.level, (v) => { rule.level = v; if (v !== 'write') rule.delete = false; dirty(); drawFolders(); }),
      el('button', { class: 'icon-btn', text: '✕', title: 'Remove this rule', onclick: () => { delete draft.folders[path]; dirty(); drawFolders(); } }),
    ].filter(Boolean), { sub: LEVEL_HELP.folder[rule.level] + (rule.level === 'write' ? rule.delete ? ' Can delete too.' : ' No deleting.' : '') });
  }), ...(Object.keys(draft.folders).length ? [] : [el('div', { class: 'empty', text: 'No folders: the phone sees none.' })]));
  drawFolders();

  const appRows = el('div', { class: 'group' });
  const drawApps = () => appRows.replaceChildren(
    ...Object.entries(draft.apps).sort((a, b) => (a[1].name || a[0]).localeCompare(b[1].name || b[0])).map(([key, rule]) =>
      row(el('div', { text: rule.name || key, title: key }), [
        levelSelect('app', rule.level, (v) => { rule.level = v; dirty(); drawApps(); }),
        el('button', { class: 'icon-btn', text: '✕', title: 'Remove this rule', onclick: () => { delete draft.apps[key]; dirty(); drawApps(); } }),
      ], { sub: LEVEL_HELP.app[rule.level] })),
    row('Every other app', levelSelect('app', draft.apps_default, (v) => { draft.apps_default = v; dirty(); drawApps(); }),
      { sub: LEVEL_HELP.app[draft.apps_default] + ' Finder, File Explorer and terminals are never more than “See only” here; Lapwing itself is always hidden.' }));
  drawApps();

  // type a name: apps installed on this computer that match, to pick from
  const appName = el('input', { type: 'text', placeholder: 'Search apps on this computer, e.g. Spotify', class: 'wide' });
  const matches = el('div', { class: 'group hidden' });
  const addApp = async (pick) => {
    try {
      const { key, name } = pick || await api('policy_app_key', { name: appName.value });
      draft.apps[key] = draft.apps[key] || { level: 'view', name };
      appName.value = '';
      matches.classList.add('hidden');
      dirty(); drawApps();
    } catch (e) { toast(e.message, 6000); }
  };
  const search = async () => {
    const q = appName.value.trim();
    if (!q) { matches.classList.add('hidden'); return; }
    let found = [];
    try { ({ apps: found } = await window.lapwing.call('policy_app_search', { query: q }).then((r) => r.result || { apps: [] })); } catch { /* typed on */ }
    if (appName.value.trim() !== q) return;  // typed more meanwhile
    matches.replaceChildren(...(found.length
      ? found.map((a) => row(a.name, draft.apps[a.key] ? el('span', { class: 'muted', text: 'Added' }) : btn('Add', () => addApp(a)),
        { sub: a.key !== a.name.toLowerCase() ? a.key : undefined, cls: 'link' }))
      : [el('div', { class: 'empty', text: `No installed app matches “${q}”. Press Add to add it by name anyway.` })]));
    matches.classList.remove('hidden');
  };
  appName.addEventListener('input', () => { clearTimeout(appName.t); appName.t = setTimeout(search, 150); });
  appName.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && appName.value.trim()) addApp();
    if (e.key === 'Escape') matches.classList.add('hidden');
  });

  out.push(
    el('div', { class: 'group-title', text: 'Folders' }), folderRows,
    el('div', { class: 'actions' }, btn('Add folder…', async () => {
      const path = await window.lapwing.pickFolder();
      if (!path) return;
      draft.folders[path] = draft.folders[path] || { level: 'read', delete: false };
      dirty(); drawFolders();
    })),
    el('div', { class: 'group-title', text: 'Apps' }), appRows,
    el('div', { class: 'actions' }, appName, btn('Add', () => appName.value.trim() && addApp())), matches,
    el('div', { class: 'actions' },
      btn('Pause this phone', async (ev) => {
        if (await confirmed(ev.target, () => api('policy_pause', { phone: p.id }))) toast(`${p.name} is paused`);
        show('permissions', { quiet: true });
      }),
      save),
  );
  return out;
}

function policyRow(e) {
  const kinds = { denied: ['bad', 'Blocked'], changed: ['ok', 'Rules changed'], requested: ['warn', 'Asked for more'] };
  const [kind, label] = kinds[e.policy] || ['warn', e.policy];
  const what = e.policy === 'denied'
    ? e.via === 'clipboard paste' ? `Paste into ${e.app}: copied, not pasted`
      : e.via === 'clipboard' ? 'Clipboard held a password: not sent to the phone'
      : e.asked ? `Asked the agent: ${e.asked}`
      : `${e.need ? e.need + ' ' : ''}${e.path || e.app || e.tool || ''}${e.via ? ` (${e.via})` : ''}`
    : e.policy === 'changed' ? (e.loosened && e.loosened.length ? `More access: ${e.loosened.join(' · ')}` : `Stricter or same${e.preset ? ` · ${e.preset}` : ''}`)
      : (e.changes || []).join(' · ');
  return row(el('div', {}, el('div', { class: 'what', text: 'Permission rules' }), el('div', { class: 'sub', text: what })),
    [status(kind, label), el('span', { class: 'muted', text: when(e.t) })], { cls: 'act' });
}

const TITLES = { overview: 'Overview', models: 'Models and keys', phones: 'Devices', permissions: 'Permissions', activity: 'Activity', mcp: 'Connected apps', settings: 'Settings' };

// ---------------- pairing ----------------

const KIND_NAMES = { phone: 'Phone', browser: 'Browser', guest: 'Guest' };

// someone without an account watches (and maybe uses some apps) for a while, from a link; let in here
function inviteSomeone() {
  const sheet = $('#sheet');
  const close = () => $('#modal').classList.add('hidden');
  let minutes = 60;
  const apps = new Map(); // key -> name
  const LENGTHS = [[30, '30 min'], [60, '1 hour'], [240, '4 hours']];
  const lengthSeg = el('div', { class: 'segmented' }, LENGTHS.map(([m, label]) => {
    const b = el('button', { class: m === minutes ? 'on' : '', text: label, onclick: () => {
      minutes = m; lengthSeg.querySelectorAll('button').forEach((x) => x.classList.toggle('on', x === b));
    } });
    return b;
  }));
  const picked = el('div', { class: 'chips' });
  const drawPicked = () => picked.replaceChildren(...(apps.size
    ? [...apps].map(([k, n]) => el('span', { class: 'chip' }, n, el('button', { class: 'icon-btn', text: '✕', title: `Don't let them use ${n}`, onclick: () => { apps.delete(k); drawPicked(); } })))
    : [el('span', { class: 'muted', text: 'Watch only: they can\u2019t click or type anything.' })]));
  drawPicked();
  const search = el('input', { type: 'text', placeholder: 'Let them use an app, e.g. Excel', class: 'wide' });
  const matches = el('div', { class: 'group hidden' });
  search.addEventListener('input', () => {
    clearTimeout(search.t);
    search.t = setTimeout(async () => {
      const q = search.value.trim();
      if (!q) { matches.classList.add('hidden'); return; }
      const r = await window.lapwing.call('policy_app_search', { query: q }).then((x) => x.result || { apps: [] }, () => ({ apps: [] }));
      if (search.value.trim() !== q) return;
      matches.replaceChildren(...r.apps.map((a) => row(a.name, btn('Add', () => { apps.set(a.key, a.name); search.value = ''; matches.classList.add('hidden'); drawPicked(); }), { cls: 'link' })));
      matches.classList.toggle('hidden', !r.apps.length);
    }, 150);
  });
  const make = btn('Make the link', async (ev) => {
    ev.target.disabled = true; ev.target.textContent = 'Making…';
    try {
      const r = await api('invite_create', { minutes, apps: [...apps].map(([key, name]) => ({ key, name })) });
      showInviteLink(r, [...apps.values()]);
    } catch (e) { toast(e.message, 7000); ev.target.disabled = false; ev.target.textContent = 'Make the link'; }
  }, 'default');
  sheet.replaceChildren(el('h2', { text: 'Invite someone' }),
    el('p', { text: 'They open a link in any browser, with no account. You\u2019re asked here to let them in, and a bar shows while they watch, with Stop.' }),
    el('div', { class: 'group-title', text: 'For how long' }), lengthSeg,
    el('div', { class: 'group-title', text: 'What they may do' }), picked, search, matches,
    el('div', { class: 'actions' }, btn('Cancel', close), make));
  $('#modal').classList.remove('hidden');
}

function showInviteLink(r, appNames) {
  const sheet = $('#sheet');
  const close = () => { $('#modal').classList.add('hidden'); show('phones', { quiet: true }); };
  const link = el('input', { type: 'text', value: r.link, readonly: true });
  const until = new Date(r.expires * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  sheet.replaceChildren(el('h2', { text: 'Send this link' }),
    el('p', { text: `Send it to the person you want to show your screen (email, chat). It works for one person, until ${until}. When they open it, you\u2019ll be asked here to let them in.` }),
    link,
    el('p', { class: 'muted', text: appNames.length ? `They can watch and use ${appNames.join(', ')}.` : 'They can watch only.' }),
    el('div', { class: 'actions' }, btn('Done', close), btn('Copy link', async (e) => {
      try { await navigator.clipboard.writeText(r.link); e.target.textContent = 'Copied'; } catch { link.select(); }
    }, 'default')));
}
let pairingKind = 'phone';

// a browser on another computer: choose its access first (it's in force before the browser connects)
function pairBrowser() {
  const sheet = $('#sheet');
  let preset = 'guest';
  const help = el('p', { class: 'muted', text: PRESET_HELP[preset] });
  const seg = el('div', { class: 'segmented' }, PRESETS.map(([k, label]) => {
    const b = el('button', { class: k === preset ? 'on' : '', text: label, onclick: () => {
      preset = k; help.textContent = PRESET_HELP[k];
      seg.querySelectorAll('button').forEach((x) => x.classList.toggle('on', x === b));
    } });
    return b;
  }));
  sheet.replaceChildren(el('h2', { text: 'Pair a browser' }),
    el('p', { text: 'Reach this computer from a web browser on another computer, with nothing to install there. First choose what that browser may do:' }),
    seg, help,
    el('p', { class: 'muted', text: 'You can change it any time under Permissions; giving it more access later asks for confirmation here.' }),
    el('div', { class: 'actions' }, btn('Cancel', () => $('#modal').classList.add('hidden')),
      btn('Continue', () => pairPhone({ kind: 'browser', preset }), 'default')));
  $('#modal').classList.remove('hidden');
}

async function pairPhone(opts) {
  const args = opts && opts.kind === 'browser' ? opts : { kind: 'phone' };
  pairingKind = args.kind;
  const what = args.kind === 'browser' ? 'browser' : 'phone';
  const sheet = $('#sheet');
  const close = () => { window.lapwing.pairCancel(); $('#modal').classList.add('hidden'); };
  sheet.replaceChildren(el('h2', { text: `Pair a ${what}` }), el('p', { text: 'Getting a pairing code…' }),
    el('div', { class: 'actions' }, btn('Cancel', close)));
  $('#modal').classList.remove('hidden');
  const r = await window.lapwing.pairStart(args);
  if ($('#modal').classList.contains('hidden')) return;
  if (r && r.ok) {
    sheet.replaceChildren(el('h2', { text: `${r.result.phone} is paired` }),
      ...(pairingKind === 'browser'
        // the running agent picks up a new browser by itself (SecureLink reloads unknown keys)
        ? [el('p', { text: 'It can now reach this computer, end-to-end encrypted, with the access you chose. Open your computer in that browser.' }),
          el('div', { class: 'actions' }, btn('Done', () => { close(); changed(KIND_NAMES.browser); show('phones'); }, 'default'))]
        : [el('p', { text: 'It can now reach this computer, end-to-end encrypted. Restart the agent to start using it.' }),
          el('div', { class: 'actions' }, btn('Later', () => { close(); changed(KIND_NAMES[pairingKind]); show('phones'); }),
            btn('Restart agent', async (ev) => { await restart(ev.target); close(); }, 'default'))]));
  } else {
    sheet.replaceChildren(el('h2', { text: 'Pairing stopped' }), el('p', { text: (r && r.error) || 'Cancelled.' }),
      el('div', { class: 'actions' }, btn('Close', close)));
  }
}

window.lapwing.onPair((ev) => {
  if (ev.event !== 'qr') return;
  const qr = el('div', { class: 'qr' });
  qr.innerHTML = ev.svg; // SVG made by our own bridge (segno), not by the agent or a web page
  const mins = Math.max(1, Math.round((ev.expires_at * 1000 - Date.now()) / 60000));
  const cancel = btn('Cancel', () => { window.lapwing.pairCancel(); $('#modal').classList.add('hidden'); });
  if (pairingKind === 'browser') {
    const copy = btn('Copy link', async (e) => {
      try { await navigator.clipboard.writeText(ev.url); e.target.textContent = 'Copied'; } catch { link.select(); }
    }, 'default');
    const link = el('input', { type: 'text', value: ev.url, readonly: true });
    $('#sheet').replaceChildren(el('h2', { text: 'Pair a browser' }),
      el('p', { text: 'On the other computer, open this link in Chrome, Edge, Firefox or Safari and sign in to your Lapwing account. Send it to yourself (AirDrop, Messages, email), or open the Lapwing web app there and scan this code with its camera.' }),
      qr, link,
      el('p', { class: 'muted', text: `Expires in about ${mins} min. Anyone with this link and your Lapwing sign-in could pair, so keep it to yourself.` }),
      el('div', { class: 'actions' }, cancel, copy));
    return;
  }
  $('#sheet').replaceChildren(el('h2', { text: 'Pair a phone' }),
    el('p', { text: 'In the Lapwing app on your phone, choose Pair laptop, then scan this code.' }), qr,
    el('p', { text: `Expires in about ${mins} min. No camera? Paste this link in the app:` }),
    el('input', { type: 'text', value: ev.url, readonly: true }),
    el('div', { class: 'actions' }, cancel));
});

// ---------------- navigation ----------------

let showing = 0;

async function show(name, { quiet = false } = {}) {
  const seq = ++showing;
  current = name;
  $('#title').textContent = TITLES[name];
  document.querySelectorAll('.nav').forEach((b) => b.classList.toggle('active', b.dataset.page === name));
  // "Loading…" only if nothing can be drawn quickly (first visit, before the preload got there)
  const spinner = quiet ? null : setTimeout(() => {
    if (seq === showing) page.replaceChildren(el('p', { class: 'muted', text: 'Loading…' }));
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
    if (seq === showing) page.replaceChildren(...group('Couldn\'t load this page', [el('pre', { class: 'log selectable', text: e.message })]));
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

// match the system: platform proportions, the user's accent color, and the window material if there is one
function applyTheme(t) {
  if (!t) return;
  window.lapwingPlatform = t.platform;
  document.documentElement.classList.toggle('mac', t.platform === 'darwin');
  document.documentElement.classList.toggle('win', t.platform === 'win32');
  document.body.classList.toggle('no-material', !t.material);
  if (t.accent && /^#[0-9a-f]{6}$/i.test(t.accent)) {
    const root = document.documentElement.style;
    root.setProperty('--accent', t.accent);
    const [r, g, b] = [1, 3, 5].map((i) => parseInt(t.accent.slice(i, i + 2), 16));
    root.setProperty('--accent-text', 0.299 * r + 0.587 * g + 0.114 * b > 170 ? '#111111' : '#ffffff');
  }
}
window.lapwing.theme().then(applyTheme);
window.lapwing.onTheme(applyTheme);

document.querySelectorAll('.nav').forEach((b) => b.addEventListener('click', () => show(b.dataset.page)));
$('#restartBtn').addEventListener('click', (ev) => restart(ev.target));
$('#bannerRestart').addEventListener('click', (ev) => restart(ev.target));
// opened from the menu bar's Permissions… item: that page first
const firstPage = new URLSearchParams(location.search).get('page');
show(pages[firstPage] ? firstPage : 'overview').then(preload);
window.lapwing.onShowPage((name) => { if (pages[name]) show(name); });
refreshDot();
setInterval(refreshDot, 15000);
