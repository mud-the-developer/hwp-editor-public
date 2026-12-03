import { randomUUID } from 'node:crypto';
import { readFile } from 'node:fs/promises';
import { createRequire } from 'node:module';
import { isAbsolute, relative, resolve } from 'node:path';
import { createInterface } from 'node:readline';
import { pathToFileURL } from 'node:url';
import { hasInlineCredential } from './hwp_studio_hwpx_edit.mjs';

const VERSION = '0.18.2';
const PROVIDER = 'omp';
const MODE = 'ask';
const DENY = '__deny';
const MUTATIONS = new Set(['send', 'cancel', 'disconnect', 'permission']);
const HWPX_CONFIRM = 'HWP Studio · HWPX 편집 확인';
const HWPX_PREFIX = `${HWPX_CONFIRM}\n`;
const HWPX_APPLY = '이 변경 한 번 적용';
const HWPX_DENY = '거부';
const STALE_CHAT = '대화 상태가 바뀌었습니다. 최신 상태를 확인한 뒤 다시 시도하세요.';
const LOSS = 'Paseo 연결을 잃었습니다. 작업 결과를 확인할 수 없습니다.';
const SNAPSHOT_LOSS = 'OMP 상태를 확인할 수 없습니다. 같은 요청을 다시 보내지 마세요.';
const SEND_UNCERTAIN = '메시지 전송을 확인할 수 없습니다. 같은 요청을 다시 보내지 마세요.';
const STOP_UNCERTAIN = '중지 여부를 확인할 수 없습니다. OMP 종료 이벤트를 기다리는 중입니다.';
const PERMISSION_UNCERTAIN = '권한 응답 처리 여부를 확인할 수 없습니다. 다시 보내지 마세요.';
const AUTH_PROMPT = /\b(?:pass[ _-]?(?:word|code|phrase|wd)|tokens?|secrets?|credentials?|login|log[ -]in|sign[ -]?in|oauth|api[ _-]?key|bearer|one[ -]time[ -]code|verification[ -]code|otp)\b|비밀번호|로그인|인증\s*코드|인증\s*토큰|비밀\s*키/iu;
const HIDDEN_EDIT_TEXT = /[\p{Cc}\p{Cf}\p{Cs}\p{Zl}\p{Zp}\uFFFE\uFFFF]/u;

class PublicError extends Error {}
const requireState = (ok, message) => {
  if (!ok) throw new PublicError(message);
};
const record = (value) => value !== null && typeof value === 'object' && !Array.isArray(value);
const isText = (value, limit) => typeof value === 'string' && value.length > 0 && value.length <= limit;
const display = (value, limit) => typeof value === 'string'
  ? value.replace(/[\u0000-\u0008\u000b-\u001f\u007f-\u009f\u202a-\u202e\u2066-\u2069]/gu, '').slice(0, limit)
  : '';

function sensitive(value, prompt = true) {
  if (typeof value !== 'string') return false;
  const text = value.replace(/[\p{Cf}\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f-\u009f]/gu, '');
  return (prompt && AUTH_PROMPT.test(text)) || hasInlineCredential(text);
}

function selectResponse(header, value) {
  return { behavior: 'allow', updatedInput: { answers: { [header]: value } } };
}

function denyOnly(title, detail) {
  return { title, detail, choices: [{ id: DENY, label: '거부' }],
    respond: new Map([[DENY, { behavior: 'deny' }]]), fields: [] };
}

function isHwpxConfirmation(title, questions) {
  const hasTitle = (text) => typeof text === 'string' &&
    text.replace(/[\p{Cf}\p{Cc}]/gu, '').trimStart().startsWith(HWPX_CONFIRM);
  return hasTitle(title) || questions.some((question) => hasTitle(question?.question) ||
    (Array.isArray(question?.options) && question.options.some(option => option?.label === HWPX_APPLY)));
}

function hwpxPermissionView(request, questions) {
  const { title, metadata } = request;
  const hidden = () => denyOnly(HWPX_CONFIRM, '정확한 편집 대상과 내용을 안전하게 확인할 수 없습니다.');
  const question = questions[0];
  // Paseo 0.18.2 maps OMP ui.select to one Response field with plain option labels.
  if (request.kind !== 'question' || request.name !== 'OMP select' || metadata?.extensionUiMethod !== 'select' ||
      metadata.answerHeader !== 'Response' || metadata.ompAsk || typeof title !== 'string' ||
      !title.startsWith(HWPX_PREFIX) || title.length > 3500 || questions.length !== 1 ||
      question?.question !== title || question.header !== 'Response' || question.multiSelect !== false ||
      question.allowOther || question.allowEmpty || !Array.isArray(question.options) || question.options.length !== 2 ||
      ![HWPX_APPLY, HWPX_DENY].every((label, index) =>
        question.options[index]?.label === label && Object.keys(question.options[index]).length === 1)) return hidden();

  const json = title.slice(HWPX_PREFIX.length);
  let target;
  try { target = JSON.parse(json); } catch { return hidden(); }
  const keys = ['file', 'output', 'find', 'replace'];
  if (!record(target) || Object.keys(target).length !== keys.length ||
      !keys.every(key => Object.hasOwn(target, key) && typeof target[key] === 'string' &&
        !HIDDEN_EDIT_TEXT.test(target[key]) && !sensitive(target[key], false))) return hidden();
  // Four key strings and four value strings. JSON.parse alone accepts duplicate keys.
  if (json.match(/"(?:[^"\\]|\\.)*"/gu)?.length !== 2 * keys.length) return hidden();
  const { file, output, find, replace } = target;
  if (![file, output].every(path => isText(path, 512) && path === path.trim()) ||
      !/\.hwpx?$/iu.test(file) || !/\.hwpx$/iu.test(output) || file === output ||
      find === replace || find.length > 2000 || replace.length > 2000) return hidden();

  const quoted = (text) => text === '' ? '"" (빈 문자열)' : JSON.stringify(text);
  const detail = `원본 파일: ${quoted(file)}\n저장 경로: ${quoted(output)}\n변경 전: ${quoted(find)}\n변경 후: ${quoted(replace)}`;
  return { title: HWPX_CONFIRM, detail,
    choices: [{ id: 'q0:approve', label: HWPX_APPLY }, { id: 'q0:deny', label: HWPX_DENY }],
    respond: new Map([['q0:approve', selectResponse('Response', HWPX_APPLY)],
      ['q0:deny', selectResponse('Response', HWPX_DENY)]]), fields: [] };
}

// OMP 19.2.1's select mapper: "Approve Once" when cached grants exist;
// otherwise "Approve", even if a separately named session grant is offered.
function onceLabel(labels) {
  if (!labels.includes('Deny')) return null;
  if (labels.includes('Approve Once')) return 'Approve Once';
  return labels.includes('Approve') && labels.every(label =>
    label === 'Approve' || label === 'Deny' || /^Approve .+ for this session$/u.test(label)) ? 'Approve' : null;
}

function permissionView(request) {
  const questions = Array.isArray(request.input?.questions) ? request.input.questions : [];
  if (isHwpxConfirmation(request.title, questions)) return hwpxPermissionView(request, questions);

  const descriptor = request.detail;
  const subject = descriptor?.type === 'shell' ? descriptor.command
    : ['edit', 'write'].includes(descriptor?.type) ? descriptor.filePath : '';
  if ([request.title, request.name, request.description, subject].some(text => sensitive(text)) ||
      questions.some(question => [question?.question, question?.header, question?.placeholder,
        question?.dismissLabel].some(text => sensitive(text)) ||
        (Array.isArray(question?.options) && question.options.some(option =>
          sensitive(option?.label) || sensitive(option?.description))))) {
    return denyOnly('OMP 인증 또는 비밀 정보 요청', '로그인이나 비밀 정보 입력은 OMP에서 직접 하세요.');
  }

  let title = display(request.title, 280) || 'OMP 권한 요청';
  const choices = [];
  const deny = { id: DENY, label: '거부' };
  const respond = new Map();
  const offer = (id, label, response) => {
    if (!isText(id, 200) || id === DENY || !label || respond.has(id)) return;
    choices.push({ id, label });
    respond.set(id, response);
  };
  let detail = '';
  const actions = Array.isArray(request.actions) ? request.actions : [];
  const denyAction = actions.find((action) => action?.behavior === 'deny' && isText(action.id, 200));
  if (denyAction) offer(denyAction.id, '거부', { behavior: 'deny', selectedActionId: denyAction.id });
  if (request.kind === 'tool' && request.metadata?.toolApproval === 'omp_rpc_ui_tool_approval') {
    // In 0.18.2 "approve" maps to approveValue; "approve-option-*" maps to a remembered grant.
    detail = display(subject, 1600);
    const allow = actions.find((action) => action?.id === 'approve' && action.behavior === 'allow');
    if (allow && detail && detail === subject && allow.label === request.metadata.approveValue &&
        allow.label === onceLabel(actions.map(action => action?.label))) {
      offer(allow.id, '한 번 허용', { behavior: 'allow', selectedActionId: allow.id });
    }
  } else if (request.kind === 'question') {
    const extension = request.metadata?.extensionUiMethod;
    const first = questions[0]?.question;
    const approval = extension === 'select' && questions.length === 1 &&
      typeof first === 'string' && first.trimStart().startsWith('Allow tool:');
    if (approval) {
      // OMP approvals for an unrecognized tool fall through to the generic select mapper.
      // The native fallback still uses an exact option label as the RPC value.
      const question = questions[0];
      const options = Array.isArray(question.options) ? question.options.map(option => option?.label) : [];
      const once = onceLabel(options);
      const titleLine = first.split(/\r?\n/u, 1)[0].trim();
      title = display(titleLine, 280);
      const preview = title === 'Allow tool: hwpx_edit';
      detail = preview ? '편집할 파일과 문구를 확인합니다. 변경 적용은 다음 확인에서 별도로 승인해야 합니다.'
        : 'OMP가 이 도구 호출의 세부 인자를 제공하지 않았습니다. 의도한 작업인지 불명확하면 거부하세요.';
      if (once && title === titleLine && /^Allow tool: [\w.:-]+$/u.test(title) && isText(question.header, 200)) {
        offer('q0:approve', preview ? '편집 내용 확인' : '한 번 허용', selectResponse(question.header, once));
      }
      if (options.includes('Deny') && isText(question.header, 200)) {
        offer('q0:deny', '거부', selectResponse(question.header, 'Deny'));
      }
    } else if (questions.length) {
      if (questions.length <= 8 && (request.metadata?.ompAsk ||
          ['form', 'select', 'input', 'editor', 'confirm'].includes(extension))) {
        const headers = new Set();
        const fields = questions.map((question, index) => {
          const header = question?.header;
          const body = display(question?.question, 1600);
          if (!isText(header, 200) || headers.has(header) || !body || !Array.isArray(question.options) ||
              question.options.length > 24) return null;
          headers.add(header);
          const options = question.options.map((option, optionIndex) => {
            const value = display(option?.label, 240);
            if (!value || value !== option.label) return null;
            const description = display(option.description, 160);
            return { id: `o${optionIndex}`, label: description ? `${value} — ${description}` : value, value };
          });
          if (options.some((option) => !option) || new Set(options.map(({ value }) => value)).size !== options.length) return null;
          return { key: `q${index}`, header, title: body, options, multiple: question.multiSelect === true,
            freeText: question.allowOther === true || !options.length, allowEmpty: question.allowEmpty === true };
        });
        if (fields.length && fields.every(Boolean)) {
          choices.push(deny);
          respond.set(DENY, { behavior: 'deny' });
          return { title, detail: '', choices, respond, fields };
        }
      }
      detail = '이 화면에서 안전하게 표시할 수 없는 OMP 질문입니다.';
    }
  }
  if (!choices.some(({ id }) => respond.get(id).behavior === 'deny') &&
      !choices.some(({ id }) => id === 'q0:deny')) {
    choices.push(deny);
    respond.set(DENY, { behavior: 'deny' });
  }
  return { title, detail, choices, respond, fields: [] };
}

function renderPermission(id, { title, detail, choices, fields }) {
  const questions = fields.map(({ key, title: questionTitle, options, multiple, freeText }) =>
    ({ key, title: questionTitle, options: options.map(({ id: choiceId, label }) => ({ id: choiceId, label })),
      multiple, freeText }));
  return { id, title, detail, choices, ...(questions.length ? { questions } : {}) };
}

function nativeAnswers(fields, answers) {
  const invalid = 'OMP가 제시한 질문과 선택지에 맞게 응답하세요.';
  requireState(fields.length && record(answers) && Object.keys(answers).length === fields.length, invalid);
  const entries = fields.map((field) => {
    const input = answers[field.key];
    requireState(Object.hasOwn(answers, field.key) &&
      (field.multiple ? Array.isArray(input) && input.length <= field.options.length + 1
        : typeof input === 'string' || record(input)), invalid);
    const selected = [];
    let custom = '';
    const values = field.multiple ? input : input === '' ? [] : [input];
    for (const [index, value] of values.entries()) {
      const option = field.options.find(({ id }) => id === value);
      if (option) {
        requireState(!selected.includes(option.value), invalid);
        selected.push(option.value);
      } else {
        requireState(field.freeText && index === values.length - 1 && record(value) &&
          Object.keys(value).length === 1 && Object.hasOwn(value, 'text') && typeof value.text === 'string' &&
          value.text.length <= 1024 && (value.text.trim() || (field.allowEmpty && value.text === '')) &&
          !field.options.some((item) => item.value === value.text), invalid);
        custom = value.text;
      }
    }
    requireState(field.allowEmpty || selected.length || custom, invalid);
    const answer = [...selected, ...(custom ? [custom] : [])].join(', ');
    if (field.multiple) {
      requireState(answer === answer.trim(), invalid);
      // OMP 0.18.2 reads the longest remaining option-label prefix of a comma-joined
      // answer. Reject a serialization that OMP would interpret as a different selection.
      const labels = field.options.map(({ value }) => value).sort((a, b) => b.length - a.length);
      const seen = new Set();
      let rest = answer;
      for (const label of selected) {
        requireState(matchAnswer(rest, labels, seen) === label, invalid);
        seen.add(label);
        rest = rest === label ? '' : rest.slice(label.length + 2);
      }
      requireState(rest === custom && !matchAnswer(rest, labels, seen), invalid);
    }
    return [field.header, answer];
  });
  return { behavior: 'allow', updatedInput: { answers: Object.fromEntries(entries) } };
}

function matchAnswer(text, labels, seen) {
  return labels.find((label) => !seen.has(label) && (text === label || text.startsWith(`${label}, `)));
}

const TOOL_STATUS = new Map([
  ['running', '실행 중'], ['completed', '완료'], ['failed', '실패'], ['canceled', '중단'],
]);

export function createBridge({ cwd, client, api }) {
  let started = false;
  let closed = false;
  let online = false;
  let sessionId = '';
  let chatRevision = '';
  let revisionNumber = 0;
  let idleMutation = false;
  let fatal = '';
  let warning = '';
  let models = [];
  let model = '';
  let agent;
  let unwatch;
  let turn;
  let epoch;
  let lastSeq = -1;
  let messageChars = 0;
  const messages = [];
  const permissions = new Map();
  const settledPermissions = new Set();

  function append(role, text, meta = {}, previous = null) {
    if (!text) return;
    const row = { role, text, ...meta };
    if (previous) {
      messageChars -= previous.text.length;
      messages[messages.indexOf(previous)] = row;
    } else {
      messages.push(row);
    }
    messageChars += text.length;
    while (messages.length > 80 || messageChars > 48000) messageChars -= messages.shift().text.length;
  }

  function reviseChat() {
    chatRevision = `${sessionId}:${++revisionNumber}`;
    return chatRevision;
  }

  function requireRevision(revision) {
    requireState(online && !closed && !fatal, fatal || 'Paseo가 연결되어 있지 않습니다.');
    requireState(revision === chatRevision, STALE_CHAT);
  }

  function bindTurn(id) {
    if (!turn.id) {
      turn.id = id;
      reviseChat();
    }
    if (turn.uncertain) {
      turn.uncertain = false;
      warning = '';
    }
  }

  function lose(message) {
    fatal ||= message;
    permissions.clear();
  }

  function state() {
    const cards = fatal || turn?.stopping ? [] : [...permissions].flatMap(([id, pending]) =>
      pending.submitted ? [] : [renderPermission(id, pending)]);
    const phase = fatal ? 'error' : !online ? 'offline' : turn?.stopping ? 'stopping'
      : cards.length ? 'permission' : turn?.uncertain ? 'error' : turn ? 'running' : agent ? 'idle' : 'ready';
    return { connected: online, phase, sessionId: phase === 'offline' ? '' : sessionId,
      chatRevision: phase === 'offline' ? '' : chatRevision, models: [...models], model,
      messages: messages.map(({ role, text }) => ({ role, text })), permissions: cards, error: fatal || warning };
  }

  function observe({ agentId, event, seq, epoch: incomingEpoch }) {
    if (agentId !== agent?.id || fatal || closed) return;
    if (['replacement', 'subscription_restored', 'error'].includes(event.type)) {
      lose(SNAPSHOT_LOSS);
      return;
    }
    if (event.provider !== PROVIDER) return;
    if (incomingEpoch !== undefined) {
      if (epoch !== undefined && epoch !== incomingEpoch) {
        lose(SNAPSHOT_LOSS);
        return;
      }
      epoch = incomingEpoch;
    }
    if (Number.isSafeInteger(seq)) {
      if (seq <= lastSeq) return;
      lastSeq = seq;
    }
    const turnId = event.turnId;
    switch (event.type) {
      case 'timeline': {
        const item = event.item;
        if (item.type === 'user_message' || item.type === 'assistant_message') {
          if (item.type === 'user_message' && turn?.messageId && turn.messageId === item.clientMessageId &&
              isText(turnId, 200) && (!turn.id || turn.id === turnId)) {
            bindTurn(turnId);
          }
          const chunk = display(item.text, 16000);
          const last = messages.at(-1);
          const continues = item.type === 'assistant_message' && last?.role === 'assistant' &&
            last.turnId === turnId && Number.isSafeInteger(seq) && last.seq + 1 === seq &&
            (item.messageId === undefined || last.messageId === item.messageId) && last.text.length + chunk.length <= 24000;
          if (continues) append('assistant', last.text + chunk, { turnId, seq, messageId: last.messageId }, last);
          else append(item.type === 'user_message' ? 'user' : 'assistant', chunk, { turnId, seq, messageId: item.messageId });
        } else if (item.type === 'tool_call' && TOOL_STATUS.has(item.status)) {
          const previous = isText(item.callId, 200) ? messages.findLast(row =>
            row.role === 'tool' && row.callId === item.callId && row.turnId === turnId) : null;
          append('tool', `${display(item.name, 100) || 'OMP 도구'}: ${TOOL_STATUS.get(item.status)}`,
            { turnId, callId: item.callId }, previous);
        } else if (item.type === 'error') {
          append('error', 'OMP 실행 중 오류가 발생했습니다.');
        } else if (item.type === 'notification') {
          append('tool', item.level === 'info' ? 'OMP 알림' : 'OMP 경고 알림');
        }
        break;
      }
      case 'turn_started':
        if (!isText(turnId, 200)) break;
        turn ??= {};
        if (turn.id && turn.id !== turnId) {
          lose(SNAPSHOT_LOSS);
          break;
        }
        bindTurn(turnId);
        break;
      case 'turn_completed':
      case 'turn_canceled':
      case 'turn_failed':
        if (!turn || !turn.id || turn.id !== turnId) break;
        turn = undefined;
        reviseChat();
        permissions.clear();
        settledPermissions.clear();
        warning = event.type === 'turn_failed' ? 'OMP 작업이 실패했습니다.' : '';
        if (event.type === 'turn_canceled') append('tool', 'OMP 작업 중단됨');
        if (warning) append('error', warning);
        break;
      case 'permission_requested':
        if (turn?.id && (!turnId || turnId === turn.id) && event.request?.provider === PROVIDER &&
            isText(event.request.id, 200) && !permissions.has(event.request.id) && !settledPermissions.has(event.request.id)) {
          if (permissions.size >= 8) {
            lose('OMP 권한 요청이 너무 많아 확인할 수 없습니다.');
          } else {
            permissions.set(event.request.id, permissionView(event.request));
          }
        }
        break;
      case 'permission_resolved':
        if (turn?.id && (!turnId || turnId === turn.id)) settlePermission(event.requestId);
        break;
      case 'mode_changed':
        if (event.currentModeId !== MODE) lose('OMP 실행 모드가 요청한 ask와 다릅니다.');
        break;
      case 'model_changed':
        if (event.runtimeInfo?.model && event.runtimeInfo.model !== model) {
          lose('OMP에서 선택한 모델과 다른 모델을 보고했습니다.');
        }
        break;
    }
  }

  function settlePermission(id) {
    if (permissions.delete(id)) {
      // The provider may report resolution through both the timeline and the RPC reply.
      // A duplicate request cannot reopen a card in the same turn.
      settledPermissions.add(id);
      if (settledPermissions.size > 256) lose('OMP 권한 기록이 너무 많아 상태를 확인할 수 없습니다.');
    }
  }

  async function requireIdleSnapshot() {
    let snapshot;
    try {
      snapshot = (await agent.refresh())?.agent;
      if (snapshot?.id !== agent.id || snapshot.provider !== PROVIDER ||
          typeof snapshot.cwd !== 'string' || relative(cwd, snapshot.cwd) ||
          snapshot.currentModeId !== MODE || snapshot.model !== model || snapshot.providerUnavailable || snapshot.archivedAt) {
        lose('생성한 OMP 세션의 작업 폴더, ask 모드 또는 모델을 확인할 수 없습니다.');
      }
    } catch {
      lose(SNAPSHOT_LOSS);
    }
    requireState(!fatal, fatal);
    requireState(!turn && !snapshot.activeTurn && !snapshot.pendingPermissions.length &&
      ['idle', 'error'].includes(snapshot.status), 'OMP 작업이 아직 끝나지 않았습니다.');
    return snapshot;
  }

  async function close() {
    if (closed) return;
    closed = true;
    unwatch?.();
    online = false;
    // The Python parent owns the daemon. No archive, cancel, or daemon stop RPC on close.
    const disconnected = await client.close().then(() => true, () => false);
    await api.dispose().catch(() => {});
    return disconnected;
  }

  async function request(method, params) {
    requireState(record(params), '잘못된 Paseo 요청입니다.');
    if (method === 'state') return state();
    if (method === 'connect') {
      requireState(!started && !closed, fatal || 'Paseo 연결이 이미 초기화되었습니다.');
      started = true;
      sessionId = randomUUID();
      reviseChat();
      try {
        await client.connect();
        online = true;
        unwatch = client.subscribeConnectionStatus(({ status }) => {
          if (online && status !== 'connected') {
            online = false;
            lose(LOSS);
          }
        });
        const catalog = await api.providers.listModels(PROVIDER, { cwd });
        if (catalog.provider !== PROVIDER || catalog.error || !Array.isArray(catalog.models)) throw new Error();
        models = [...new Set(catalog.models.filter(({ provider, id, isSelectable }) =>
          provider === PROVIDER && isSelectable !== false && isText(id, 180) && display(id, 180) === id).map(({ id }) => id))].slice(0, 512);
        if (!models.length || !online) throw new Error();
      } catch {
        lose('Paseo에서 사용할 OMP 모델을 불러올 수 없습니다. OMP 설치 및 로그인을 확인하세요.');
        await close();
        throw new PublicError(fatal);
      }
      return state();
    }
    requireState(MUTATIONS.has(method), '지원하지 않는 Paseo 요청입니다.');
    const observedRevision = Object.hasOwn(params, 'chatRevision') ? params.chatRevision : undefined;
    requireRevision(observedRevision);
    if (method === 'send') {
      const { text, model: selected } = params;
      requireState(isText(text, 8000) && text.trim(), '메시지는 1~8000자로 입력하세요.');
      requireState(!idleMutation && !turn && !permissions.size, 'OMP 작업이 아직 끝나지 않았습니다.');
      requireState(models.includes(selected) && (!model || model === selected), '이 세션에서 사용할 수 없는 OMP 모델입니다.');
      idleMutation = true;
      const revision = reviseChat();
      try {
        if (!agent) {
          model = selected;
          const agentId = randomUUID();
          try {
            const created = await api.agents.create({ agentId, cwd, title: 'HWPReview 문서 대화',
              config: { provider: `${PROVIDER}/${model}`, modeId: MODE } });
            requireRevision(revision);
            if (created.id !== agentId) throw new Error();
            agent = created;
            await agent.timeline.subscribe(observe).ready;
          } catch {
            lose('새 OMP 세션 또는 이벤트 구독을 확인할 수 없습니다. 자동으로 다시 생성하지 않습니다.');
            throw new PublicError(fatal);
          }
        }
        requireRevision(revision);
        await requireIdleSnapshot();
        requireRevision(revision);
        warning = '';
        const submission = { messageId: randomUUID() };
        turn = submission;
        try {
          await agent.send(text, { messageId: submission.messageId, sessionMode: MODE, activeTurnBehavior: 'queue' });
        } catch {
          if (turn === submission && !turn.id) {
            turn.uncertain = true;
            warning = SEND_UNCERTAIN;
          }
          throw new PublicError(SEND_UNCERTAIN);
        }
        requireState(!fatal, fatal);
      } finally {
        idleMutation = false;
      }
    } else if (method === 'cancel') {
      requireState(turn?.id && !turn.stopping && !turn.uncertain, '중지할 OMP 작업을 확인할 수 없습니다.');
      const stopping = turn;
      stopping.stopping = true;
      try {
        await client.cancelAgent(agent.id);
      } catch {
        if (turn === stopping) warning = STOP_UNCERTAIN;
        throw new PublicError(STOP_UNCERTAIN);
      }
      // cancel_agent_response may also report success when there was nothing to stop.
      // Only the bound turn's terminal event may change stopping to idle.
      requireState(!fatal, fatal);
    } else if (method === 'permission') {
      const { requestId, choice, answers } = params;
      const pending = permissions.get(requestId);
      requireState(turn && !turn.stopping && pending && !pending.submitted, '이미 끝났거나 확인할 수 없는 권한 요청입니다.');
      requireState((choice !== undefined) !== (answers !== undefined), '권한 선택 또는 질문 응답을 하나만 제출하세요.');
      const response = answers === undefined ? pending.respond.get(choice) : nativeAnswers(pending.fields, answers);
      requireState(response, 'OMP가 제시한 선택지가 아닙니다.');
      pending.submitted = true;
      try {
        // The high-level response method is fire-and-forget in this SDK; this waits for
        // the matching daemon outcome, without resending after rejection or timeout.
        await client.respondToPermissionAndWait(agent.id, requestId, response, 8000);
      } catch {
        if (permissions.get(requestId) === pending) warning = PERMISSION_UNCERTAIN;
        throw new PublicError(PERMISSION_UNCERTAIN);
      }
      if (permissions.get(requestId) === pending) settlePermission(requestId);
      requireState(!fatal, fatal);
    } else if (method === 'disconnect') {
      requireState(!idleMutation && !turn && !permissions.size,
        '작업이 진행 중이거나 결과가 확인되지 않아 연결을 끊을 수 없습니다.');
      idleMutation = true;
      try {
        if (agent) {
          const snapshot = await requireIdleSnapshot();
          requireRevision(observedRevision);
          const background = snapshot.backgroundWork;
          requireState(!(background?.runningCount ?? background?.count), 'OMP 백그라운드 작업이 아직 실행 중입니다.');
        }
        if (!await close()) {
          lose('Paseo 연결 종료를 확인할 수 없습니다.');
          throw new PublicError(fatal);
        }
        models = [];
        model = '';
        messages.length = 0;
        warning = '';
        sessionId = '';
        chatRevision = '';
      } finally {
        idleMutation = false;
      }
    }
    return state();
  }

  return { request, close };
}

async function loadBridge(packageJson, endpoint, cwd) {
  const password = process.env.HWP_GUI_PASEO_PASSWORD;
  delete process.env.HWP_GUI_PASEO_PASSWORD;
  requireState(password, 'Paseo 로컬 연결의 인증 값이 없습니다.');
  requireState(packageJson && isAbsolute(packageJson) && cwd && isAbsolute(cwd) &&
    endpoint && (/^unix:\/\/\//u.test(endpoint) || /^(?:pipe:\/\/)?\\\\\.\\pipe\\/u.test(endpoint)) &&
    !endpoint.includes('#connect='), 'Paseo 연결 경로가 잘못되었습니다.');
  const manifest = JSON.parse(await readFile(packageJson, 'utf8'));
  requireState(manifest.name === '@getpaseo/cli' && manifest.version === VERSION, `Paseo CLI ${VERSION}가 필요합니다.`);
  const sdk = createRequire(packageJson);
  const clientModule = pathToFileURL(sdk.resolve('@getpaseo/client'));
  const sdkManifest = JSON.parse(await readFile(new URL('../package.json', clientModule), 'utf8'));
  requireState(sdkManifest.name === '@getpaseo/client' && sdkManifest.version === VERSION, `Paseo SDK ${VERSION}가 필요합니다.`);
  const [{ createHostClient }, { createPaseoApi }] = await Promise.all([
    import(pathToFileURL(sdk.resolve('@getpaseo/client/node')).href),
    import(clientModule.href),
  ]);
  const silent = () => {};
  const client = createHostClient(endpoint, { password, clientId: randomUUID(), clientType: 'cli',
    sessionPermissions: ['daemon.read', 'workspace.read', 'workspace.write'],
    reconnect: { enabled: false }, logger: { debug: silent, info: silent, warn: silent, error: silent } });
  return createBridge({ cwd, client, api: createPaseoApi(client) });
}

export async function serveJsonl(input, output, load) {
  const lines = createInterface({ input, crlfDelay: Infinity, terminal: false });
  let bridge;
  try {
    for await (const line of lines) {
      let id = null;
      let reply;
      try {
        requireState(Buffer.byteLength(line) <= 128 * 1024, 'Paseo 요청이 너무 큽니다.');
        const envelope = JSON.parse(line);
        requireState(Number.isSafeInteger(envelope?.id), '잘못된 Paseo 요청 번호입니다.');
        id = envelope.id;
        requireState(record(envelope.params), '잘못된 Paseo 요청입니다.');
        // A state request (or malformed input) must not start the SDK or daemon.
        if (!bridge && envelope.method === 'state') {
          reply = { id, result: { connected: false, phase: 'offline', sessionId: '', chatRevision: '',
            models: [], model: '', messages: [], permissions: [], error: '' } };
        } else {
          requireState(bridge || envelope.method === 'connect', 'Paseo가 연결되어 있지 않습니다.');
          bridge ??= await load();
          reply = { id, result: await bridge.request(envelope.method, envelope.params) };
        }
      } catch (error) {
        reply = { id, error: error instanceof PublicError ? error.message : 'Paseo 요청을 처리할 수 없습니다.' };
      }
      await new Promise((done, fail) => output.write(`${JSON.stringify(reply)}\n`, (error) => error ? fail(error) : done()));
    }
  } finally {
    await bridge?.close();
  }
}

if (process.argv[1] && pathToFileURL(resolve(process.argv[1])).href === import.meta.url) {
  try {
    await serveJsonl(process.stdin, process.stdout, () => loadBridge(...process.argv.slice(2)));
  } catch {
    process.exitCode = 1;
  }
}
