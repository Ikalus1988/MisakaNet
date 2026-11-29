// Settings page for the MisakaNet plugin. Same origin as the electronic brain, so the shared
// config is the host's `/kv` object (see 手册 §4.8): read once on load, whole-object PUT on save.
//
// Why every field falls back to a default here: `/kv` starts as `{}`, and a half-filled object must
// mean "use the built-in behaviour", not "turn everything off".
const DEFAULTS = { remindEvery: 10, injectHook: true, defaultDomain: '', contributor: '' };

const $ = (id) => document.getElementById(id);

function applyConfig(cfg) {
  const merged = Object.assign({}, DEFAULTS, cfg || {});
  $('remindEvery').value = String(merged.remindEvery);
  $('injectHook').checked = merged.injectHook !== false;
  $('defaultDomain').value = String(merged.defaultDomain || '');
  $('contributor').value = String(merged.contributor || '');
}

function readForm() {
  const every = Number($('remindEvery').value);
  return {
    remindEvery: Number.isFinite(every) ? Math.max(0, Math.min(200, Math.round(every))) : DEFAULTS.remindEvery,
    injectHook: $('injectHook').checked,
    defaultDomain: $('defaultDomain').value.trim().slice(0, 64),
    contributor: $('contributor').value.trim().slice(0, 200),
  };
}

async function load() {
  try {
    const res = await fetch('/kv');
    applyConfig(await res.json());
  } catch (error) {
    // 读不到就用默认值，不要卡在一个空白页上。
    applyConfig({});
  }
}

$('save').onclick = async () => {
  const status = $('status');
  const payload = readForm();
  try {
    const res = await fetch('/kv', { method: 'PUT', body: JSON.stringify(payload) });
    if (res.status !== 204) throw new Error('HTTP ' + res.status);
    status.textContent = '已保存';
    // 让电子脑/面板热生效（同一插件的页面共用一个频道）。
    try {
      new BroadcastChannel('misakanet').postMessage({ type: 'settings-changed', config: payload });
    } catch (error) {
      /* 老宿主没有 BroadcastChannel：下次唤醒时自然生效 */
    }
  } catch (error) {
    status.textContent = '保存失败：' + (error && error.message ? error.message : '未知原因');
  }
};

void load();
