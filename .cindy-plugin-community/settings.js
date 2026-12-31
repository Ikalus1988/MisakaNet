// Settings page for the MisakaNet plugin. Same origin as the electronic brain, so the shared
// config is the host's `/kv` object (see 手册 §4.8): read once on load, whole-object PUT on save.
// No external requests.
const DEFAULTS = {
  injectHook: true,
  injectTokenBudget: 1200,
  autoFailureLookup: true,
  autoFailureLookupFallback: false,
  localMemory: true,
  defaultDomain: '',
  contributor: '',
  clearLocalMemoryAt: 0,
};

const $ = (id) => document.getElementById(id);

// The "clear the local memory" stamp lives in /kv too; keep it when saving other settings.
let clearStamp = 0;
let loadedConfig = Object.assign({}, DEFAULTS);

function normalizeBudget(value) {
  const num = Number(value);
  return Number.isFinite(num) && num > 0 ? Math.min(20000, Math.max(100, Math.floor(num))) : DEFAULTS.injectTokenBudget;
}

function applyConfig(cfg) {
  loadedConfig = Object.assign({}, DEFAULTS, cfg || {});
  clearStamp = Number(loadedConfig.clearLocalMemoryAt) || 0;
  $('injectHook').checked = loadedConfig.injectHook !== false;
  $('autoFailureLookup').checked = loadedConfig.autoFailureLookup !== false;
  $('autoFailureLookupFallback').checked = loadedConfig.autoFailureLookupFallback === true;
  $('injectTokenBudget').value = String(normalizeBudget(loadedConfig.injectTokenBudget));
  $('localMemory').checked = loadedConfig.localMemory !== false;
  $('defaultDomain').value = String(loadedConfig.defaultDomain || '');
  $('contributor').value = String(loadedConfig.contributor || '');
}

function readForm() {
  return {
    injectHook: $('injectHook').checked,
    injectTokenBudget: normalizeBudget($('injectTokenBudget').value),
    autoFailureLookup: $('autoFailureLookup').checked,
    autoFailureLookupFallback: $('autoFailureLookupFallback').checked,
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

// 清空本地经验：写一个时间戳，插件看到比上次新的时间戳就把本机那份删掉（同时清两个后端）。
$('clearMemory').onclick = async () => {
  const status = $('clearStatus');
  try {
    clearStamp = Date.now();
    await put(readForm());
    status.textContent = '已清空（含持久作品库里的本地经验）';
  } catch (error) {
    status.textContent = '清空失败：' + (error && error.message ? error.message : '未知原因');
  }
};

/* ---------- 本地经验导出 / 导入（BroadcastChannel 协议，零新增网络请求/权限） ---------- */
const memoryRequests = new Map();
let memoryReqSeq = 0;
const memoryChannel = (() => {
  try {
    return typeof BroadcastChannel === 'function' ? new BroadcastChannel('misakanet') : null;
  } catch (error) {
    return null;
  }
})();

function makeReqId() {
  try {
    if (typeof crypto !== 'undefined' && crypto && typeof crypto.randomUUID === 'function') {
      return crypto.randomUUID();
    }
  } catch (error) {
    /* fall through */
  }
  memoryReqSeq += 1;
  return 'req-' + Date.now() + '-' + memoryReqSeq;
}

function onMemoryChannelMessage(event) {
  const data = (event && event.data) || {};
  if (!data.reqId) return;
  const pending = memoryRequests.get(data.reqId);
  if (!pending || data.type !== pending.responseType) return;
  pending.finish(data);
}

if (memoryChannel) {
  if (typeof memoryChannel.addEventListener === 'function') {
    memoryChannel.addEventListener('message', onMemoryChannelMessage);
  } else {
    memoryChannel.onmessage = onMemoryChannelMessage;
  }
}

// 设置页打不开插件沙箱；先幂等唤醒电子脑（/wake），再按 reqId 短间隔重发直到收到回执。
function requestBrain(type, extra, responseType, timeoutMs) {
  return new Promise((resolve, reject) => {
    if (!memoryChannel) {
      reject(new Error('当前宿主不支持 BroadcastChannel，无法与插件通信'));
      return;
    }
    const reqId = makeReqId();
    const message = Object.assign({ type: type, reqId: reqId }, extra || {});
    let finished = false;
    let timer = null;
    let timeout = null;
    const finish = (value, error) => {
      if (finished) return;
      finished = true;
      if (timer) clearInterval(timer);
      if (timeout) clearTimeout(timeout);
      memoryRequests.delete(reqId);
      if (error) reject(error);
      else resolve(value);
    };
    memoryRequests.set(reqId, { responseType: responseType, finish: finish });
    try {
      fetch('/wake').catch(() => {});
    } catch (error) {
      /* 老宿主可能没有 /wake；广播重试仍会尝试 */
    }
    let attempts = 0;
    const send = () => {
      attempts += 1;
      try {
        memoryChannel.postMessage(message);
      } catch (error) {
        /* 下一次重试或超时再报 */
      }
    };
    send();
    timer = setInterval(send, 200);
    timeout = setTimeout(() => {
      finish(null, new Error('插件电子脑未响应（约 ' + Math.round(timeoutMs / 1000) + ' 秒），请确认插件已启用后重试'));
    }, timeoutMs || 5000);
  });
}

let previewedImportRaw = '';

function describeImportResult(result, prefix) {
  return prefix + '：新增 ' + (Number(result.entriesAdded) || 0) + ' 条、更新 '
    + (Number(result.entriesUpdated) || 0) + ' 条；跳过 '
    + (Number(result.skippedBySecret) || 0) + ' 条（像凭据）、'
    + (Number(result.skippedByClearedAt) || 0) + ' 条（早于清空水位线）、'
    + (Number(result.entriesSkipped) || 0) + ' 条（格式非法）；分片新增 '
    + (Number(result.scopesAdded) || 0) + ' / 变更 ' + (Number(result.scopesUpdated) || 0)
    + '；存储：' + String(result.storage || '未知');
}

$('exportMemory').onclick = async () => {
  const status = $('memoryTransferStatus');
  status.textContent = '正在唤醒插件并准备导出…';
  try {
    const res = await requestBrain('memory-export-request', {}, 'memory-export-response', 5000);
    if (!res || res.ok !== true) {
      throw new Error((res && (res.message || res.errorCode)) || '导出失败');
    }
    $('memoryTransfer').value = res.json || '';
    $('copyMemory').disabled = !res.json;
    status.textContent = '已导出：' + (Number(res.scopeCount) || 0) + ' 个项目分片 / '
      + (Number(res.entryCount) || 0) + ' 条经验 / ' + (Number(res.bytes) || 0) + ' 字节 / 存储：'
      + String(res.storage || '未知') + (res.degraded ? '（当前处于降级状态，导出的是可用副本）' : '');
  } catch (error) {
    status.textContent = '导出失败：' + (error && error.message ? error.message : '未知原因');
  }
};

$('copyMemory').onclick = async () => {
  const status = $('memoryTransferStatus');
  const text = $('memoryTransfer').value;
  if (!text) {
    status.textContent = '没有可复制的内容';
    return;
  }
  try {
    if (navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
      await navigator.clipboard.writeText(text);
      status.textContent = '已复制到剪贴板（仍含私密路径/命令，请勿公开贴出）';
      return;
    }
    throw new Error('无剪贴板 API');
  } catch (error) {
    const field = $('memoryTransfer');
    field.focus();
    if (typeof field.select === 'function') field.select();
    status.textContent = '无法自动复制，已全选文本，请手动按 Ctrl+C 复制';
  }
};

$('previewImport').onclick = async () => {
  const status = $('memoryTransferStatus');
  const preview = $('importPreviewResult');
  const raw = $('memoryTransfer').value.trim();
  $('confirmImport').disabled = true;
  previewedImportRaw = '';
  if (!raw) {
    status.textContent = '请先粘贴导出的 JSON 或 memory/local.json 内容';
    return;
  }
  status.textContent = '正在校验并预览合并结果（不写入）…';
  try {
    const res = await requestBrain(
      'memory-import-request',
      { payload: raw, mode: 'merge', dryRun: true },
      'memory-import-response',
      5000,
    );
    if (!res || res.ok !== true) {
      throw new Error((res && (res.message || res.errorCode)) || '预览失败');
    }
    previewedImportRaw = raw;
    $('confirmImport').disabled = false;
    preview.textContent = describeImportResult(res, '预览');
    status.textContent = '预览完成；确认无误后点「确认导入」才会写入本地经验库（合并，不覆盖已有条目）';
  } catch (error) {
    preview.textContent = '';
    status.textContent = '预览失败：' + (error && error.message ? error.message : '未知原因');
  }
};

$('confirmImport').onclick = async () => {
  const status = $('memoryTransferStatus');
  const preview = $('importPreviewResult');
  const raw = $('memoryTransfer').value.trim();
  if (!raw) {
    status.textContent = '请先粘贴内容并预览';
    return;
  }
  if (raw !== previewedImportRaw) {
    $('confirmImport').disabled = true;
    previewedImportRaw = '';
    status.textContent = '文本已变化，请重新点「预览导入」确认结果';
    return;
  }
  $('confirmImport').disabled = true;
  status.textContent = '正在导入（合并写入）…';
  try {
    const res = await requestBrain(
      'memory-import-request',
      { payload: raw, mode: 'merge', dryRun: false },
      'memory-import-response',
      5000,
    );
    if (!res || res.ok !== true) {
      throw new Error((res && (res.message || res.errorCode)) || '导入失败');
    }
    preview.textContent = describeImportResult(res, '已导入');
    status.textContent = '导入完成；已有条目按时间较新者保留，凭据形内容已跳过';
  } catch (error) {
    status.textContent = '导入失败：' + (error && error.message ? error.message : '未知原因');
  }
};

void load();
