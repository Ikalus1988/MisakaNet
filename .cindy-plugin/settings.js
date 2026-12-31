// Settings page for the MisakaNet plugin. Same origin as the electronic brain, so the shared
// config is the host's `/kv` object (see 手册 §4.8): read once on load, whole-object PUT on save.
// No external requests.
const DEFAULTS = {
  injectHook: true,
  injectTokenBudget: 1200,
  unattendedDrafts: true,
  draftAutoSubmit: false,
  autoDraftFailures: true,
  draftDailyQuota: 20,
  autoFailureLookup: true,
  localMemory: true,
  defaultDomain: '',
  contributor: '',
  clearLocalMemoryAt: 0,
};

const $ = (id) => document.getElementById(id);

// The "clear the local memory" stamp and hidden fields (autoDraftFailures / draftDailyQuota)
// live in /kv too; keep them when saving other settings.
let clearStamp = 0;
let loadedConfig = Object.assign({}, DEFAULTS);

function normalizeBudget(value) {
  const num = Number(value);
  return Number.isFinite(num) && num > 0 ? Math.min(20000, Math.max(100, Math.floor(num))) : DEFAULTS.injectTokenBudget;
}
function normalizeQuota(value) {
  const num = Number(value);
  return Number.isFinite(num) && num >= 0 ? Math.min(200, Math.floor(num)) : DEFAULTS.draftDailyQuota;
}

function applyConfig(cfg) {
  loadedConfig = Object.assign({}, DEFAULTS, cfg || {});
  clearStamp = Number(loadedConfig.clearLocalMemoryAt) || 0;
  $('injectHook').checked = loadedConfig.injectHook !== false;
  $('autoFailureLookup').checked = loadedConfig.autoFailureLookup !== false;
  $('injectTokenBudget').value = String(normalizeBudget(loadedConfig.injectTokenBudget));
  $('unattendedDrafts').checked = loadedConfig.unattendedDrafts !== false;
  $('draftAutoSubmit').checked = loadedConfig.draftAutoSubmit === true;
  $('localMemory').checked = loadedConfig.localMemory !== false;
  $('defaultDomain').value = String(loadedConfig.defaultDomain || '');
  $('contributor').value = String(loadedConfig.contributor || '');
}

function readForm() {
  return {
    injectHook: $('injectHook').checked,
    injectTokenBudget: normalizeBudget($('injectTokenBudget').value),
    unattendedDrafts: $('unattendedDrafts').checked,
    draftAutoSubmit: $('draftAutoSubmit').checked,
    autoDraftFailures: loadedConfig.autoDraftFailures !== false,
    draftDailyQuota: normalizeQuota(loadedConfig.draftDailyQuota),
    autoFailureLookup: $('autoFailureLookup').checked,
    localMemory: $('localMemory').checked,
    defaultDomain: $('defaultDomain').value.trim().slice(0, 64),
    contributor: $('contributor').value.trim().slice(0, 200),
    clearLocalMemoryAt: clearStamp,
  };
}

async function put(payload) {
  const res = await fetch('/kv', { method: 'PUT', body: JSON.stringify(payload) });
  if (res.status !== 204) throw new Error('HTTP ' + res.status);
  try {
    new BroadcastChannel('misakanet').postMessage({ type: 'settings-changed', config: payload });
  } catch (error) {
    /* 老宿主没有 BroadcastChannel：下次唤醒时自然生效 */
  }
}

async function load() {
  try {
    const res = await fetch('/kv');
    applyConfig(await res.json());
  } catch (error) {
    applyConfig({});
  }
}

$('save').onclick = async () => {
  const status = $('status');
  try {
    await put(readForm());
    status.textContent = '已保存';
  } catch (error) {
    status.textContent = '保存失败：' + (error && error.message ? error.message : '未知原因');
  }
};

// 清空本地经验：写一个时间戳，插件看到比上次新的时间戳就把本机那份删掉。
$('clearMemory').onclick = async () => {
  const status = $('clearStatus');
  try {
    clearStamp = Date.now();
    await put(readForm());
    status.textContent = '已清空';
  } catch (error) {
    status.textContent = '清空失败：' + (error && error.message ? error.message : '未知原因');
  }
};

void load();
