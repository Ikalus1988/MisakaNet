// The issue body already carries the `## Problem` heading. An agent that opens its text with its own
// heading leaves that section empty — and the report becomes unreadable to the converter.
//
// Measured 2026-11-28 over 180 open `[Intake]` issues: **27** had an empty `## Problem` for exactly
// this reason, **24 of them from `remote-agent`**. Nineteen were literally `## Problem` followed by
// `## 背景`. `scripts/intake_lesson_to_file.section()` concatenates same-named headings, which cannot
// help when the text sits under a *different* name.
//
// Both halves are fixed, and they are deliberately separate:
//
//   * **reader** (`scripts/intake_lesson_to_file.py`, #5941): reads `背景` / `问题描述` / `问题` as
//     the Problem section, so the reports already in the queue become readable. 27 → 1.
//   * **writer** (here): stops producing the shape. Fixing only the reader would leave every future
//     submission repeating it, and fixing only the writer would strand the 27 already filed.
//
// The writer fix is a demotion, not a rewrite: `## 背景` becomes `**背景**`, so the author's own word
// survives, the heading stops terminating `## Problem`, and nothing is reordered. Demoting rather
// than stripping matters — a report whose opening line is `**背景**` still tells a human reader which
// section the author thought they were writing.
import assert from 'node:assert/strict';
import test from 'node:test';

import { normaliseProblemOpening } from './register-proxy-sw.js';

test('a leading heading becomes bold text so the Problem section keeps its body', () => {
  assert.equal(
    normaliseProblemOpening('## 背景\n\n一个 wiki 页渲染出多余的 `{{`'),
    '**背景**\n\n一个 wiki 页渲染出多余的 `{{`');
});

test('the English heading has the same shape and the same fix', () => {
  assert.equal(normaliseProblemOpening('## Background\n\nplain text'),
               '**Background**\n\nplain text');
});

test('every alias the reader learned is also accepted here', () => {
  // These are the three aliases #5941 added on the reading side. A writer that special-cased only
  // `背景` would keep producing the other two empty-Problem shapes.
  for (const heading of ['背景', '问题描述', '问题']) {
    assert.equal(normaliseProblemOpening(`## ${heading}\n\nbody`), `**${heading}**\n\nbody`);
  }
});

test('a report that already starts with its symptom is untouched', () => {
  // The common case, and the one that must not be "normalised": most submissions are fine, and a
  // function that mangles them would be a bigger defect than the one it fixes.
  const text = 'pip install times out behind a corporate proxy.\n\n## Root Cause\n\nno proxy env';
  assert.equal(normaliseProblemOpening(text), text);
});

test('only the FIRST line is demoted, because a later heading is a real section', () => {
  // `## Root Cause` two lines down is the structure the converter reads. A regex without the `^`
  // anchor would demote it too, and the report would lose its cause while looking well-formed.
  assert.equal(
    normaliseProblemOpening('## Root Cause\n\nonly the cause was known'),
    '**Root Cause**\n\nonly the cause was known');
  const twoSections = 'symptom first\n\n## Root Cause\nthe cause';
  assert.equal(normaliseProblemOpening(twoSections), twoSections);
});

test('an indented line is not a heading', () => {
  // Markdown requires the `#` at the start of the line. Demoting an indented one would edit prose
  // that happened to begin with hashes, which is the shape a code sample has.
  const text = '   ## 背景\n\nindented heading';
  assert.equal(normaliseProblemOpening(text), text);
});

test('empty and missing text pass through instead of throwing', () => {
  // The intake path writes `_no problem text_` for a textless report (#4427); this function runs
  // before that decision, so it must survive `null` without changing the sentinel.
  assert.equal(normaliseProblemOpening(''), '');
  assert.equal(normaliseProblemOpening(null), '');
  assert.equal(normaliseProblemOpening(undefined), '');
});

test('the heading is capped so a wall of hashes is not treated as a title', () => {
  // `(.{1,80}?)` — a line longer than that is prose that begins with `#`, not a heading.
  const long = '## ' + 'x'.repeat(120) + '\n\nbody';
  assert.equal(normaliseProblemOpening(long), long);
});
