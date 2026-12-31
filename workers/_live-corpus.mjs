// Opt-in real-corpus gate shared by retrieval tests.
//
// Stage 5 removed the tracked `data/lessons.json` from Git (D1 is the sole corpus source). The
// calibrated retrieval benches below still need a real corpus to measure against, so they run only
// when a caller explicitly provides one: `MISAKANET_LIVE_CORPUS=1` plus a local
// `data/lessons.json` (for example a snapshot copy). Otherwise they register one skipped test; a
// skipped test is not counted as a pass.
import { existsSync, readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

export const LESSONS_PATH = fileURLToPath(new URL('../data/lessons.json', import.meta.url));
export const LIVE_CORPUS = process.env.MISAKANET_LIVE_CORPUS === '1' && existsSync(LESSONS_PATH);
export const LIVE_SKIP = LIVE_CORPUS
  ? false
  : 'requires MISAKANET_LIVE_CORPUS=1 and a local data/lessons.json (Stage 5 removed the tracked corpus)';

export function liveCorpus() {
  return JSON.parse(readFileSync(LESSONS_PATH, 'utf8'));
}
