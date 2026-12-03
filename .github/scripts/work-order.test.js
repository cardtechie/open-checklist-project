// Tests for .github/scripts/work-order.js. Run: node --test .github/scripts/work-order.test.js
const test = require('node:test');
const assert = require('node:assert/strict');
const wo = require('./work-order.js');

const UUID = 'a1e7c40a-d72f-47ca-860d-6d4f603b876f';

// Shape of #77: filed from Trading Card API verification, outside the template.
const TABLE_BODY = [
  '**Set work-order** — filed from Trading Card API verification, not from discovery.',
  '',
  '| Field | Value |',
  '| --- | --- |',
  '| **Year** | `2025` |',
  '| **Genre** | `Football` |',
  `| Set UUID | \`${UUID}\` |`,
  '| Set name | 2025 Panini Prizm Draft Picks |',
  '| Brand | Prizm Draft Picks |',
].join('\n');
const TABLE_TITLE = '[Work Order] 2025 Panini Prizm Draft Picks (Football)';

// Shape of an issue-form submission.
const FORM_BODY = [
  '### Set name',
  '',
  '2026 Bowman',
  '',
  '### Manufacturer (optional)',
  '',
  '_No response_',
].join('\n');

test('parseBody reads the table shape', () => {
  assert.deepEqual(wo.parseBody(TABLE_BODY), { setName: '2025 Panini Prizm Draft Picks', uuid: UUID });
});

test('parseBody reads the form shape and ignores _No response_', () => {
  assert.deepEqual(wo.parseBody(FORM_BODY), { setName: '2026 Bowman', uuid: null });
  assert.deepEqual(wo.parseBody('### Set name\n\n_No response_\n'), { setName: null, uuid: null });
});

test('parseBody ignores an invalid UUID and accepts the Reserved set UUID label', () => {
  assert.equal(wo.parseBody('| Set UUID | not-a-uuid |').uuid, null);
  assert.equal(wo.parseBody(`| Reserved set UUID | ${UUID} |`).uuid, UUID);
});

test('deriveSetId prefers the body Set name over the title', () => {
  assert.equal(wo.deriveSetId(TABLE_TITLE, TABLE_BODY), '2025-panini-prizm-draft-picks');
  assert.equal(wo.deriveSetId('[Work Order] Something else', FORM_BODY), '2026-bowman');
});

test('deriveSetId falls back to the title, and returns null when nothing slugs', () => {
  assert.equal(wo.deriveSetId('[Work Order] 2026 Topps Chrome', ''), '2026-topps-chrome');
  assert.equal(wo.deriveSetId('[Work Order] ***', ''), null);
});

test('isWorkOrder accepts the label or the type', () => {
  assert.equal(wo.isWorkOrder({ labels: [{ name: 'work-order' }] }), true);
  assert.equal(wo.isWorkOrder({ labels: [], type: { name: 'Work Order' } }), true);
  assert.equal(wo.isWorkOrder({ labels: [{ name: 'automation' }], type: { name: 'Task' } }), false);
  assert.equal(wo.isWorkOrder(null), false);
});

test('planIdentity copies the body UUID instead of minting (#77)', () => {
  const plan = wo.planIdentity({
    title: TABLE_TITLE, body: TABLE_BODY, pinned: {},
    mint: () => { throw new Error('must not mint when the body records a UUID'); },
  });
  assert.equal(plan.action, 'write');
  assert.equal(plan.setId, '2025-panini-prizm-draft-picks');
  assert.equal(plan.uuid, UUID);
  assert.equal(plan.uuidSource, 'body');
  assert.deepEqual(plan.changed, ['set_id', 'uuid']);
});

const NO_MINT = () => { throw new Error('must not mint'); };

test('planIdentity mints only when the API lookup says the set is absent', () => {
  const plan = wo.planIdentity({ title: '', body: FORM_BODY, pinned: {}, apiLookup: 'absent', mint: () => 'minted' });
  assert.equal(plan.uuid, 'minted');
  assert.equal(plan.uuidSource, 'minted');
});

test('planIdentity defers the UUID on an issue event (no API lookup yet)', () => {
  const plan = wo.planIdentity({ title: '', body: FORM_BODY, pinned: {}, mint: NO_MINT });
  assert.equal(plan.action, 'write');
  assert.equal(plan.uuid, null);
  assert.equal(plan.uuidSource, 'deferred');
  assert.deepEqual(plan.changed, ['set_id']);

  const pinnedSlug = wo.planIdentity({ title: '', body: FORM_BODY, pinned: { setId: 'kept' }, mint: NO_MINT });
  assert.equal(pinnedSlug.action, 'noop');

  const fromBody = wo.planIdentity({ title: TABLE_TITLE, body: TABLE_BODY, pinned: {}, mint: NO_MINT });
  assert.equal(fromBody.uuid, UUID);
  assert.deepEqual(fromBody.changed, ['set_id', 'uuid']);
});

test('planIdentity reuses the existing API set UUID for Prizm Draft Picks (#77) and mints nothing', () => {
  const plan = wo.planIdentity({
    title: TABLE_TITLE, body: TABLE_BODY, pinned: {}, apiLookup: 'found', apiUuid: UUID, mint: NO_MINT,
  });
  assert.equal(plan.action, 'write');
  assert.equal(plan.uuid, 'a1e7c40a-d72f-47ca-860d-6d4f603b876f');
  assert.equal(plan.uuidSource, 'api');
  assert.deepEqual(plan.changed, ['set_id', 'uuid']);
});

test('planIdentity reuses the API set UUID even when the body records none', () => {
  const plan = wo.planIdentity({
    title: '', body: FORM_BODY, pinned: {}, apiLookup: 'found', apiUuid: UUID, mint: NO_MINT,
  });
  assert.equal(plan.uuid, UUID);
  assert.equal(plan.uuidSource, 'api');
});

test('planIdentity stops when the API set UUID disagrees with a pinned or body UUID', () => {
  const other = '00000000-0000-4000-8000-000000000000';
  const vsBody = wo.planIdentity({ title: TABLE_TITLE, body: TABLE_BODY, pinned: {}, apiLookup: 'found', apiUuid: other, mint: NO_MINT });
  assert.equal(vsBody.action, 'stop');
  assert.match(vsBody.reason, /Trading Card API/);
  const vsPinned = wo.planIdentity({ title: '', body: FORM_BODY, pinned: { uuid: other }, apiLookup: 'found', apiUuid: UUID, mint: NO_MINT });
  assert.equal(vsPinned.action, 'stop');
});

test('planIdentity stops when the lookup found a set but gave no valid UUID, or the result is unknown', () => {
  assert.equal(wo.planIdentity({ title: '', body: FORM_BODY, pinned: {}, apiLookup: 'found', mint: NO_MINT }).action, 'stop');
  assert.equal(wo.planIdentity({ title: '', body: FORM_BODY, pinned: {}, apiLookup: 'found', apiUuid: 'nope', mint: NO_MINT }).action, 'stop');
  assert.equal(wo.planIdentity({ title: '', body: FORM_BODY, pinned: {}, apiLookup: 'maybe', mint: NO_MINT }).action, 'stop');
});

test('planIdentity never overwrites pinned values', () => {
  const plan = wo.planIdentity({
    title: TABLE_TITLE, body: TABLE_BODY, pinned: { setId: 'kept-slug', uuid: UUID },
  });
  assert.equal(plan.action, 'noop');
  assert.equal(plan.setId, 'kept-slug');
  assert.equal(plan.uuid, UUID);

  const partial = wo.planIdentity({ title: TABLE_TITLE, body: TABLE_BODY, pinned: { setId: 'kept-slug' } });
  assert.equal(partial.setId, 'kept-slug');
  assert.deepEqual(partial.changed, ['uuid']);
});

test('planIdentity stops on a pinned/body UUID conflict and writes nothing', () => {
  const plan = wo.planIdentity({
    title: TABLE_TITLE, body: TABLE_BODY,
    pinned: { uuid: '00000000-0000-4000-8000-000000000000' },
  });
  assert.equal(plan.action, 'stop');
  assert.match(plan.reason, /differs/);
  assert.equal(plan.setId, undefined);
});

test('planIdentity treats a case-only UUID difference as the same UUID', () => {
  const plan = wo.planIdentity({ title: TABLE_TITLE, body: TABLE_BODY, pinned: { uuid: UUID.toUpperCase() } });
  assert.notEqual(plan.action, 'stop');
});

test('planIdentity stops when no set_id can be derived', () => {
  const plan = wo.planIdentity({ title: '[Work Order] !!!', body: '', pinned: {} });
  assert.equal(plan.action, 'stop');
});

// reserveIdentity against a stub client: the write path and the conflict path.
function stubGithub({ fieldValues = [], comments = [] } = {}) {
  const calls = [];
  const github = {
    calls,
    request: async (route, params) => {
      calls.push([route, params]);
      return route.startsWith('GET') ? { data: fieldValues } : { data: {} };
    },
    paginate: async () => comments,
    rest: {
      issues: {
        listComments: () => {},
        createComment: async (p) => calls.push(['createComment', p]),
        updateComment: async (p) => calls.push(['updateComment', p]),
      },
    },
  };
  return github;
}
const BOT = { login: 'github-actions[bot]', type: 'Bot' };
const context = { repo: { owner: 'cardtechie', repo: 'open-checklist-project' } };
const core = { notice() {}, info() {}, warning() {} };
const issue77 = { number: 77, title: TABLE_TITLE, body: TABLE_BODY, labels: [], type: { name: 'Work Order' } };

test('reserveIdentity writes both fields and comments once', async () => {
  const github = stubGithub();
  await wo.reserveIdentity({ github, context, core, issue: issue77 });
  const put = github.calls.find(([r]) => r.startsWith('POST'));
  assert.deepEqual(put[1].issue_field_values, [
    { field_id: wo.F_SETID, value: '2025-panini-prizm-draft-picks' },
    { field_id: wo.F_UUID, value: UUID },
  ]);
  const created = github.calls.filter(([r]) => r === 'createComment');
  assert.equal(created.length, 1);
  assert.ok(created[0][1].body.startsWith(wo.RESERVE_MARKER));
});

test('reserveIdentity writes only the identity fields, never the other field values (#87)', async () => {
  const github = stubGithub({
    fieldValues: [
      { issue_field_id: 19561085, data_type: 'date', issue_field_name: 'Target date', value: '2026-10-01' },
      { issue_field_id: wo.F_REL, data_type: 'date', issue_field_name: 'Release Date', value: '2026-09-28' },
      { issue_field_id: 19561086, data_type: 'single_select', issue_field_name: 'Effort', value: 'Medium' },
    ],
  });
  const plan = await wo.reserveIdentity({ github, context, core, issue: issue77 });
  assert.equal(plan.action, 'write');
  const writes = github.calls.filter(([r]) => r.startsWith('POST') || r.startsWith('PUT'));
  assert.equal(writes.length, 1);
  assert.equal(writes[0][0], 'POST /repos/{owner}/{repo}/issues/{issue_number}/issue-field-values');
  assert.deepEqual(writes[0][1].issue_field_values, [
    { field_id: wo.F_SETID, value: '2025-panini-prizm-draft-picks' },
    { field_id: wo.F_UUID, value: UUID },
  ]);
});

test('reserveIdentity writes only the missing field when one is already pinned', async () => {
  const github = stubGithub({
    fieldValues: [{ issue_field_id: wo.F_SETID, data_type: 'text', value: 'kept-slug' }],
  });
  await wo.reserveIdentity({ github, context, core, issue: issue77 });
  const post = github.calls.find(([r]) => r.startsWith('POST'));
  assert.deepEqual(post[1].issue_field_values, [{ field_id: wo.F_UUID, value: UUID }]);
});

test('identityValues is empty when nothing changed, so no empty array is ever sent', () => {
  assert.deepEqual(wo.identityValues({ changed: [] }), []);
});

test('reserveIdentity on Discover dispatch for #77 pins the existing API UUID', async () => {
  const github = stubGithub();
  const plan = await wo.reserveIdentity({ github, context, core, issue: issue77, apiLookup: 'found', apiUuid: UUID });
  assert.equal(plan.uuidSource, 'api');
  const put = github.calls.find(([r]) => r.startsWith('POST'));
  assert.deepEqual(put[1].issue_field_values, [
    { field_id: wo.F_SETID, value: '2025-panini-prizm-draft-picks' },
    { field_id: wo.F_UUID, value: 'a1e7c40a-d72f-47ca-860d-6d4f603b876f' },
  ]);
});

test('reserveIdentity ignores another bot account\'s reserve marker and posts its own', async () => {
  const github = stubGithub({
    comments: [{ id: 9, body: `${wo.RESERVE_MARKER}\nspoofed`, user: { login: 'evil-app[bot]', type: 'Bot' } }],
  });
  await wo.reserveIdentity({ github, context, core, issue: issue77 });
  assert.equal(github.calls.filter(([r]) => r === 'updateComment').length, 0);
  assert.equal(github.calls.filter(([r]) => r === 'createComment').length, 1);
});

test('stopInEffect ignores markers from any account but github-actions[bot] with type Bot', () => {
  const otherBot = { ...STOP_COMMENT, user: { login: 'evil-app[bot]', type: 'Bot' } };
  assert.equal(wo.stopInEffect([otherBot]), false);
  const spoofedType = { ...STOP_COMMENT, user: { login: 'github-actions[bot]', type: 'User' } };
  assert.equal(wo.stopInEffect([spoofedType]), false);
  // Another bot's later reserve comment must not supersede the real stop.
  const otherOk = { id: 5, body: `${wo.RESERVE_MARKER}\nok`, user: { login: 'evil-app[bot]', type: 'Bot' }, created_at: '2026-10-09T00:00:00Z' };
  assert.equal(wo.stopInEffect([STOP_COMMENT, otherOk]), true);
});

test('reserveIdentity updates its own earlier comment instead of adding one', async () => {
  const github = stubGithub({
    comments: [{ id: 9, body: `${wo.RESERVE_MARKER}\nold`, user: BOT }],
  });
  await wo.reserveIdentity({ github, context, core, issue: issue77 });
  assert.equal(github.calls.filter(([r]) => r === 'createComment').length, 0);
  assert.equal(github.calls.filter(([r]) => r === 'updateComment').length, 1);
});

test('reserveIdentity writes nothing on a UUID conflict', async () => {
  const github = stubGithub({
    fieldValues: [{ issue_field_id: wo.F_UUID, data_type: 'text', value: '00000000-0000-4000-8000-000000000000' }],
  });
  const plan = await wo.reserveIdentity({ github, context, core, issue: issue77 });
  assert.equal(plan.action, 'stop');
  assert.equal(github.calls.filter(([r]) => r.startsWith('POST')).length, 0);
  const created = github.calls.filter(([r]) => r === 'createComment');
  assert.ok(created[0][1].body.startsWith(wo.RESERVE_STOP_MARKER));
});

test('reserveIdentity skips an issue that is not a work order', async () => {
  const github = stubGithub();
  const res = await wo.reserveIdentity({
    github, context, core, issue: { number: 5, title: 'x', body: '', labels: [], type: null },
  });
  assert.equal(res.action, 'skip');
  assert.equal(github.calls.length, 0);
});

test('API_UUID_RE accepts only an exact lowercase hyphenated UUID', () => {
  assert.ok(wo.API_UUID_RE.test(UUID));
  for (const bad of [
    UUID.toUpperCase(),
    `${UUID}\n`,
    ` ${UUID}`,
    `${UUID}; rm -rf /`,
    `$(id)${UUID}`,
    UUID.replace(/-/g, ''),
    `{${UUID}}`,
    '',
  ]) {
    assert.equal(wo.API_UUID_RE.test(bad), false, JSON.stringify(bad));
  }
});

const STOP_COMMENT = { id: 4, body: `${wo.RESERVE_STOP_MARKER}\nconflict`, user: BOT, created_at: '2026-10-05T00:00:00Z' };
const PINNED = [
  { issue_field_id: wo.F_SETID, data_type: 'text', value: '2025-panini-prizm-draft-picks' },
  { issue_field_id: wo.F_UUID, data_type: 'text', value: UUID },
];
const now = () => '2026-10-12T00:00:00.000Z';

test('stopInEffect: a reserve stop counts until a lookup-run reserve comment is written after it', () => {
  assert.equal(wo.stopInEffect([]), false);
  assert.equal(wo.stopInEffect([STOP_COMMENT]), true);
  const older = { id: 3, body: `${wo.RESERVE_MARKER}\nrun: api-lookup\nok`, user: BOT, created_at: '2026-10-01T00:00:00Z' };
  assert.equal(wo.stopInEffect([older, STOP_COMMENT]), true);
  const newer = { ...older, updated_at: '2026-10-06T00:00:00Z' };
  assert.equal(wo.stopInEffect([newer, STOP_COMMENT]), false);
  // A later reserve comment from an issue-event run, or an untagged one, never clears it.
  const issueEvent = { ...newer, body: `${wo.RESERVE_MARKER}\nrun: issue-event\nok` };
  assert.equal(wo.stopInEffect([issueEvent, STOP_COMMENT]), true);
  const untagged = { ...newer, body: `${wo.RESERVE_MARKER}\nok` };
  assert.equal(wo.stopInEffect([untagged, STOP_COMMENT]), true);
  const human = { ...STOP_COMMENT, user: { type: 'User' } };
  assert.equal(wo.stopInEffect([human]), false);
});

test('reserveIdentity lookup-run noop after a corrected conflict rewrites the reserve comment to supersede the stop', async () => {
  const github = stubGithub({ fieldValues: PINNED, comments: [STOP_COMMENT] });
  const plan = await wo.reserveIdentity({ github, context, core, issue: issue77, apiLookup: 'found', apiUuid: UUID, now });
  assert.equal(plan.action, 'noop');
  assert.equal(github.calls.filter(([r]) => r.startsWith('POST')).length, 0);
  const created = github.calls.filter(([r]) => r === 'createComment');
  assert.equal(created.length, 1);
  assert.ok(created[0][1].body.startsWith(wo.RESERVE_MARKER));
  assert.match(created[0][1].body, /Supersedes the earlier `ocp-reserve-stop:v1` comment/);
  assert.match(created[0][1].body, /2026-10-12T00:00:00\.000Z/);
  assert.equal(wo.runTag(created[0][1]), wo.RUN_LOOKUP);
});

test('reserveIdentity on an issue event with a stop in effect writes nothing at all', async () => {
  for (const fieldValues of [PINNED, []]) {
    const github = stubGithub({ fieldValues, comments: [STOP_COMMENT] });
    const plan = await wo.reserveIdentity({ github, context, core, issue: issue77, now });
    assert.equal(plan.action, 'held');
    assert.equal(github.calls.filter(([r]) => r.startsWith('POST') || r.startsWith('GET')).length, 0);
    assert.equal(github.calls.filter(([r]) => r === 'createComment' || r === 'updateComment').length, 0);
  }
});

test('isLookupRun: only absent, or found with a lowercase hyphenated UUID', () => {
  assert.equal(wo.isLookupRun('absent', null), true);
  assert.equal(wo.isLookupRun('found', UUID), true);
  assert.equal(wo.isLookupRun('found', UUID.toUpperCase()), false);
  assert.equal(wo.isLookupRun('found', null), false);
  assert.equal(wo.isLookupRun(null, UUID), false);
});

test('planIdentity tags each stop with a machine-readable code', () => {
  const other = '00000000-0000-4000-8000-000000000000';
  assert.equal(wo.planIdentity({ title: TABLE_TITLE, body: TABLE_BODY, pinned: {}, apiLookup: 'found', apiUuid: other }).code, 'api-uuid-mismatch');
  assert.equal(wo.planIdentity({ title: '', body: FORM_BODY, pinned: { uuid: other }, apiLookup: 'found', apiUuid: UUID }).code, 'api-uuid-mismatch');
  assert.equal(wo.planIdentity({ title: '', body: FORM_BODY, pinned: {}, apiLookup: 'found', apiUuid: UUID.toUpperCase() }).code, 'api-uuid-invalid');
  assert.equal(wo.planIdentity({ title: '', body: FORM_BODY, pinned: {}, apiLookup: 'maybe' }).code, 'api-lookup-invalid');
  assert.equal(wo.planIdentity({ title: TABLE_TITLE, body: TABLE_BODY, pinned: { uuid: other } }).code, 'pinned-body-mismatch');
  assert.equal(wo.planIdentity({ title: '[Work Order] !!!', body: '', pinned: {} }).code, 'no-set-id');
});

// A stateful stub: field values and comments persist across runs, and every write
// advances a clock, so a sequence of runs can be replayed against one issue.
function statefulGithub({ fieldValues = [] } = {}) {
  const state = { fields: [...fieldValues], comments: [], tick: 0, calls: [] };
  const stamp = () => `2026-10-12T00:00:${String(++state.tick).padStart(2, '0')}Z`;
  const github = {
    state,
    calls: state.calls,
    request: async (route, params) => {
      state.calls.push([route, params]);
      if (route.startsWith('GET')) return { data: state.fields.map((f) => ({ ...f })) };
      for (const v of params.issue_field_values) {
        state.fields = state.fields.filter((f) => f.issue_field_id !== v.field_id);
        state.fields.push({ issue_field_id: v.field_id, data_type: 'text', value: v.value });
      }
      return { data: {} };
    },
    paginate: async () => state.comments.map((c) => ({ ...c })),
    rest: {
      issues: {
        listComments: () => {},
        createComment: async (p) => {
          state.calls.push(['createComment', p]);
          const at = stamp();
          state.comments.push({ id: state.comments.length + 1, body: p.body, user: BOT, created_at: at, updated_at: at });
        },
        updateComment: async (p) => {
          state.calls.push(['updateComment', p]);
          const c = state.comments.find((x) => x.id === p.comment_id);
          c.body = p.body;
          c.updated_at = stamp();
        },
      },
    },
  };
  return github;
}

test('an API-UUID-mismatch stop survives a later label event and clears only on a matching lookup dispatch', async () => {
  const other = '00000000-0000-4000-8000-000000000000';
  // set_id and a UUID are already pinned; the API holds the set under a different UUID.
  const github = statefulGithub({
    fieldValues: [
      { issue_field_id: wo.F_SETID, data_type: 'text', value: '2025-panini-prizm-draft-picks' },
      { issue_field_id: wo.F_UUID, data_type: 'text', value: UUID },
    ],
  });
  const issue = { ...issue77, body: FORM_BODY };

  // 1. Discover dispatch: the lookup found the set under another UUID. Stop.
  const first = await wo.reserveIdentity({ github, context, core, issue, apiLookup: 'found', apiUuid: other, now });
  assert.equal(first.action, 'stop');
  const stop = github.state.comments.find((c) => c.body.startsWith(wo.RESERVE_STOP_MARKER));
  assert.match(stop.body, /^reason: api-uuid-mismatch$/m);
  assert.equal(wo.stopInEffect(github.state.comments), true);

  // 2. A `labeled` issue event (no API lookup). It must not supersede the stop.
  const before = github.state.comments.map((c) => ({ ...c }));
  const second = await wo.reserveIdentity({ github, context, core, issue, now });
  assert.equal(second.action, 'held');
  assert.deepEqual(github.state.comments, before);
  assert.equal(wo.stopInEffect(github.state.comments), true);

  // 3. Discover dispatch again, and this time the lookup matches the pinned UUID.
  const third = await wo.reserveIdentity({ github, context, core, issue, apiLookup: 'found', apiUuid: UUID, now });
  assert.equal(third.action, 'noop');
  const reserve = github.state.comments.find((c) => c.body.startsWith(wo.RESERVE_MARKER));
  assert.equal(wo.runTag(reserve), wo.RUN_LOOKUP);
  assert.equal(wo.stopInEffect(github.state.comments), false);
});

test('an issue-event reserve comment written before any stop is tagged issue-event', async () => {
  const github = statefulGithub();
  await wo.reserveIdentity({ github, context, core, issue: issue77, now });
  const reserve = github.state.comments.find((c) => c.body.startsWith(wo.RESERVE_MARKER));
  assert.equal(wo.runTag(reserve), wo.RUN_ISSUE_EVENT);
});

test('reserveIdentity noop with no stop in effect writes no comment', async () => {
  const github = stubGithub({ fieldValues: PINNED });
  const plan = await wo.reserveIdentity({ github, context, core, issue: issue77, now });
  assert.equal(plan.action, 'noop');
  assert.equal(github.calls.filter(([r]) => r === 'createComment' || r === 'updateComment').length, 0);
});

test('reserveIdentity lookup-run write after a stop notes that it supersedes the stop', async () => {
  const github = stubGithub({ comments: [STOP_COMMENT] });
  await wo.reserveIdentity({ github, context, core, issue: issue77, apiLookup: 'found', apiUuid: UUID, now });
  const created = github.calls.filter(([r]) => r === 'createComment');
  assert.equal(created.length, 1);
  assert.ok(created[0][1].body.startsWith(wo.RESERVE_MARKER));
  assert.match(created[0][1].body, /Supersedes the earlier/);
});

// --- backfillWorkOrders (#117) ---
function pagedGithub(issues) {
  const seen = [];
  const current = Object.fromEntries(issues.map((i) => [i.number, { ...i, state: 'open' }]));
  return {
    seen,
    current,
    paginate: async (fn, params) => { seen.push(params); return issues; },
    rest: {
      issues: {
        listForRepo: () => {},
        get: async ({ issue_number }) => ({ data: current[issue_number] }),
      },
    },
  };
}
const wo1 = (n) => ({ number: n, title: `[Work Order] Set ${n}`, body: '', labels: [{ name: 'work-order' }] });

test('backfillWorkOrders skips pull requests and non-work-orders, reserves the rest', async () => {
  const github = pagedGithub([
    wo1(1),
    { ...wo1(2), pull_request: {} },
    { number: 3, title: 'plain issue', body: '', labels: [] },
    wo1(4),
  ]);
  const reserved = [];
  const reserve = async ({ issue }) => { reserved.push(issue.number); return { action: 'write' }; };
  const s = await wo.backfillWorkOrders({ github, context, core, reserve });
  assert.deepEqual(reserved, [1, 4]);
  assert.equal(s.reserved, 2);
  assert.equal(github.seen[0].state, 'open');
});

test('backfillWorkOrders revalidates each issue just before reserving it', async () => {
  const github = pagedGithub([wo1(1), wo1(2), wo1(3), wo1(4)]);
  // After the list returned: #1 was closed, #2 lost its label, #3 became a PR, #4 changed title.
  github.current[1].state = 'closed';
  github.current[2].labels = [];
  github.current[3].pull_request = {};
  github.current[4].title = '[Work Order] Renamed';
  const reserved = [];
  const reserve = async ({ issue }) => { reserved.push(issue); return { action: 'write' }; };
  const s = await wo.backfillWorkOrders({ github, context, core, reserve });
  assert.deepEqual(reserved.map((i) => i.number), [4]);
  assert.equal(reserved[0].title, '[Work Order] Renamed');
  assert.equal(s.reserved, 1);
  assert.equal(s.skipped, 3);
});

test('backfillWorkOrders counts noop as skipped and stop/held as held', async () => {
  const github = pagedGithub([wo1(1), wo1(2), wo1(3)]);
  const actions = { 1: 'noop', 2: 'stop', 3: 'held' };
  const reserve = async ({ issue }) => ({ action: actions[issue.number] });
  const s = await wo.backfillWorkOrders({ github, context, core, reserve });
  assert.equal(s.skipped, 1);
  assert.equal(s.held, 2);
});

test('backfillWorkOrders does not stop on one failure and reports it', async () => {
  const github = pagedGithub([wo1(1), wo1(2), wo1(3)]);
  const reserve = async ({ issue }) => {
    if (issue.number === 2) throw new Error('boom');
    return { action: 'write' };
  };
  const s = await wo.backfillWorkOrders({ github, context, core, reserve });
  assert.equal(s.reserved, 2);
  assert.equal(s.failed, 1);
  assert.deepEqual(s.failedIssues, [2]);
});

test('backfillWorkOrders is idempotent: a second run over reserved state writes nothing', async () => {
  const gh = stubGithub();
  let pinned = [];
  gh.request = async (route, params) => {
    gh.calls.push([route, params]);
    if (route.startsWith('GET')) return { data: pinned };
    pinned = params.issue_field_values.map((v) => ({ issue_field_id: v.field_id, value: v.value }));
    return { data: {} };
  };
  gh.rest.issues.listForRepo = () => {};
  gh.rest.issues.get = async () => ({ data: { ...issue77, state: 'open' } });
  gh.paginate = async (fn) => (fn === gh.rest.issues.listForRepo ? [issue77] : []);
  const first = await wo.backfillWorkOrders({ github: gh, context, core });
  assert.equal(first.reserved, 1);
  const writesAfterFirst = gh.calls.filter(([r]) => r.startsWith('POST') || r === 'createComment').length;
  const second = await wo.backfillWorkOrders({ github: gh, context, core });
  assert.equal(second.reserved, 0);
  assert.equal(second.skipped, 1);
  const writesAfterSecond = gh.calls.filter(([r]) => r.startsWith('POST') || r === 'createComment').length;
  assert.equal(writesAfterSecond, writesAfterFirst);
});

test('backfillWorkOrders honors pagination across pages (paginate result is used whole)', async () => {
  const many = Array.from({ length: 250 }, (_, i) => wo1(i + 1));
  const github = pagedGithub(many);
  const s = await wo.backfillWorkOrders({ github, context, core, reserve: async () => ({ action: 'write' }) });
  assert.equal(s.reserved, 250);
  assert.equal(github.seen[0].per_page, 100);
});
