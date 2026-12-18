/**
 * MisakaNet Registration Worker
 * 
 * 三通道注册 + 防滥用机制
 * 
 * 防御层:
 *   1. Turnstile CAPTCHA（Web 表单）
 *   2. KV Rate Limit（每 IP 1h/次，每邮箱 24h/次）
 *   3. 临时邮箱域名黑名单
 */
import { EmailMessage } from 'cloudflare:email';
import protocol from '../../../misaka-protocol.json';
import {
  buildIntakeArguments,
  buildReplyText,
  detectIntakeType,
  extractLessonContent,
  parseIntakeResponse,
  parseEmailBody,
} from './email-utils.mjs';

// ── 临时邮箱域名黑名单（top 30） ──
const TEMP_EMAIL_DOMAINS = new Set([
  'mailinator.com', 'guerrillamail.com', '10minutemail.com',
  'tempmail.com', 'throwaway.email', 'yopmail.com',
  'sharklasers.com', 'trashmail.com', 'temp-mail.org',
  'mailnesia.com', 'dispostable.com', 'getnada.com',
  'burner.email', 'emailondeck.com', 'spamgourmet.com',
]);

// ── Turnstile 密钥 ──
// 从 env.TURNSTILE_SECRET 读取，不得硬编码在源码中

// Rate-limit namespaces are deliberately separate: the email intake path stores a daily integer
// counter while the web registration path stores a millisecond timestamp. Sharing `rate:email:*`
// made a web registration (13-digit timestamp) look like a count >= 5 and block email for 24h, and
// an email count `"1"` look like a timestamp from 1970 and disable the web 24h limit.
const EMAIL_INTAKE_RATE_PREFIX = 'rate:email-intake:';
const WEB_EMAIL_RATE_PREFIX = 'rate:web-email:';
const LEGACY_EMAIL_RATE_PREFIX = 'rate:email:';
const IP_RATE_PREFIX = 'rate:ip:';
const MAX_EMAILS_PER_DAY = 5;
const MAX_NAME_LENGTH = 100;
const EMAIL_RE = /^[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}$/;

function normalizeEmail(value) {
  return String(value || '').trim().toLowerCase();
}

// FormData.get() returns a File for file uploads; only plain string fields are accepted so a file
// never turns into "[object File]" in the email/name/token paths.
function readFormString(form, key) {
  const value = form.get(key);
  return typeof value === 'string' ? value : '';
}

export function isValidEmail(email) {
  return typeof email === 'string' && email.length <= 254 && EMAIL_RE.test(email);
}

// The old shared `rate:email:*` key held two different value shapes. Read it only as a one-time
// compatibility fallback when the new namespaced key is absent, and only accept the shape that
// belongs to this channel: a small integer is an old email count; a 13+ digit number is an old web
// timestamp. Anything else is ignored. Old keys expire within 24h and are never written again.
function parseLegacyEmailCount(value) {
  const raw = String(value ?? '').trim();
  if (!/^\d+$/.test(raw)) return null;
  const count = Number.parseInt(raw, 10);
  if (!Number.isFinite(count) || count < 0 || count >= 1000000) return null;
  return count;
}

function parseLegacyWebTimestamp(value) {
  const raw = String(value ?? '').trim();
  if (!/^\d{13,}$/.test(raw)) return null;
  const timestamp = Number.parseInt(raw, 10);
  if (!Number.isFinite(timestamp) || timestamp < 1000000000000) return null;
  return timestamp;
}

function parseTimestampMs(value) {
  const raw = String(value ?? '').trim();
  if (!/^\d{13,}$/.test(raw)) return null;
  const timestamp = Number.parseInt(raw, 10);
  return Number.isFinite(timestamp) ? timestamp : null;
}

async function readEmailIntakeCount(env, email) {
  const current = await env.MISAKANET_KV.get(`${EMAIL_INTAKE_RATE_PREFIX}${email}`, 'text');
  if (current !== null && current !== undefined) {
    return Number.parseInt(current, 10) || 0;
  }
  const legacy = await env.MISAKANET_KV.get(`${LEGACY_EMAIL_RATE_PREFIX}${email}`, 'text');
  return parseLegacyEmailCount(legacy) || 0;
}

async function readWebEmailLastRegistration(env, email) {
  const current = await env.MISAKANET_KV.get(`${WEB_EMAIL_RATE_PREFIX}${email}`, 'text');
  if (current !== null && current !== undefined) {
    return parseTimestampMs(current);
  }
  const legacy = await env.MISAKANET_KV.get(`${LEGACY_EMAIL_RATE_PREFIX}${email}`, 'text');
  return parseLegacyWebTimestamp(legacy);
}

function htmlResponse(html, status = 200) {
  return new Response(html, {
    status,
    headers: {
      'Content-Type': 'text/html;charset=utf-8',
      'X-Content-Type-Options': 'nosniff',
    },
  });
}

export default {
  async email(message, env, ctx) {
    const sender = normalizeEmail(message.from);
    const recipient = message.to;
    const subject = (message.headers.get('subject') || '').replace(/[\r\n]/g, ' ').trim();
    const messageId = (message.headers.get('message-id') || '').replace(/[\r\n]/g, ' ').trim();
    const domain = sender.split('@')[1] || '';

    if (TEMP_EMAIL_DOMAINS.has(domain)) {
      console.log(`Blocked temp email: ${sender}`);
      return;
    }

    if (!isValidEmail(sender)) {
      console.log(`Invalid email format: ${sender}`);
      return;
    }

    const currentCount = await readEmailIntakeCount(env, sender);
    if (currentCount >= MAX_EMAILS_PER_DAY) {
      console.log(`Rate limited email (${currentCount}/${MAX_EMAILS_PER_DAY}): ${sender}`);
      return;
    }
    await env.MISAKANET_KV.put(
      `${EMAIL_INTAKE_RATE_PREFIX}${sender}`,
      String(currentCount + 1),
      { expirationTtl: 86400 },
    );

    // Idempotency: Email Routing can retry a delivery when a downstream action (forward/reply)
    // throws. Without this, one message produced two intake rows 22s apart in the 2026-10-26
    // self-test. The Message-ID is the only stable key the transport gives us; store it after the
    // intake row so a retry that arrives *before* the first row exists still gets processed.
    const dedupKey = messageId
      ? `email-intake-seen:${encodeURIComponent(messageId).slice(0, 180)}`
      : '';
    if (dedupKey && (await env.MISAKANET_KV.get(dedupKey))) {
      console.log(`Duplicate delivery ignored (${messageId})`);
      return;
    }

    // Consume the raw stream before forwarding and retain only bounded, plain text.
    const rawEmail = await new Response(message.raw).text();
    const emailBody = parseEmailBody(rawEmail);
    const lessonContent = extractLessonContent(emailBody);
    const intakeType = detectIntakeType(subject, lessonContent);
    const intakeId = crypto.randomUUID();
    const receivedAt = new Date().toISOString();
    let nodeId = await env.MISAKANET_KV.get(`email-node:${sender}`, 'text');

    // Every accepted sender receives a stable node ID, including lesson submitters.
    if (!nodeId) {
      const counter = await env.MISAKANET_KV.get('node_counter', 'text');
      const nextNum = (parseInt(counter) || 10052) + 1;
      nodeId = `Misaka${String(nextNum).padStart(5, '0')}`;
      await env.MISAKANET_KV.put('node_counter', String(nextNum));
      await env.MISAKANET_KV.put(`email-node:${sender}`, nodeId);
      const emailTier = protocol.registration?.email?.trust_tier ||
        Object.keys(protocol.trust_tiers || {}).find(k => protocol.trust_tiers[k].method === 'email') ||
        'mail-verified';
      await env.MISAKANET_KV.put(`node:${nodeId}`, JSON.stringify({
        nodeId, email: sender,
        registeredAt: receivedAt,
        source: 'email', trustLevel: emailTier,
        intakeId,
      }));
      console.log(`Registered via email: ${nodeId} <${sender}>`);
    }

    const intakeRecord = {
      intakeId,
      from: sender,
      to: recipient,
      subject,
      intakeType,
      lessonContent: redactSecrets(lessonContent),
      nodeId,
      receivedAt,
      status: 'processed',
    };
    await env.MISAKANET_KV.put(
      `email-intake:${intakeId}`,
      JSON.stringify(intakeRecord),
      { expirationTtl: 2592000 },
    );
    if (dedupKey) await env.MISAKANET_KV.put(dedupKey, intakeId, { expirationTtl: 2592000 });
    console.log(`Intake ${intakeId}: ${intakeType} from ${sender} — "${subject}"`);

    // Email is a fallback transport, not a second intake system: send actionable mail through the
    // same misakanet_submit_intake path the HTTP MCP uses (dedup, question routing, labels), so no
    // personal GH_TOKEN is required. Registration/join and sales-ish mail stay local.
    try {
      const mcp = await submitEmailIntake(env, intakeRecord);
      if (mcp) {
        intakeRecord.mcpIntakeId = mcp.intakeId;
        intakeRecord.githubIssueUrl = mcp.issueUrl;
        intakeRecord.mcpDuplicate = mcp.duplicate;
        intakeRecord.mcpAnswer = mcp.answer;
        await env.MISAKANET_KV.put(
          `email-intake:${intakeId}`,
          JSON.stringify(intakeRecord),
          { expirationTtl: 2592000 },
        );
        console.log(`MCP intake for ${intakeId}: ${mcp.intakeId || 'duplicate/answered'} ${mcp.issueUrl || ''}`);
      }
    } catch (error) {
      console.error(`MCP intake failed for ${intakeId}: ${error.message}`);
      // Optional compatibility path for a deployment that still has the old token.
      if (env.GH_TOKEN) {
        try {
          intakeRecord.githubIssueUrl = await createAuditIssue(env, intakeRecord);
          await env.MISAKANET_KV.put(
            `email-intake:${intakeId}`,
            JSON.stringify(intakeRecord),
            { expirationTtl: 2592000 },
          );
        } catch (fallbackError) {
          console.error(`GitHub fallback failed for ${intakeId}: ${fallbackError.message}`);
        }
      }
    }

    const forwardHeaders = new Headers({
      'X-MisakaNet-Intake-Id': intakeId,
      'X-MisakaNet-Intake-Type': intakeType,
    });
    if (env.MAINTAINER_EMAIL) {
      try {
        await message.forward(env.MAINTAINER_EMAIL, forwardHeaders);
        console.log(`Forwarded ${intakeId} to ${env.MAINTAINER_EMAIL}`);
      } catch (error) {
        // The intake is already stored; a forward failure must not make Email Routing retry the
        // whole message and create a duplicate.
        console.error(`Forward failed for ${intakeId}: ${error.message}`);
      }
    } else {
      console.warn('MAINTAINER_EMAIL not configured — intake stored in KV only');
    }

    const reply = new EmailMessage(
      recipient,
      sender,
      [
        `From: MisakaNet <${recipient}>`,
        `To: ${sender}`,
        `Subject: Re: ${subject || 'MisakaNet email intake'}`,
        `Message-ID: <${crypto.randomUUID()}@misakanet.org>`,
        'Content-Type: text/plain; charset=UTF-8',
        ...(messageId ? [`In-Reply-To: ${messageId}`] : []),
        '',
        buildReplyText({ intakeId, intakeType, nodeId, issueUrl: intakeRecord.githubIssueUrl, answer: intakeRecord.mcpAnswer }),
      ].join('\r\n'),
    );
    try {
      await message.reply(reply);
      console.log(`Replied to ${sender} for intake ${intakeId}`);
    } catch (error) {
      // Same reasoning: the intake row is the durable side effect; a failed reply must not cause a
      // retry that duplicates it. The sender can retry or use MCP.
      console.error(`Reply failed for ${intakeId}: ${error.message}`);
    }
  },

  async fetch(request, env) {
    const url = new URL(request.url);
    const clientIP = (request.headers.get('CF-Connecting-IP') || '').trim() || 'unknown';

    // ── POST /register — handle form submission ──
    if (url.pathname === '/register' && request.method === 'POST') {
      let form;
      try {
        form = await request.formData();
      } catch (error) {
        console.error(`Malformed registration form: ${error.message}`);
        return htmlResponse(renderPage('error', 'Invalid registration form submission.'), 400);
      }
      const email = normalizeEmail(readFormString(form, 'email'));
      const name = readFormString(form, 'name').trim().slice(0, MAX_NAME_LENGTH);
      const turnstileToken = readFormString(form, 'cf-turnstile-response').trim();
      const domain = email.split('@')[1] || '';

      // 防御 1: Turnstile 验证
      if (turnstileToken) {
        if (!env.TURNSTILE_SECRET) {
          return htmlResponse(renderPage('error', 'Server configuration error: Turnstile secret not configured.'), 500);
        }
        const verifyBody = new URLSearchParams({
          secret: env.TURNSTILE_SECRET,
          response: turnstileToken,
        });
        let outcome;
        try {
          const verify = await fetch('https://challenges.cloudflare.com/turnstile/v0/siteverify', {
            method: 'POST',
            body: verifyBody.toString(),
            headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
          });
          if (!verify.ok) {
            console.error(`Turnstile siteverify HTTP ${verify.status}`);
            return htmlResponse(renderPage('error', 'Verification service unavailable. Please try again later.'), 502);
          }
          outcome = await verify.json();
        } catch (error) {
          console.error(`Turnstile siteverify failed: ${error.message}`);
          return htmlResponse(renderPage('error', 'Verification service unavailable. Please try again later.'), 502);
        }
        if (!outcome || outcome.success !== true) {
          return htmlResponse(renderPage('error', 'Verification failed. Please try again.'), 400);
        }
      } else if (env.TURNSTILE_SECRET) {
        // Turnstile is configured for this deployment: the web form must present a token. This also
        // closes the unauthenticated probe surface that could otherwise distinguish registered from
        // unregistered addresses before IP rate limiting kicks in.
        return htmlResponse(renderPage('error', 'Verification is required. Please complete the challenge and try again.'), 400);
      } else {
        // Deployment without Turnstile secret (local/tests): fall back to IP rate limiting and count
        // every POST attempt here, not only successful registrations. Otherwise repeatedly probing a
        // registered address always returns 429 from the per-email check and never trips the IP limit.
        const ipCount = await env.MISAKANET_KV.get(`${IP_RATE_PREFIX}${clientIP}`, 'text');
        const ipTimestamp = parseTimestampMs(ipCount);
        if (ipTimestamp !== null && (Date.now() - ipTimestamp) < 3600000) {
          return htmlResponse(renderPage('error', 'Too many registrations from this IP. Try again later.'), 429);
        }
        await env.MISAKANET_KV.put(`${IP_RATE_PREFIX}${clientIP}`, String(Date.now()), { expirationTtl: 3600 });
      }

      // 防御 2: 邮箱校验
      if (!isValidEmail(email)) {
        return htmlResponse(renderPage('error', 'Please enter a valid email address.'), 400);
      }

      // 防御 3: 临时邮箱拦截
      if (TEMP_EMAIL_DOMAINS.has(domain)) {
        return htmlResponse(renderPage('error', 'Temporary email addresses are not allowed.'), 400);
      }

      // 防御 4: 每邮箱 24h 限频
      const lastReg = await readWebEmailLastRegistration(env, email);
      if (lastReg !== null && (Date.now() - lastReg) < 86400000) {
        return htmlResponse(renderPage('error', 'This email was already registered recently.'), 429);
      }

      // ── 注册 ──
      await env.MISAKANET_KV.put(`${IP_RATE_PREFIX}${clientIP}`, String(Date.now()), { expirationTtl: 3600 });
      await env.MISAKANET_KV.put(`${WEB_EMAIL_RATE_PREFIX}${email}`, String(Date.now()), { expirationTtl: 86400 });

      const counter = await env.MISAKANET_KV.get('node_counter', 'text');
      const nextNum = (parseInt(counter) || 10052) + 1;
      const nodeId = `Misaka${String(nextNum).padStart(5, '0')}`;
      await env.MISAKANET_KV.put('node_counter', String(nextNum));
      const webTier = Object.keys(protocol.trust_tiers || {}).find(k => protocol.trust_tiers[k].method === 'web') || 
        'web-verified';
      await env.MISAKANET_KV.put(`node:${nodeId}`, JSON.stringify({
        nodeId, email, name,
        registeredAt: new Date().toISOString(),
        source: 'web', trustLevel: webTier
      }));

      return htmlResponse(renderPage('success', { nodeId, email, name }), 200);
    }

    // ── GET / — registration form ──
    return htmlResponse(renderPage('form'), 200);
  }
};

function redactSecrets(text) {
  if (!text) return text;
  return text
    .replace(/ghp_[A-Za-z0-9]{36}/g, '[REDACTED_GITHUB_TOKEN]')
    .replace(/gho_[A-Za-z0-9]{36}/g, '[REDACTED_GITHUB_TOKEN]')
    .replace(/github_pat_[A-Za-z0-9_]{82}/g, '[REDACTED_GITHUB_TOKEN]')
    .replace(/sk-[A-Za-z0-9]{48}/g, '[REDACTED_API_KEY]')
    .replace(/AKIA[A-Z0-9]{16}/g, '[REDACTED_AWS_KEY]')
    .replace(/-----BEGIN (RSA |EC |DSA )?PRIVATE KEY-----[\s\S]*?-----END (RSA |EC |DSA )?PRIVATE KEY-----/g, '[REDACTED_PRIVATE_KEY]')
    .replace(/(?:password|passwd|pwd)\s*[:=]\s*[^\s,;]+/gi, '[REDACTED_PASSWORD]')
    .replace(/(?:token|secret|api_key|apikey)\s*[:=]\s*[^\s,;]+/gi, '[REDACTED_SECRET]');
}

function escapeHtml(str) {
  if (!str) return '';
  return String(str)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

async function submitEmailIntake(env, record) {
  const args = buildIntakeArguments(record);
  if (!args) return null;
  const endpoint = env.MCP_URL || 'https://misakanet.org/mcp';
  const init = {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'Accept': 'application/json',
      'MCP-Protocol-Version': '2025-06-18',
      'Origin': 'https://misakanet.org',
      'User-Agent': 'MisakaNet-email-intake/1.0',
    },
    body: JSON.stringify({
      jsonrpc: '2.0',
      id: 1,
      method: 'tools/call',
      params: { name: 'misakanet_submit_intake', arguments: args },
    }),
    signal: AbortSignal.timeout(20000),
  };
  // A service binding beats a same-zone HTTP fetch: no WAF/bot hop, no 404 from zone routing.
  const response = env.MCP
    ? await env.MCP.fetch(new Request('https://mcp.internal/mcp', init))
    : await fetch(endpoint, init);
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  const data = await response.json();
  if (data && data.error) throw new Error(data.error.message || 'JSON-RPC error');
  const result = (data && data.result) || {};
  let payload = result.structuredContent;
  if (!payload && Array.isArray(result.content)) {
    try { payload = JSON.parse(result.content[0] && result.content[0].text || '{}'); } catch { payload = {}; }
  }
  return parseIntakeResponse(payload || {});
}

async function createAuditIssue(env, intake) {
  const repo = env.GH_REPO || 'Ikalus1988/MisakaNet';
  const labels = intake.intakeType === 'lesson-submission'
    ? ['lesson-intake']
    : ['registered', 'email'];
  const content = intake.lessonContent || '_No plain-text body was found._';
  const response = await fetch(`https://api.github.com/repos/${repo}/issues`, {
    method: 'POST',
    headers: {
      'Authorization': `Bearer ${env.GH_TOKEN}`,
      'Accept': 'application/vnd.github+json',
      'Content-Type': 'application/json',
      'User-Agent': 'MisakaNet-email-intake',
      'X-GitHub-Api-Version': '2022-11-28',
    },
    body: JSON.stringify({
      title: `[email/${intake.intakeType}] ${intake.subject || intake.intakeId}`.slice(0, 240),
      labels,
      body: [
        '<!-- Created automatically by the MisakaNet email intake Worker. -->',
        `- **Intake ID:** \`${intake.intakeId}\``,
        `- **Type:** \`${intake.intakeType}\``,
        `- **From:** \`${intake.from.replace(/`/g, '')}\``,
        `- **Received:** ${intake.receivedAt}`,
        intake.nodeId ? `- **Node ID:** \`${intake.nodeId}\`` : '',
        '',
        '## Parsed content',
        '',
        content.replace(/<!--/g, '&lt;!--').slice(0, 12000),
      ].filter(Boolean).join('\n'),
    }),
  });
  if (!response.ok) {
    throw new Error(`GitHub API ${response.status}: ${(await response.text()).slice(0, 300)}`);
  }
  return (await response.json()).html_url;
}

export function renderPage(view, data) {
  const style = `
    * { margin:0; padding:0; box-sizing:border-box; }
    body { font-family:-apple-system,BlinkMacSystemFont,sans-serif; background:#0d1117; color:#c9d1d9; display:flex; align-items:center; justify-content:center; min-height:100vh; }
    .card { background:#161b22; border:1px solid #30363d; border-radius:8px; padding:40px; width:100%; max-width:420px; }
    h1 { color:#58a6ff; font-size:20px; margin-bottom:8px; }
    p { color:#8b949e; font-size:14px; margin-bottom:24px; line-height:1.5; }
    label { display:block; font-size:13px; margin-bottom:4px; color:#8b949e; }
    input { width:100%; padding:10px 12px; background:#0d1117; border:1px solid #30363d; border-radius:6px; color:#c9d1d9; font-size:14px; margin-bottom:16px; outline:none; }
    input:focus { border-color:#58a6ff; }
    button { width:100%; padding:10px; background:#238636; border:none; border-radius:6px; color:#fff; font-size:14px; cursor:pointer; }
    button:hover { background:#2ea043; }
    .node-id { font-size:24px; font-weight:600; color:#58a6ff; text-align:center; padding:16px 0; }
    .badge { display:inline-block; background:#1f6feb22; color:#58a6ff; border:1px solid #1f6feb44; border-radius:4px; padding:2px 8px; font-size:12px; margin-bottom:16px; }
    .steps { font-size:13px; line-height:1.8; }
    .steps code { background:#0d1117; padding:2px 6px; border-radius:3px; font-size:12px; }
    .error { color:#f85149; background:#f8514911; border:1px solid #f8514944; padding:10px; border-radius:6px; font-size:13px; margin-bottom:16px; }
  `;

  if (view === 'form') {
    return `<!DOCTYPE html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Register — MisakaNet</title>
    <script src="https://challenges.cloudflare.com/turnstile/v0/api.js" async defer></script>
    <style>${style}</style></head><body>
      <div class="card">
        <h1>Join the Swarm Knowledge Protocol</h1>
        <p>Get your node ID in under 5 seconds. No GitHub account needed.</p>
        <form method="POST" action="/register">
          <label for="email">Email address</label>
          <input type="email" id="email" name="email" placeholder="you@example.com" required autofocus>
          <label for="name">Node name (optional)</label>
          <input type="text" id="name" name="name" placeholder="my-agent">
          <div class="cf-turnstile" data-sitekey="0x4AAAAAADkC2fNcNsPpAKgf" style="margin-bottom:16px"></div>
          <button type="submit">🚀 Register</button>
        </form>
        <p style="margin-top:16px;font-size:12px;text-align:center">AI Agent? Email <code style="background:#0d1117;padding:1px 4px">bot@misakanet.org</code></p>
      </div>
    </body></html>`;
  }

  if (view === 'success') {
    return `<!DOCTYPE html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Registered — MisakaNet</title><style>${style}</style></head><body>
      <div class="card">
        <div class="badge">✅ Registered</div>
        <h1>Welcome to the network</h1>
        <div class="node-id">${escapeHtml(data.nodeId)}</div>
        <p style="text-align:center;margin-bottom:20px">${escapeHtml(data.email)}${data.name ? ' · ' + escapeHtml(data.name) : ''}</p>
        <div class="steps">
          <b>Next steps:</b><br>
          1. <code>git clone https://github.com/Ikalus1988/MisakaNet.git</code><br>
          2. <code>pip install misakanet-core</code><br>
          3. <code>python3 search_knowledge.py "your problem"</code>
        </div>
        <p style="margin-top:20px;font-size:12px;color:#8b949e">"Every lesson learned once is never debugged again."</p>
      </div>
    </body></html>`;
  }

  if (view === 'error') {
    return `<!DOCTYPE html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Error — MisakaNet</title><style>${style}</style></head><body>
      <div class="card">
        <h1>Registration failed</h1>
        <div class="error">${escapeHtml(data)}</div>
        <p><a href="/" style="color:#58a6ff">← Try again</a></p>
      </div>
    </body></html>`;
  }
}
