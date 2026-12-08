// Settings page for the MisakaNet plugin. Same origin as the electronic brain, so the shared
// config is the host's `/kv` object (see 手册 §4.8): read once on load, whole-object PUT on save.
//
// Why every field falls back to a default here: `/kv` starts as `{}`, and a half-filled object must
// mean "use the built-in behaviour", not "turn everything off".
const DEFAULTS = {
  injectHook: true,
  localMemory: true,
  // 个人积累的经验去哪儿：`local` = 只写本机（默认），`repo` = 不写本机、整理成教训经确认卡上传。
  experienceDestination: 'local',
  defaultDomain: '',
  contributor: '',
  clearLocalMemoryAt: 0,
};

const $ = (id) => document.getElementById(id);

// The "clear the local memory" stamp lives in /kv too, so it survives restarts; without it the
// plugin would clear the same file again on every launch.
let clearStamp = 0;

function applyConfig(cfg) {
  const merged = Object.assign({}, DEFAULTS, cfg || {});
  clearStamp = Number(merged.clearLocalMemoryAt) || 0;
  $('injectHook').checked = merged.injectHook !== false;
  $('localMemory').checked = merged.localMemory !== false;
  const destination = merged.experienceDestination === 'repo' ? 'repo' : 'local';
  $('destLocal').checked = destination === 'local';
  $('destRepo').checked = destination === 'repo';
  $('defaultDomain').value = String(merged.defaultDomain || '');
  $('contributor').value = String(merged.contributor || '');
}

function readForm() {
  return {
    injectHook: $('injectHook').checked,
    localMemory: $('localMemory').checked,
    experienceDestination: $('destRepo').checked ? 'repo' : 'local',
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
    // 读不到就用默认值，不要卡在一个空白页上。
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
//
// 这里只登记**请求**，不说「已清空」（2026-12-08 审核：「实际清理成功后再显示」）。
// 真正的删除发生在下一次插件动作里，完成之后由插件自己发一条通知；在此之前，
// 经验文件、内存滑窗、待归属的草稿都还在。
$('clearMemory').onclick = async () => {
  const status = $('clearStatus');
  try {
    clearStamp = Date.now();
    await put(readForm());
    status.textContent = '已登记清空请求：插件下次动作时执行，完成会通知你';
  } catch (error) {
    status.textContent = '清空请求没写进去：' + (error && error.message ? error.message : '未知原因');
  }
};

void load();
