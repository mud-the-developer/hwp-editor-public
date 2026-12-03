const phases = {
  offline: "연결 안 됨", ready: "연결됨", running: "응답 중", idle: "대기 중",
  permission: "응답 요청", stopping: "중지 중", error: "오류"
};
const roles = { user: "나", assistant: "OMP", tool: "도구", error: "오류" };
const empty = { connected: false, phase: "offline", sessionId: "", chatRevision: "", models: [], model: "", messages: [], permissions: [], error: "" };
const maximumDraft = 8000;
const draftHint = "발췌와 초안은 전송 버튼을 누르기 전까지 이 화면에만 표시됩니다.";
const byId = id => document.getElementById(id);
const node = (tag, className, text) => {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (text !== undefined) element.textContent = text;
  return element;
};

function labeledChoices(value) {
  return Array.isArray(value) && value.every(choice => typeof choice?.id === "string" && typeof choice.label === "string");
}

function permission(value) {
  return typeof value?.id === "string" && typeof value.title === "string" && typeof value.detail === "string" &&
    labeledChoices(value.choices) && (value.questions === undefined ||
      (Array.isArray(value.questions) && value.questions.every(question =>
        typeof question?.key === "string" && typeof question.title === "string" &&
        typeof question.multiple === "boolean" && typeof question.freeText === "boolean" && labeledChoices(question.options))));
}

function verifyState(value) {
  if (typeof value?.connected !== "boolean" || !Object.hasOwn(phases, value.phase) ||
      typeof value.sessionId !== "string" || typeof value.chatRevision !== "string" ||
      (value.connected && (!value.sessionId || !value.chatRevision)) ||
      !Array.isArray(value.models) || !value.models.every(model => typeof model === "string") ||
      typeof value.model !== "string" || typeof value.error !== "string" ||
      !Array.isArray(value.messages) || !Array.isArray(value.permissions) || !value.permissions.every(permission)) {
    throw new Error("OMP에서 확인할 수 있는 상태를 받지 못했습니다.");
  }
  return value;
}

export function createConversation(api, getContext, onChange) {
  const status = byId("agent-status");
  const connect = byId("agent-connect");
  const disconnect = byId("agent-disconnect");
  const check = byId("agent-check");
  const stop = byId("agent-stop");
  const send = byId("agent-send");
  const consent = byId("agent-consent");
  const model = byId("agent-model");
  const form = byId("composer");
  const draft = byId("draft");
  const draftNote = byId("draft-note");
  const transcript = byId("transcript");
  const messages = byId("messages");
  const permissions = byId("permissions");
  draft.maxLength = maximumDraft;
  let snapshot = empty;
  let pending = "";
  let error = "";
  let uncertain = false;
  let version = 0;
  let pollTimer;
  let pollRequest = null;
  let composing = false;
  let draftVersion = 0;
  let draftWorkspace = getContext().workspace;
  const drafts = new Map();
  let paintedMessages = [];
  let optionsKey = "";
  const prompts = new Map();

  const idle = () => snapshot.phase === "ready" || snapshot.phase === "idle";
  const stoppable = () => snapshot.phase === "running" || snapshot.phase === "permission";
  const canAct = () => getContext().ready && !getContext().switching && !pending && !uncertain;
  const canSend = () => canAct() && snapshot.connected && idle() && !snapshot.permissions.length &&
    (snapshot.model ? snapshot.model === model.value : snapshot.models.includes(model.value)) &&
    consent.checked && Boolean(draft.value.trim()) && draft.value.length <= maximumDraft;
  const text = (element, value) => { if (element.textContent !== value) element.textContent = value; };

  function paintMessages() {
    const next = snapshot.messages.filter(row => row && Object.hasOwn(roles, row.role) && typeof row.text === "string");
    const atBottom = transcript.scrollHeight - transcript.clientHeight - transcript.scrollTop < 36;
    let same = 0;
    while (same < paintedMessages.length && same < next.length &&
        paintedMessages[same].role === next[same].role && paintedMessages[same].text === next[same].text) same++;
    while (messages.children.length > Math.max(same, next.length)) messages.lastElementChild.remove();
    for (let index = same; index < next.length; index++) {
      const row = next[index];
      let item = messages.children[index];
      if (!item) {
        item = node("li", "message");
        item.append(node("p", "message-role"), node("p", "message-text"));
        messages.append(item);
      }
      item.dataset.role = row.role;
      text(item.firstElementChild, roles[row.role]);
      text(item.lastElementChild, row.text);
    }
    paintedMessages = next;
    byId("chat-empty").hidden = next.length > 0;
    text(byId("chat-empty-title"), snapshot.phase === "running" ? "OMP의 첫 응답을 기다리는 중" : "문서를 읽고, 질문을 남기세요");
    text(byId("chat-empty-hint"), snapshot.connected
      ? snapshot.model ? "확인한 초안을 보내면 대화를 시작할 수 있습니다." : "사용할 모델을 고른 뒤 초안을 확인하고 전송하세요."
      : "작업 폴더를 연 다음 OMP에 연결하세요. 본문에서 고른 발췌는 전송되지 않고 초안에만 들어갑니다.");
    if (atBottom) transcript.scrollTop = transcript.scrollHeight;
  }

  function makeQuestion(question, index) {
    const box = node("fieldset", "question");
    box.append(node("legend", "", question.title));
    const inputs = [];
    for (const option of question.options) {
      const label = node("label", "answer-option");
      const input = node("input");
      input.type = question.multiple ? "checkbox" : "radio";
      input.name = `question-${index}`;
      label.append(input, node("span", "", option.label));
      box.append(label);
      inputs.push({ input, id: option.id });
    }
    let custom;
    if (question.freeText) {
      const label = node("label", "answer-custom");
      custom = node("input");
      custom.type = "text";
      custom.maxLength = 1024;
      custom.autocomplete = "off";
      label.append(node("span", "", "직접 입력"), custom);
      box.append(label);
      if (!question.multiple) {
        custom.addEventListener("input", () => {
          if (custom.value) for (const { input } of inputs) input.checked = false;
        });
        box.addEventListener("change", event => {
          if (inputs.some(({ input }) => input === event.target && input.checked)) custom.value = "";
        });
      }
    }
    return {
      box,
      answer() {
        const selected = inputs.filter(({ input }) => input.checked).map(({ id }) => id);
        const free = custom?.value.trim();
        if (!question.multiple) return free ? { text: free } : selected[0] || "";
        if (free) selected.push({ text: free });
        return selected;
      }
    };
  }

  function respond(requestId, decision) {
    if (!canAct() || snapshot.phase !== "permission" || !prompts.has(requestId)) return;
    void action("permission", { requestId, ...decision });
  }

  function makePrompt(row) {
    const item = node("li");
    item.append(node("h3", "", row.title));
    if (row.detail) item.append(node("p", "permission-detail", row.detail));
    if (Array.isArray(row.questions) && row.questions.length) {
      const answers = node("form", "question-form");
      const fields = row.questions.map((question, index) => ({ key: question.key, ...makeQuestion(question, index) }));
      for (const { box } of fields) answers.append(box);
      const answerButton = node("button", "button primary", "선택한 응답 보내기");
      answerButton.type = "submit";
      answers.append(answerButton);
      answers.addEventListener("keydown", event => {
        if (event.key === "Enter" && event.target instanceof HTMLInputElement && !event.isComposing && event.keyCode !== 229) {
          event.preventDefault();
        }
      });
      answers.addEventListener("submit", event => {
        event.preventDefault();
        const values = Object.create(null);
        for (const field of fields) values[field.key] = field.answer();
        respond(row.id, { answers: values });
      });
      item.append(answers);
    }
    const choices = node("div", "permission-choices");
    for (const choice of row.choices) {
      const button = node("button", "button secondary", choice.label);
      button.type = "button";
      button.addEventListener("click", () => respond(row.id, { choice: choice.id }));
      choices.append(button);
    }
    if (choices.childElementCount) item.append(choices);
    return item;
  }

  function paintPermissions() {
    const next = snapshot.permissions.filter(row => row && typeof row.id === "string" &&
      typeof row.title === "string" && Array.isArray(row.choices));
    const ids = new Set(next.map(row => row.id));
    const focused = permissions.contains(document.activeElement) ? document.activeElement : null;
    for (const [id, prompt] of prompts) {
      if (!ids.has(id)) { prompt.item.remove(); prompts.delete(id); }
    }
    let position = permissions.firstElementChild;
    for (const row of next) {
      const fingerprint = JSON.stringify(row);
      let prompt = prompts.get(row.id);
      if (!prompt || prompt.fingerprint !== fingerprint) {
        const item = makePrompt(row);
        if (prompt) {
          if (position === prompt.item) position = position.nextElementSibling;
          prompt.item.replaceWith(item);
        }
        prompt = { item, fingerprint };
        prompts.set(row.id, prompt);
      }
      if (prompt.item !== position) permissions.insertBefore(prompt.item, position);
      position = prompt.item.nextElementSibling;
    }
    byId("permission-panel").hidden = !next.length;
    const enabled = canAct() && snapshot.phase === "permission";
    for (const button of permissions.querySelectorAll("button")) button.setAttribute("aria-disabled", String(!enabled));
    if (focused && !focused.isConnected) status.focus({ preventScroll: true });
  }

  function paintOptions() {
    const bound = snapshot.model;
    const values = bound ? [bound] : snapshot.models;
    const nextKey = JSON.stringify([bound, values]);
    if (nextKey !== optionsKey) {
      const previous = model.value;
      model.replaceChildren();
      if (!bound) {
        const placeholder = node("option", "", "모델 선택");
        placeholder.value = "";
        model.append(placeholder);
      }
      for (const name of values) {
        const option = node("option", "", name);
        option.value = name;
        model.append(option);
      }
      model.value = bound || (values.includes(previous) ? previous : "");
      optionsKey = nextKey;
    }
    byId("model-field").hidden = !snapshot.connected;
    model.disabled = !canAct() || !idle() || Boolean(bound) || !values.length;
    const hint = byId("model-hint");
    hint.hidden = !snapshot.connected;
    text(hint, bound ? "이 대화의 모델은 고정됩니다. 모델을 바꾸려면 연결을 끊고 새로 연결하세요."
      : values.length ? "첫 전송 전에 모델을 직접 고르세요." : "사용 가능한 OMP 모델이 없습니다. 연결 도움말을 확인하세요.");
  }

  function paintControls() {
    const { ready, workspace, switching } = getContext();
    const focused = document.activeElement;
    const busyNames = { connect: "연결 중…", state: "확인 중…", send: "전송 확인 중…", cancel: "중지 확인 중…",
      permission: "응답 확인 중…", disconnect: "연결 해제 중…" };
    text(status, pending ? busyNames[pending] : uncertain ? "상태 미확인" : phases[snapshot.phase]);
    status.dataset.kind = uncertain || snapshot.phase === "error" ? "error"
      : pending || ["permission", "running", "stopping"].includes(snapshot.phase) ? "warning" : snapshot.connected ? "live" : "";
    connect.hidden = snapshot.connected || uncertain;
    connect.disabled = !ready || !workspace || switching || Boolean(pending);
    disconnect.hidden = !snapshot.connected;
    disconnect.disabled = !canAct() || !idle() || Boolean(snapshot.permissions.length);
    check.hidden = !uncertain && snapshot.phase !== "error";
    check.disabled = !ready || Boolean(pending);
    stop.hidden = !stoppable() && snapshot.phase !== "stopping";
    stop.disabled = !canAct() || !stoppable();
    draft.disabled = !ready || !workspace || switching;
    consent.disabled = !canAct() || !snapshot.connected || !idle() || Boolean(snapshot.permissions.length);
    send.disabled = !canSend();
    const context = byId("agent-context");
    context.hidden = snapshot.connected;
    text(context, workspace ? "연결만으로는 모델에 질문을 보내지 않습니다." : "OMP는 선택한 작업 폴더에서만 연결할 수 있습니다.");
    const problem = byId("agent-error");
    const problemText = error || snapshot.error || (snapshot.phase === "error" ? "OMP가 오류 상태를 보고했습니다. 상태를 확인하세요." : "");
    problem.hidden = !problemText;
    problem.dataset.kind = "error";
    text(problem, problemText);
    if ([connect, disconnect, check, stop].includes(focused) && focused.hidden) status.focus({ preventScroll: true });
  }

  function paint() {
    paintOptions();
    paintMessages();
    paintPermissions();
    paintControls();
    onChange();
  }

  function schedulePoll() {
    clearTimeout(pollTimer);
    if (getContext().ready && !pending && !uncertain && snapshot.connected) {
      pollTimer = setTimeout(() => void poll(), 1200);
    }
  }

  function accept(value, passive = false) {
    const next = verifyState(value);
    if (passive && next.connected && next.sessionId !== snapshot.sessionId) {
      throw new Error("다른 창에서 대화를 새로 연결했습니다. 상태 확인을 누르고 대상을 확인하세요.");
    }
    if (next.chatRevision !== snapshot.chatRevision) consent.checked = false;
    snapshot = next;
    uncertain = false;
    error = "";
    if (!snapshot.connected) consent.checked = false;
  }

  async function poll() {
    if (pollRequest || pending || uncertain || !getContext().ready || !snapshot.connected) return;
    const observed = version;
    const request = api("agent.state", { workspace: getContext().workspace });
    pollRequest = request;
    try {
      const value = await request;
      if (observed !== version) return;
      accept(value, true);
    } catch (failure) {
      if (observed !== version) return;
      uncertain = true;
      error = `OMP 상태 확인 실패: ${failure.message} 마지막으로 확인한 기록을 표시합니다.`;
      consent.checked = false;
    } finally {
      if (pollRequest === request) pollRequest = null;
      if (observed === version) {
        paint();
        schedulePoll();
      }
    }
  }

  async function action(method, params) {
    const { ready, switching, workspace, revision } = getContext();
    if (!ready || switching || pending || (uncertain && method !== "state")) return false;
    const command = { workspace, ...params };
    if (method !== "connect" && method !== "state") command.chatRevision = snapshot.chatRevision;
    clearTimeout(pollTimer);
    const observed = ++version;
    pending = method;
    error = "";
    paint();
    try {
      // An older read may still be in flight; finish it before a new command.
      if (pollRequest) await pollRequest.catch(() => {});
      if (observed !== version || !getContext().ready) return false;
      const value = await api(`agent.${method}`, command, method === "connect" ? revision : undefined);
      if (observed !== version || !getContext().ready) return false;
      accept(value);
      return !snapshot.error && snapshot.phase !== "error";
    } catch (failure) {
      if (observed !== version) return false;
      uncertain = true;
      error = method === "send"
        ? `전송을 확인하지 못했습니다: ${failure.message} 초안은 그대로입니다. 상태와 대화 기록을 확인한 뒤 다시 결정하세요.`
        : failure.message;
      consent.checked = false;
      return false;
    } finally {
      if (observed === version) {
        pending = "";
        paint();
        schedulePoll();
      }
    }
  }

  connect.addEventListener("click", () => {
    if (canAct() && !connect.disabled && !snapshot.connected) void action("connect", {});
  });
  disconnect.addEventListener("click", () => {
    if (canAct() && !disconnect.disabled) void action("disconnect", {});
  });
  check.addEventListener("click", () => void action("state", {}));
  stop.addEventListener("click", () => {
    if (canAct() && stoppable()) void action("cancel", {});
  });
  model.addEventListener("change", () => {
    consent.checked = false;
    paintControls();
  });
  consent.addEventListener("change", paintControls);
  draft.addEventListener("input", () => {
    draftVersion++;
    consent.checked = false;
    text(draftNote, draftHint);
    paintControls();
  });
  draft.addEventListener("compositionstart", () => { composing = true; });
  draft.addEventListener("compositionend", () => { composing = false; });
  draft.addEventListener("keydown", event => {
    if (event.key !== "Enter" || !(event.ctrlKey || event.metaKey) || event.altKey || event.shiftKey ||
        event.isComposing || event.keyCode === 229 || composing || event.repeat) return;
    event.preventDefault();
    if (canSend()) form.requestSubmit(send);
  });
  form.addEventListener("submit", async event => {
    event.preventDefault();
    if (!canSend() || composing) return;
    const previousDraft = draftVersion;
    const params = { text: draft.value, model: model.value };
    consent.checked = false;
    if (await action("send", params) && previousDraft === draftVersion) {
      draft.value = "";
      draftVersion++;
      text(draftNote, draftHint);
      paintControls();
    }
  });

  function resetConversation() {
    version++;
    clearTimeout(pollTimer);
    pending = "";
    snapshot = empty;
    uncertain = false;
    error = "";
    consent.checked = false;
    draftVersion++;
    composing = false;
    text(draftNote, draftHint);
  }

  return {
    initialize() { void action("state", {}); },
    contextChanged() {
      const { workspace } = getContext();
      if (draftWorkspace === workspace) return paintControls();
      if (draft.value) drafts.set(draftWorkspace, draft.value);
      else drafts.delete(draftWorkspace);
      draftWorkspace = workspace;
      draft.value = drafts.get(workspace) || "";
      resetConversation();
      paint();
    },
    endSession() {
      resetConversation();
      drafts.clear();
      draft.value = "";
      paint();
    },
    workspaceBlocked() { return snapshot.connected || Boolean(pending && pending !== "state"); },
    appendPassage(binding, passage) {
      if (!binding.workspace || binding.workspace !== draftWorkspace || binding.workspace !== getContext().workspace) return;
      const versionLabel = binding.checkpoint === "original" ? " · 최초 원본" : binding.checkpoint ? " · 이전 저장본" : "";
      const context = `[${binding.path} · ${passage.page}쪽 · 구역 ${passage.sectionIndex + 1} · 문단 ${passage.paragraphIndex + 1}${versionLabel}]`;
      const quote = `${draft.value ? "\n\n" : ""}${context}\n> ${passage.text.replace(/\r\n?|\n/gu, "\n> ")}${passage.truncated ? " …" : ""}`;
      if (draft.value.length + quote.length > maximumDraft) {
        text(draftNote, "초안 길이 한도를 넘어서 발췌를 추가하지 않았습니다. 초안을 줄인 뒤 다시 선택하세요.");
        return;
      }
      draft.value += quote;
      draftVersion++;
      consent.checked = false;
      text(draftNote, "발췌를 초안에 추가했습니다. 아직 전송하지 않았습니다.");
      draft.focus();
      draft.setSelectionRange(draft.value.length, draft.value.length);
      paintControls();
    }
  };
}
