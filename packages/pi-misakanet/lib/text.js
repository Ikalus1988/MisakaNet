// Small pure helpers shared by the extension's redaction, cache and formatting code.

const ANSI_CSI = /\x1b\[[0-?]*[ -/]*[@-~]/g;
// Exclude ESC from the body as well: an unterminated OSC must fail fast at the next ESC
// instead of rescanning the rest of the string from every ESC ] (CodeQL js/polynomial-redos).
const ANSI_OSC = /\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)/g;

export function stripAnsi(input) {
  return String(input ?? '').replace(ANSI_OSC, '').replace(ANSI_CSI, '');
}

export function contentToText(content) {
  if (typeof content === 'string') return content;
  if (Array.isArray(content)) {
    return content
      .filter((item) => item && item.type === 'text' && typeof item.text === 'string')
      .map((item) => item.text)
      .join('\n');
  }
  if (content && typeof content === 'object' && typeof content.text === 'string') {
    return content.text;
  }
  return '';
}

export function cleanSingleLine(value, maxChars = Number.POSITIVE_INFINITY) {
  let text = stripAnsi(String(value ?? ''))
    .replace(/[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f]/g, ' ')
    .replace(/\s+/g, ' ')
    .trim();
  return clipCodePoints(text, maxChars);
}

// Count Unicode code points rather than UTF-16 units so a Chinese character counts as one
// character in the <=300-char lesson budget.
export function clipCodePoints(value, maxChars, ellipsis = false) {
  const text = String(value ?? '');
  if (!Number.isFinite(maxChars)) return text;
  const limit = Math.max(0, Math.floor(maxChars));
  const chars = Array.from(text);
  if (chars.length <= limit) return text;
  if (limit === 0) return '';
  if (!ellipsis) return chars.slice(0, limit).join('');
  if (limit === 1) return '…';
  return `${chars.slice(0, limit - 1).join('')}…`;
}
