import assert from 'node:assert/strict';
import { resolve } from 'node:path';
import { Readable, Writable } from 'node:stream';
import test from 'node:test';
import { createBridge, serveJsonl } from '../scripts/hwp_paseo_bridge.mjs';

const cwd = resolve('selected-workspace');
const model = 'provider/example/model';
const prompt = { model, text: '문서를 편집해 줘.' };
const privateText = 'NOT-FOR-PUBLIC-OUTPUT';

function deferred() {
  let release;
  const promise = new Promise((done) => { release = done; });
  return { promise, release };
}

function fixture(overrides = {}) {
  const calls = [];
  let bound;
  let timeline;
  let connection;
  let seq = 0;
  const events = {
    emit(event, meta) {
      timeline?.({ agentId: bound, event: { provider: 'omp', ...event }, ...meta });
    },
    add(item, turnId = 'turn-1') {
      events.emit({ type: 'timeline', turnId, item }, { seq: seq++, epoch: 'epoch-1' });
    },
    ask(request, turnId = 'turn-1') {
      events.emit({ type: 'permission_requested', request: { provider: 'omp', ...request }, turnId });
    },
    disconnect() { connection({ status: 'disconnected', reason: privateText }); },
  };
  const client = {
    async connect() { calls.push(['connect']); },
    subscribeConnectionStatus(listener) { connection = listener; return () => {}; },
    async cancelAgent(id) { calls.push(['cancel', id]); await overrides.cancel?.(events); },
    async respondToPermissionAndWait(id, requestId, response) {
      calls.push(['permission', id, requestId, response]);
      await overrides.permission?.(events);
    },
    async close() { calls.push(['close']); await overrides.close?.(); },
  };
  const api = {
    providers: { async listModels(provider, input) {
      calls.push(['models', provider, input]);
      return { provider, models: [
        { provider, id: model }, { provider, id: 'other/model' },
        { provider, id: 'hidden', isSelectable: false }, { provider: 'other', id: 'foreign' },
      ] };
    } },
    agents: { async create(input) {
      calls.push(['create', input]);
      bound = input.agentId;
      return {
        id: overrides.foreignId ?? bound,
        timeline: { subscribe(listener) {
          timeline = listener;
          calls.push(['subscribe', bound]);
          return { ready: overrides.ready ?? Promise.resolve() };
        } },
        async refresh() {
          calls.push(['refresh', bound]);
          return { agent: { id: bound, cwd, model, provider: 'omp', currentModeId: 'ask', status: 'idle',
            pendingPermissions: [], ...overrides.snapshot?.() } };
        },
        async send(text, options) {
          calls.push(['send', text, options]);
          if (overrides.send) await overrides.send(events, options);
          else events.emit({ type: 'turn_started', turnId: 'turn-1' });
        },
      };
    } },
    async dispose() { calls.push(['dispose']); },
  };
  const bridge = createBridge({ cwd, client, api });
  const request = (method, params = {}) => bridge.request(method, params);
  const mutate = async (method, params = {}) =>
    request(method, { ...params, chatRevision: (await request('state')).chatRevision });
  return { calls, events, request, mutate, close: bridge.close, id: () => bound };
}

async function running(overrides) {
  const f = fixture(overrides);
  await f.request('connect');
  await f.mutate('send', prompt);
  return f;
}

function toolRequest(id) {
  return { id, name: 'write', kind: 'tool', title: 'Allow tool: write',
    detail: { type: 'write', filePath: 'document.hwpx', content: privateText },
    metadata: { toolApproval: 'omp_rpc_ui_tool_approval', approveValue: 'Approve Once', toolArgs: { content: privateText } },
    actions: [
      { id: 'deny', label: 'Deny', behavior: 'deny' },
      { id: 'approve', label: 'Approve Once', behavior: 'allow' },
      { id: 'approve-option-0', label: 'Approve write for this session', behavior: 'allow' },
    ] };
}

function questionRequest(id, questions, metadata = { extensionUiMethod: 'form' }) {
  return { id, name: 'OMP ask', kind: 'question', title: questions[0].question,
    metadata, input: { questions } };
}

function options(...labels) { return labels.map((label) => ({ label })); }

const confirmTitle = 'HWP Studio · HWPX 편집 확인';
const confirmLabels = ['이 변경 한 번 적용', '거부'];

function hwpxRequest(id, target) {
  const title = `${confirmTitle}\n${typeof target === 'string' ? target : JSON.stringify(target)}`;
  return { ...questionRequest(id, [{ question: title, header: 'Response', options: options(...confirmLabels),
    multiSelect: false }], { extensionUiMethod: 'select', answerHeader: 'Response' }), name: 'OMP select' };
}

test('connect only reads the OMP catalog; new exact agent subscribes before the first send', async () => {
  const ready = deferred();
  const f = fixture({ ready: ready.promise });
  const offline = await f.request('state');
  assert.equal(offline.phase, 'offline');
  assert.equal(offline.sessionId, '');
  assert.equal(offline.chatRevision, '');
  const readyChat = await f.request('connect');
  assert.deepEqual(readyChat.models, [model, 'other/model']);
  assert.match(readyChat.sessionId, /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/u);
  assert.ok(readyChat.chatRevision);
  assert.deepEqual(f.calls, [['connect'], ['models', 'omp', { cwd }]]);
  const sending = f.request('send', { ...prompt, chatRevision: readyChat.chatRevision });
  const admitted = await f.request('state');
  assert.notEqual(admitted.chatRevision, readyChat.chatRevision);
  await assert.rejects(f.request('send', { ...prompt, chatRevision: readyChat.chatRevision }), /대화 상태가 바뀌었습니다/u);
  await assert.rejects(f.request('send', { ...prompt, chatRevision: admitted.chatRevision }), /아직 끝나지 않았습니다/u);
  await assert.rejects(f.request('disconnect', { chatRevision: admitted.chatRevision }), /연결을 끊을 수 없습니다/u);
  assert.deepEqual(f.calls.map(([name]) => name), ['connect', 'models', 'create', 'subscribe']);
  const created = f.calls[2][1];
  assert.equal(created.agentId, f.id());
  assert.equal(created.cwd, cwd);
  assert.equal(created.config.provider, `omp/${model}`);
  assert.equal(created.config.modeId, 'ask');
  assert.ok(created.title);
  for (const key of ['prompt', 'git', 'worktree', 'parent']) assert.ok(!Object.hasOwn(created, key));
  ready.release();
  const started = await sending;
  assert.equal(started.phase, 'running');
  assert.equal(started.sessionId, readyChat.sessionId);
  assert.notEqual(started.chatRevision, admitted.chatRevision);
  assert.equal(f.calls.at(-1)[2].sessionMode, 'ask');
  assert.equal(f.calls.at(-1)[2].activeTurnBehavior, 'queue');
  assert.deepEqual((await f.request('state')).messages, []);
  f.events.emit({ type: 'turn_completed', turnId: 'turn-1' });
  await assert.rejects(f.mutate('send', { ...prompt, model: 'other/model' }));
  const disconnected = await f.mutate('disconnect');
  assert.equal(disconnected.phase, 'offline');
  assert.equal(disconnected.sessionId, '');
  assert.equal(disconnected.chatRevision, '');
  assert.deepEqual(f.calls.slice(-2), [['close'], ['dispose']]);
});

test('foreign IDs and mismatched effective models/modes never receive the prompt', async () => {
  for (const overrides of [
    { foreignId: 'not-the-created-agent' }, { snapshot: () => ({ model: 'fallback' }) },
    { snapshot: () => ({ currentModeId: 'full' }) }, { snapshot: () => ({ cwd: resolve('different-workspace') }) },
    { snapshot: () => { throw new Error(privateText); } },
  ]) {
    const f = fixture(overrides);
    await f.request('connect');
    await assert.rejects(f.mutate('send', prompt), (error) => !error.message.includes(privateText));
    assert.equal((await f.request('state')).phase, 'error');
    assert.ok(!f.calls.some(([name]) => name === 'send'));
    await assert.rejects(f.mutate('send', prompt));
    assert.equal(f.calls.filter(([name]) => name === 'create').length, 1);
  }
});

test('all mutations reject missing, invalid, previous turn, and previous session revisions at dispatch', async () => {
  let turn = 0;
  const f = await running({ send: async events => { events.emit({ type: 'turn_started', turnId: `turn-${++turn}` }); } });
  const methods = [
    ['send', prompt], ['cancel', {}], ['disconnect', {}],
    ['permission', { requestId: 'reused-permission', choice: 'approve' }],
  ];
  f.events.ask(toolRequest('reused-permission'));
  const oldTurn = await f.request('state');
  f.events.add({ type: 'assistant_message', text: '응답' });
  f.events.add({ type: 'assistant_message', text: '계속' });
  f.events.emit({ type: 'turn_started', turnId: 'turn-1' });
  f.events.emit({ type: 'turn_completed', turnId: 'wrong-turn' });
  assert.equal((await f.request('state')).chatRevision, oldTurn.chatRevision);
  f.events.emit({ type: 'turn_completed', turnId: 'turn-1' });
  const idle = await f.request('state');
  assert.notEqual(idle.chatRevision, oldTurn.chatRevision);
  await f.mutate('send', prompt);
  f.events.ask(toolRequest('reused-permission'), 'turn-2');
  f.events.emit({ type: 'permission_resolved', requestId: 'reused-permission', turnId: 'turn-1' });
  const newTurn = await f.request('state');
  assert.equal(newTurn.sessionId, oldTurn.sessionId);
  assert.notEqual(newTurn.chatRevision, idle.chatRevision);
  assert.equal(newTurn.permissions[0].id, 'reused-permission');
  const mutated = f.calls.length;
  for (const chatRevision of [undefined, null, 1, '', oldTurn.chatRevision, idle.chatRevision]) {
    for (const [method, params] of methods) {
      await assert.rejects(f.request(method, { ...params, chatRevision }), /대화 상태가 바뀌었습니다/u);
    }
  }
  assert.equal(f.calls.length, mutated);
  await f.mutate('permission', { requestId: 'reused-permission', choice: 'deny' });
  assert.equal((await f.request('state')).chatRevision, newTurn.chatRevision);
  f.events.emit({ type: 'turn_completed', turnId: 'turn-2' });
  const oldSession = await f.request('state');
  await f.mutate('disconnect');

  const next = fixture();
  const nextSession = await next.request('connect');
  assert.notEqual(nextSession.sessionId, oldSession.sessionId);
  assert.notEqual(nextSession.chatRevision, oldSession.chatRevision);
  for (const [method, params] of methods) {
    await assert.rejects(next.request(method, { ...params, chatRevision: oldSession.chatRevision }), /대화 상태가 바뀌었습니다/u);
  }
  assert.deepEqual(next.calls.map(([name]) => name), ['connect', 'models']);
});

test('projection keeps public transcript order and excludes reasoning and raw tool values', async () => {
  const f = await running();
  f.events.emit({ type: 'timeline', item: { type: 'assistant_message', text: privateText } }, { agentId: 'foreign' });
  f.events.add({ type: 'user_message', text: '본문 변경' });
  f.events.add({ type: 'reasoning', text: privateText });
  f.events.add({ type: 'assistant_message', messageId: 'm1', text: '대상을 ' });
  f.events.add({ type: 'assistant_message', messageId: 'm1', text: '확인합니다.' });
  f.events.add({ type: 'tool_call', callId: 'c1', name: 'hwpx_edit', status: 'running', detail: { type: 'unknown', input: privateText } });
  f.events.add({ type: 'tool_call', callId: 'c1', name: 'hwpx_edit', status: 'completed', detail: { type: 'unknown', output: privateText } });
  f.events.add({ type: 'assistant_message', text: '변경했습니다.' });
  f.events.emit({ type: 'timeline', item: { type: 'assistant_message', text: privateText } }, { seq: 5, epoch: 'epoch-1' });
  f.events.emit({ type: 'turn_completed', turnId: 'turn-1' });
  const state = await f.request('state');
  assert.equal(state.phase, 'idle');
  assert.deepEqual(state.messages, [
    { role: 'user', text: '본문 변경' }, { role: 'assistant', text: '대상을 확인합니다.' },
    { role: 'tool', text: 'hwpx_edit: 완료' },
    { role: 'assistant', text: '변경했습니다.' },
  ]);
  assert.ok(!JSON.stringify(state).includes(privateText));
});

test('an uncertain send stays non-idle, including a rejected submit echo or stale finish', async () => {
  const f = fixture({ send: async () => { throw new Error(privateText); } });
  await f.request('connect');
  await assert.rejects(f.mutate('send', prompt), /전송을 확인할 수 없습니다/u);
  const id = f.calls.at(-1)[2].messageId;
  f.events.emit({ type: 'timeline', item: { type: 'user_message', text: prompt.text, clientMessageId: id } });
  f.events.emit({ type: 'turn_completed', turnId: 'stale-turn' });
  assert.equal((await f.request('state')).phase, 'error');
  await assert.rejects(f.mutate('send', prompt));
  await assert.rejects(f.mutate('disconnect'));
  f.events.emit({ type: 'turn_started', turnId: 'actual-turn' });
  assert.equal((await f.request('state')).phase, 'running');
  f.events.emit({ type: 'turn_completed', turnId: 'actual-turn' });
  assert.equal((await f.request('state')).phase, 'idle');
  assert.equal(f.calls.filter(([name]) => name === 'send').length, 1);
});

test('queue admission is neither a turn start nor proof an unstarted turn can be canceled', async () => {
  const f = await running({ send: async () => {} });
  assert.equal((await f.request('state')).phase, 'running');
  const queued = await f.request('state');
  await assert.rejects(f.mutate('cancel'), /중지할 OMP 작업을 확인할 수 없습니다/u);
  assert.ok(!f.calls.some(([name]) => name === 'cancel'));
  const messageId = f.calls.at(-1)[2].messageId;
  f.events.add({ type: 'user_message', text: prompt.text, clientMessageId: messageId });
  const started = await f.request('state');
  assert.notEqual(queued.chatRevision, started.chatRevision);
  await assert.rejects(f.request('cancel', { chatRevision: queued.chatRevision }), /대화 상태가 바뀌었습니다/u);
  f.events.emit({ type: 'turn_started', turnId: 'turn-1' });
  assert.equal((await f.request('state')).chatRevision, started.chatRevision);
  assert.equal((await f.mutate('cancel')).phase, 'stopping');
});

test('cancel acknowledgement or rejection never substitutes for the bound terminal event', async () => {
  for (const fail of [false, true]) {
    const f = await running({ cancel: async () => { if (fail) throw new Error(privateText); } });
    f.events.ask(toolRequest('pending-on-stop'));
    if (fail) await assert.rejects(f.mutate('cancel'), /중지 여부를 확인할 수 없습니다/u);
    else assert.equal((await f.mutate('cancel')).phase, 'stopping');
    f.events.emit({ type: 'turn_canceled', turnId: 'stale-turn' });
    const stopping = await f.request('state');
    assert.equal(stopping.phase, 'stopping');
    assert.deepEqual(stopping.permissions, []);
    assert.deepEqual(stopping.messages, []);
    await assert.rejects(f.mutate('cancel'));
    await assert.rejects(f.mutate('permission', { requestId: 'pending-on-stop', choice: 'approve' }));
    await assert.rejects(f.mutate('disconnect'));
    assert.deepEqual(f.calls.filter(([name]) => name === 'cancel'), [['cancel', f.id()]]);
    f.events.emit({ type: 'turn_canceled', turnId: 'turn-1', reason: privateText });
    assert.equal((await f.request('state')).phase, 'idle');
    assert.ok(!JSON.stringify(await f.request('state')).includes(privateText));
  }
});

test('an idle transport close failure is not reported as an offline success', async () => {
  const f = fixture({ close: async () => { throw new Error(privateText); } });
  await f.request('connect');
  await assert.rejects(f.mutate('disconnect'), /종료를 확인할 수 없습니다/u);
  const state = await f.request('state');
  assert.equal(state.phase, 'error');
  assert.ok(!JSON.stringify(state).includes(privateText));
  assert.deepEqual(f.calls.slice(-2), [['close'], ['dispose']]);
});

test('native tool approvals accept only the offered once/deny action and never reopen a stale request', async () => {
  const f = await running();
  f.events.ask(toolRequest('native-tool'));
  let state = await f.request('state');
  assert.equal(state.phase, 'permission');
  assert.equal(state.permissions[0].detail, 'document.hwpx');
  assert.deepEqual(state.permissions[0].choices.map(({ id }) => id), ['deny', 'approve']);
  assert.ok(!JSON.stringify(state).includes(privateText));
  await assert.rejects(f.mutate('permission', { requestId: 'native-tool', choice: 'approve-option-0' }));
  await assert.rejects(f.mutate('permission', { requestId: 'foreign', choice: 'approve' }));
  state = await f.mutate('permission', { requestId: 'native-tool', choice: 'approve' });
  assert.equal(state.phase, 'running');
  assert.deepEqual(f.calls.at(-1), ['permission', f.id(), 'native-tool', { behavior: 'allow', selectedActionId: 'approve' }]);
  f.events.ask(toolRequest('native-tool'));
  assert.deepEqual((await f.request('state')).permissions, []);
  f.events.ask(toolRequest('deny-tool'));
  await f.mutate('permission', { requestId: 'deny-tool', choice: 'deny' });
  assert.deepEqual(f.calls.at(-1)[3], { behavior: 'deny', selectedActionId: 'deny' });
});

test('generic-select tool approvals remain narrowly scoped', async () => {
  const f = await running();
  f.events.ask(questionRequest('generic-tool', [{ question: `Allow tool: hwpx_edit\n${privateText}`, header: 'Response',
    options: options('Approve Once', 'Approve', 'Always Approve', 'Deny'), multiSelect: false }],
  { extensionUiMethod: 'select', answerHeader: 'Response' }));
  const card = (await f.request('state')).permissions[0];
  assert.equal(card.questions, undefined);
  assert.ok(!JSON.stringify(card).includes(privateText));
  assert.deepEqual(card.choices, [{ id: 'q0:approve', label: '편집 내용 확인' }, { id: 'q0:deny', label: '거부' }]);
  await assert.rejects(f.mutate('permission', { requestId: card.id, answers: { q0: 'Always Approve' } }));
  await f.mutate('permission', { requestId: card.id, choice: 'q0:approve' });
  assert.deepEqual(f.calls.at(-1)[3], { behavior: 'allow', updatedInput: { answers: { Response: 'Approve Once' } } });
});

test('a session grant next to OMP’s one-call Approve does not disable or broaden that button', async () => {
  const f = await running();
  f.events.ask(questionRequest('write-one', [{ question: 'Allow tool: hwpx_edit', header: 'Response',
    options: options('Approve', 'Approve write for this session', 'Deny'), multiSelect: false }],
  { extensionUiMethod: 'select', answerHeader: 'Response' }));
  const card = (await f.request('state')).permissions[0];
  assert.deepEqual(card.choices.map(choice => choice.id), ['q0:approve', 'q0:deny']);
  await f.mutate('permission', { requestId: card.id, choice: 'q0:approve' });
  assert.deepEqual(f.calls.at(-1)[3].updatedInput.answers, { Response: 'Approve' });
});

test('the native exact edit select shows the two paths and both complete texts, and only applies once', async () => {
  const f = await running();
  const target = { file: '문서.hwp', output: '저장/사본.hwpx', find: '기존 문구'.repeat(300), replace: '' };
  f.events.ask(hwpxRequest('exact-edit', target));
  const [card] = (await f.request('state')).permissions;
  assert.equal(card.title, confirmTitle);
  assert.equal(card.questions, undefined);
  assert.equal(card.detail,
    `원본 파일: "${target.file}"\n저장 경로: "${target.output}"\n변경 전: "${target.find}"\n변경 후: "" (빈 문자열)`);
  assert.deepEqual(card.choices, [{ id: 'q0:approve', label: confirmLabels[0] }, { id: 'q0:deny', label: confirmLabels[1] }]);
  await assert.rejects(f.mutate('permission', { requestId: card.id, answers: { q0: 'o0' } }));
  await assert.rejects(f.mutate('permission', { requestId: card.id, choice: 'Always Approve' }));
  await f.mutate('permission', { requestId: card.id, choice: 'q0:approve' });
  assert.deepEqual(f.calls.at(-1)[3], { behavior: 'allow', updatedInput: { answers: { Response: confirmLabels[0] } } });
  const replacement = '"새" 문구';
  f.events.ask(hwpxRequest('exact-deny', { ...target, find: '', replace: replacement }));
  const [denial] = (await f.request('state')).permissions;
  assert.equal(denial.detail,
    `원본 파일: "${target.file}"\n저장 경로: "${target.output}"\n변경 전: "" (빈 문자열)\n변경 후: ${JSON.stringify(replacement)}`);
  await f.mutate('permission', { requestId: denial.id, choice: 'q0:deny' });
  assert.deepEqual(f.calls.at(-1)[3], { behavior: 'allow', updatedInput: { answers: { Response: confirmLabels[1] } } });
});

test('invalid exact edit targets never fall through to a generic form or expose partial data', async () => {
  const f = await running();
  const target = { file: 'doc.hwpx', output: 'copy.hwpx', find: privateText, replace: '새 문구' };
  const wrongSelect = hwpxRequest('wrong-select', target);
  wrongSelect.input.questions[0].options.push({ label: 'Always Approve' });
  const mismatched = hwpxRequest('mismatched', target);
  mismatched.title = '다른 제목';
  const wrongMethod = hwpxRequest('wrong-method', target);
  wrongMethod.metadata.extensionUiMethod = 'form';
  for (const invalid of [
    hwpxRequest('truncated', JSON.stringify(target).slice(0, -2)),
    hwpxRequest('duplicate', `{"file":null,${JSON.stringify(target).slice(1)}`),
    hwpxRequest('no-effective-path', { ...target, output: '' }),
    hwpxRequest('overwrite-original', { ...target, output: target.file }),
    hwpxRequest('binary-output', { ...target, output: 'copy.hwp' }),
    hwpxRequest('oversize', { ...target, find: privateText + '가'.repeat(2000) }),
    hwpxRequest('oversize-title', { ...target, find: privateText + '가'.repeat(1800), replace: '나'.repeat(1800) }),
    hwpxRequest('hidden', { ...target, file: 'doc\u202e.hwpx' }),
    hwpxRequest('extra', { ...target, extra: true }),
    hwpxRequest('exact-secret', { ...target, replace: `OPENAI_API_KEY=${privateText}` }),
    wrongSelect, mismatched, wrongMethod,
  ]) {
    f.events.ask(invalid);
    const [card] = (await f.request('state')).permissions;
    assert.equal(card.id, invalid.id);
    assert.equal(card.questions, undefined);
    assert.deepEqual(card.choices, [{ id: '__deny', label: '거부' }]);
    assert.ok(!JSON.stringify(card).includes(privateText));
    await assert.rejects(f.mutate('permission', { requestId: card.id, choice: 'q0:approve' }));
    await assert.rejects(f.mutate('permission', { requestId: card.id, answers: { q0: 'o0' } }));
    await f.mutate('permission', { requestId: card.id, choice: '__deny' });
    assert.deepEqual(f.calls.at(-1)[3], { behavior: 'deny' });
  }
});

test('OMP forms map exact native headers, multiple selections, and bounded free text', async () => {
  const f = await running();
  f.events.ask(questionRequest('native-form', [
    { header: 'format', question: '파일 형식', options: options('HWPX', 'HWP'), multiSelect: false },
    { header: 'sections', question: '문서 구역', options: options('본문', '표'), multiSelect: true, allowOther: true },
    { header: 'comment', question: '추가 메모', options: [], multiSelect: false, allowEmpty: true },
  ]));
  const card = (await f.request('state')).permissions[0];
  assert.deepEqual(card.questions.map(({ key, multiple, freeText }) => [key, multiple, freeText]),
    [['q0', false, false], ['q1', true, true], ['q2', false, true]]);
  for (const answers of [
    { format: 'o0', q1: ['o0'], q2: '' }, { q0: 'arbitrary', q1: ['o0'], q2: '' },
    { q0: 'o0', q1: 'o0', q2: '' }, { q0: 'o0', q1: ['o0', 'o0'], q2: '' },
    { q0: 'o0', q1: [{ text: 'free' }, 'o0'], q2: '' }, { q0: 'o0', q1: ['o0'], q2: { text: 'a'.repeat(1025) } },
    { q0: 'o0', q1: ['o0', '각주'], q2: '' }, { q0: 'o0', q1: ['o0'], q2: { text: 'ok', choice: 'o1' } },
  ]) await assert.rejects(f.mutate('permission', { requestId: card.id, answers }));
  assert.ok(!f.calls.some(([name]) => name === 'permission'));
  await f.mutate('permission', { requestId: card.id, answers: { q0: 'o0', q1: ['o0', 'o1', { text: '각주' }], q2: '' } });
  assert.deepEqual(f.calls.at(-1)[3], { behavior: 'allow',
    updatedInput: { answers: { format: 'HWPX', sections: '본문, 표, 각주', comment: '' } } });
  f.events.ask(questionRequest('legacy-ask', [{ header: 'Response', question: '지역을 선택하세요',
    options: options('US', 'Canada', 'US, Canada'), multiSelect: true, allowOther: true }],
  { ompAsk: true, answerHeader: 'Response', optionLabels: ['US', 'Canada', 'US, Canada'] }));
  await assert.rejects(f.mutate('permission', { requestId: 'legacy-ask', answers: { q0: ['o0', 'o1'] } }));
  await f.mutate('permission', { requestId: 'legacy-ask', answers: { q0: ['o2'] } });
  assert.deepEqual(f.calls.at(-1)[3].updatedInput, { answers: { Response: 'US, Canada' } });
});

test('tagged text o1 is literal in both single and multiple choice answers', async () => {
  const f = await running();
  f.events.ask(questionRequest('literal', [
    { header: 'input', question: '이름', options: [], multiSelect: false },
    { header: 'single', question: '지역', options: options('서울', '부산'), multiSelect: false, allowOther: true },
    { header: 'multiple', question: '구역', options: options('본문', '표'), multiSelect: true, allowOther: true },
  ]));
  await assert.rejects(f.mutate('permission', { requestId: 'literal',
    answers: { q0: 'o1', q1: 'o1', q2: ['o0', 'o1'] } }));
  await f.mutate('permission', { requestId: 'literal',
    answers: { q0: { text: 'o1' }, q1: { text: 'o1' }, q2: ['o0', { text: 'o1' }] } });
  assert.deepEqual(f.calls.at(-1)[3].updatedInput.answers, { input: 'o1', single: 'o1', multiple: '본문, o1' });
});

test('sensitive inline approval details, titles, and fallback questions are redacted and denied', async () => {
  const f = await running();
  const select = { extensionUiMethod: 'select', answerHeader: 'Response' };
  function shell(id, command, title = 'Allow tool: bash') {
    return { ...toolRequest(id), name: 'bash', title, detail: { type: 'shell', command } };
  }
  for (const request of [
    shell('header', `curl -H 'Authorization: Basic ${privateText}' https://example.com`),
    shell('assignment', `OPENAI_API_KEY=${privateText} example`),
    shell('flag', `example --client_secret='${privateText}'`),
    shell('url', `curl https://name:${privateText}@example.com`),
    shell('tool-title', 'echo safe', `curl --proxy-user person:${privateText} example.com`),
    questionRequest('generic-secret', [{ question: `Allow tool: hwpx_edit\ncurl -u person:${privateText} example.com`,
      header: 'Response', options: options('Approve', 'Deny'), multiSelect: false }], select),
    questionRequest('secret-option', [{ question: '연결할 주소', header: 'Response',
      options: options(`https://person:${privateText}@example.com`), multiSelect: false }], select),
  ]) {
    f.events.ask(request);
    const [card] = (await f.request('state')).permissions;
    assert.ok(!JSON.stringify(card).includes(privateText));
    assert.equal(card.questions, undefined);
    assert.deepEqual(card.choices, [{ id: '__deny', label: '거부' }]);
    await f.mutate('permission', { requestId: card.id, choice: '__deny' });
    assert.deepEqual(f.calls.at(-1)[3], { behavior: 'deny' });
  }
  f.events.ask(shell('ordinary-shell', 'printf "safe"'));
  const [safe] = (await f.request('state')).permissions;
  assert.equal(safe.detail, 'printf "safe"');
  assert.deepEqual(safe.choices.map(({ id }) => id), ['deny', 'approve']);
});

test('secret prompts are denied-only and unanswered permission writes cannot be replayed', async () => {
  const f = await running({ permission: async () => { throw new Error(privateText); } });
  f.events.ask(questionRequest('auth', [{ header: 'Response', question: `Enter API key: ${privateText}`,
    options: options(privateText), allowOther: true }], { extensionUiMethod: 'input' }));
  const state = await f.request('state');
  assert.ok(!JSON.stringify(state).includes(privateText));
  assert.equal(state.permissions[0].questions, undefined);
  await assert.rejects(f.mutate('permission', { requestId: 'auth', answers: { q0: { text: privateText } } }));
  await assert.rejects(f.mutate('permission', { requestId: 'auth', choice: '__deny' }), /처리 여부를 확인할 수 없습니다/u);
  await assert.rejects(f.mutate('permission', { requestId: 'auth', choice: '__deny' }));
  assert.deepEqual(f.calls.filter(([name]) => name === 'permission'), [['permission', f.id(), 'auth', { behavior: 'deny' }]]);
  assert.ok(!JSON.stringify(await f.request('state')).includes(privateText));
});

test('loss or replacement freezes the last public projection with no action or reconnect', async () => {
  for (const drop of [f => f.events.disconnect(), f => f.events.emit({ type: 'replacement', epoch: 'epoch-2' })]) {
    const f = await running();
    f.events.add({ type: 'assistant_message', text: '확인 중' });
    f.events.ask(toolRequest('obsolete'));
    drop(f);
    f.events.emit({ type: 'turn_completed', turnId: 'turn-1' });
    const state = await f.request('state');
    assert.equal(state.phase, 'error');
    assert.ok(state.error);
    assert.deepEqual(state.messages, [{ role: 'assistant', text: '확인 중' }]);
    assert.deepEqual(state.permissions, []);
    await assert.rejects(f.mutate('permission', { requestId: 'obsolete', choice: 'approve' }));
    await assert.rejects(f.request('connect'));
  }
});

test('JSONL returns only correlated public replies; offline state does not load the SDK', async () => {
  const f = fixture();
  let loads = 0;
  let data = '';
  const input = Readable.from([
    '{"id":1,"method":"state","params":{}}\n',
    '{"id":2,"method":"send","params":{}}\n',
    '{"id":3,"method":"connect","params":{}}\n',
    '{"id":4,"method":"send","params":{}}\n',
    '{"id":5,"method":"state","params":{}}\n',
  ]);
  const output = new Writable({ write(chunk, _encoding, done) { data += chunk.toString(); done(); } });
  await serveJsonl(input, output, async () => { loads += 1; return f; });
  const lines = data.trimEnd().split('\n').map(JSON.parse);
  assert.deepEqual(lines.map(({ id }) => id), [1, 2, 3, 4, 5]);
  assert.equal(lines[0].result.phase, 'offline');
  assert.equal(lines[0].result.sessionId, '');
  assert.equal(lines[0].result.chatRevision, '');
  assert.equal(typeof lines[1].error, 'string');
  assert.equal(lines[2].result.phase, 'ready');
  assert.ok(lines[2].result.sessionId);
  assert.ok(lines[2].result.chatRevision);
  assert.match(lines[3].error, /대화 상태가 바뀌었습니다/u);
  assert.deepEqual(lines[4].result, lines[2].result);
  assert.equal(loads, 1);
  assert.deepEqual(f.calls.slice(-2), [['close'], ['dispose']]);
});
