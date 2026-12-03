import { createConversation } from "./conversation.js";
import { createPreview } from "./preview.js";

const byId = id => document.getElementById(id);
const tokenKey = "hwp-studio-session";
// Remove the single-use launcher code before any asynchronous work or viewer navigation.
const fragment = location.hash.slice(1);
const code = ["document-panel", "chat-panel"].includes(fragment) ? "" : fragment;
if (code) history.replaceState(null, "", location.pathname + location.search);

const sessionBanner = byId("session-banner");
const documentFeedback = byId("document-feedback");
const dialog = byId("document-dialog");
const dialogForm = byId("document-form");
const dialogFeedback = byId("dialog-feedback");
const dialogSubmit = byId("dialog-submit");
const inputPath = byId("dialog-path");
const findInput = byId("edit-find");
const replaceInput = byId("edit-replace");
const editPreview = byId("edit-preview");
const editPreviewTitle = byId("edit-preview-title");
const editSave = byId("edit-save");

let token = "";
let sessionReady = false;
let state = { workspace: "", name: "", documents: [], active: null, viewerOrigin: "", windows: false, revision: "" };
let pending = "";
let dialogSpec = null;
let documentVersion = 0;
let documentKey = "";
let historyKey = "";
let previewView = { phase: "empty" };
let watchTimer;
let watchRequest = null;
let watchProblem = "";
let watchDetached = false;

class RequestError extends Error {
  constructor(message, status) {
    super(message);
    this.status = status;
  }
}

function put(element, value) {
  if (element.textContent !== value) element.textContent = value;
}

function notice(element, value, kind = "") {
  element.hidden = !value;
  element.dataset.kind = kind;
  put(element, value);
}

async function request(path, options) {
  const response = await fetch(path, { cache: "no-store", credentials: "omit", redirect: "error", ...options });
  if (response.ok) return response;
  let body;
  try { body = await response.json(); } catch { /* Response did not contain a public error. */ }
  const message = typeof body?.error === "string" && body.error.slice(0, 1600);
  throw new RequestError(message || `로컬 서버가 요청을 처리하지 못했습니다 (${response.status}).`, response.status);
}

function json(body, headers = {}) {
  return { method: "POST", headers: { "Content-Type": "application/json", ...headers }, body: JSON.stringify(body) };
}

function explainFailure(error) {
  return error instanceof TypeError ? "로컬 스튜디오에 연결할 수 없습니다. 실행 창을 확인하세요." : error.message;
}

function expire() {
  token = "";
  sessionStorage.removeItem(tokenKey);
  sessionReady = false;
  documentVersion++;
  clearTimeout(watchTimer);
  notice(sessionBanner, "로컬 세션이 끝났습니다. 실행 명령으로 스튜디오를 다시 여세요.", "error");
  state = { ...state, workspace: "", name: "", documents: [], active: null };
  preview.reset();
  paintDocument();
  chat.endSession();
}

async function authenticated(path, options = {}) {
  const authorized = token;
  if (!authorized) throw new Error("스튜디오 세션이 없습니다. 실행 창을 확인하세요.");
  try {
    return await request(path, { ...options, headers: { ...options.headers, Authorization: `Bearer ${authorized}` } });
  } catch (error) {
    if (error.status === 401 && sessionReady && authorized === token) expire();
    if (error instanceof TypeError && !options.signal?.aborted) throw new Error(explainFailure(error));
    throw error;
  }
}

async function api(method, params, revision) {
  if (revision === undefined && method.startsWith("document.")) revision = state.revision;
  const options = json({ method, params }, revision === undefined ? {} : { "If-Match": revision });
  return (await authenticated("/api", options)).json();
}

async function readBytes(hash, signal) {
  return (await authenticated(`/document?sha256=${encodeURIComponent(hash)}`, { signal })).arrayBuffer();
}

function showPanel(name) {
  document.querySelector(".studio").dataset.view = name;
  for (const button of document.querySelectorAll(".compact-nav button")) {
    button.setAttribute("aria-pressed", String(button.dataset.view === name));
  }
}
for (const button of document.querySelectorAll(".compact-nav button")) {
  button.addEventListener("click", () => showPanel(button.dataset.view));
}

const chat = createConversation(api, () => ({ ready: sessionReady, workspace: state.workspace,
  revision: state.revision, switching: pending === "workspace.open" }), paintDocumentControls);
const preview = createPreview(byId("document-viewer"), readBytes,
  value => { previewView = value; paintCanvas(); }, (binding, passage) => {
    showPanel("chat");
    chat.appendPassage(binding, passage);
  });

function verifyState(value) {
  if (typeof value?.workspace !== "string" || typeof value.name !== "string" ||
      !Array.isArray(value.documents) || !value.documents.every(row => typeof row?.path === "string" && typeof row.protected === "boolean") ||
      typeof value.viewerOrigin !== "string" || typeof value.windows !== "boolean" || typeof value.revision !== "string" ||
      !(value.active === null || (typeof value.active?.path === "string" && typeof value.active.sha256 === "string" &&
        typeof value.active.checkpoint === "string" && ["hwp", "hwpx"].includes(value.active.format) &&
        Array.isArray(value.active.checkpoints)))) {
    throw new Error("로컬 서버의 문서 상태를 확인하지 못했습니다.");
  }
  return value;
}

const basename = path => path.split(/[\\/]/u).at(-1);
const live = () => state.active !== null && !state.active.checkpoint;
const editable = () => state.active?.format === "hwpx";
const workspaceBlocked = () => chat.workspaceBlocked();

function paintCanvas() {
  const { phase, message, page, pageCount } = previewView;
  const empty = phase === "empty";
  const showing = phase === "rendered";
  const failure = phase === "error";
  const loading = phase === "loading";
  const hasWorkspace = Boolean(state.workspace);
  byId("canvas-overlay").hidden = showing;
  byId("canvas-loading").hidden = !loading;
  byId("canvas-figure").toggleAttribute("hidden", !empty);
  byId("canvas-open").hidden = !empty || hasWorkspace;
  byId("canvas-retry").hidden = !failure;
  byId("document-canvas").setAttribute("aria-busy", String(loading));
  const title = loading ? "쪽 표시 준비 중" : failure ? "미리보기를 표시하지 못했습니다" : "문서를 여세요";
  const description = loading ? "확인한 저장본을 로컬에서 렌더링하고 있습니다."
    : failure ? message : hasWorkspace ? "문서함에서 파일을 선택하거나 새 HWPX 문서를 만드세요."
      : "작업 폴더를 열고 HWPX 또는 HWP 문서를 선택하세요. 미리보기에 AI 연결이나 로그인이 필요하지 않습니다.";
  put(byId("canvas-title"), title);
  put(byId("canvas-description"), description);
  byId("canvas-description").dataset.kind = failure ? "error" : "";
  const pages = byId("document-pages");
  pages.hidden = !showing;
  if (showing) put(pages, `${page} / ${pageCount}쪽`);
  byId("passage-hint").hidden = !showing;
}

const reasons = { initial: "첫 저장본", auto: "변경 감지", manual: "직접 기록", "pre-restore": "복원 직전", restore: "복원" };
const dates = new Intl.DateTimeFormat("ko-KR", { dateStyle: "medium", timeStyle: "medium" });

function addItem(fragment, key, title, meta, selected, disabled, select) {
  const li = document.createElement("li");
  const button = document.createElement("button");
  button.type = "button";
  button.className = "item-button";
  button.dataset.key = key;
  button.disabled = disabled;
  if (selected) button.setAttribute("aria-current", "true");
  const name = document.createElement("span");
  name.className = "item-name";
  name.textContent = title;
  const detail = document.createElement("span");
  detail.className = "item-meta";
  detail.textContent = meta;
  button.append(name, detail);
  button.addEventListener("click", () => { if (sessionReady && !pending) select(); });
  li.append(button);
  fragment.append(li);
}

function replaceList(list, fragment) {
  const focusKey = list.contains(document.activeElement) ? document.activeElement.dataset.key : null;
  list.replaceChildren(fragment);
  if (typeof focusKey === "string") {
    for (const button of list.querySelectorAll("button")) {
      if (button.dataset.key === focusKey) { button.focus({ preventScroll: true }); break; }
    }
  }
}

function paintLibrary() {
  const { workspace, name, documents, active } = state;
  put(byId("workspace-name"), workspace ? name || workspace : "선택된 폴더 없음");
  byId("workspace-path").hidden = !workspace;
  put(byId("workspace-path"), workspace);
  byId("library-empty").hidden = documents.length > 0;
  put(byId("library-empty"), workspace ? "이 폴더에 문서가 없습니다. 새 문서를 만들거나 작업용 사본을 넣어 주세요."
    : "작업 폴더를 열면 문서가 여기에 표시됩니다.");

  const nextDocumentKey = JSON.stringify([workspace, active?.path, documents]);
  if (documentKey !== nextDocumentKey) {
    const fragment = document.createDocumentFragment();
    for (const row of documents) {
      const title = basename(row.path);
      const format = row.path.toLowerCase().endsWith(".hwpx") ? "HWPX" : "HWP";
      const meta = row.protected ? "보호됨 · 작업용 사본 필요" : `${format}${format === "HWP" ? " · 읽기 전용" : ""}`;
      addItem(fragment, row.path, title, title === row.path ? meta : `${row.path} · ${meta}`,
        active?.path === row.path, row.protected,
        () => void documentAction("document.open", { path: row.path }, { revision: state.revision }));
    }
    replaceList(byId("document-list"), fragment);
    documentKey = nextDocumentKey;
  }

  const checkpoints = active?.checkpoints.filter(row => typeof row?.id === "string" && row.id && row.id !== "original") || [];
  byId("history-empty").hidden = checkpoints.length > 0;
  put(byId("history-empty"), active ? "아직 확인할 저장 이력이 없습니다." : "문서를 열면 원본과 이전 저장본을 비교할 수 있습니다.");
  byId("history-count").hidden = !checkpoints.length;
  put(byId("history-count"), `${checkpoints.length}개 저장본`);
  const nextHistoryKey = JSON.stringify([workspace, active?.path, active?.checkpoint, checkpoints]);
  if (nextHistoryKey !== historyKey) {
    const fragment = document.createDocumentFragment();
    if (checkpoints.length) {
      addItem(fragment, "", "현재 파일", "최신 저장본을 따라갑니다", !active.checkpoint, false,
        () => { if (!live()) void documentAction("document.refresh", {}); });
      addItem(fragment, "original", "최초 원본", "불변 사본 · 원본은 바뀌지 않습니다", active.checkpoint === "original", false,
        () => void documentAction("document.history", { id: "original" }));
      for (const checkpoint of checkpoints.slice().reverse()) {
        const date = typeof checkpoint.created_at === "string" ? new Date(checkpoint.created_at) : null;
        const label = date && !Number.isNaN(date.getTime()) ? dates.format(date) : "저장 체크포인트";
        const reason = Object.hasOwn(reasons, checkpoint.reason) ? reasons[checkpoint.reason] : "이전 저장본";
        addItem(fragment, checkpoint.id, label, reason, active.checkpoint === checkpoint.id, false,
          () => void documentAction("document.history", { id: checkpoint.id }));
      }
    }
    replaceList(byId("history-list"), fragment);
    historyKey = nextHistoryKey;
  }
}

const isSha256 = value => typeof value === "string" && value.length === 64 && /^[0-9a-f]{64}$/u.test(value);
const editDialogOpen = spec => dialog.open && spec?.kind === "edit" && spec === dialogSpec;
const editSourceMatches = spec => sessionReady && !watchDetached && live() && editable() &&
  state.workspace === spec.workspace && state.revision === spec.revision &&
  state.active.path === spec.path && state.active.sha256 === spec.sourceSha256;
const canEnterEditStage = spec => editDialogOpen(spec) && !pending && !watchRequest && !spec.stale && editSourceMatches(spec);
const sameEditLiterals = draft => draft.find === findInput.value && draft.replace === replaceInput.value;

function showEditPreview(receipt) {
  for (const side of ["before", "after"]) {
    const text = byId(`edit-${side}`);
    const value = receipt?.[side] ?? "";
    put(text, value);
    text.hidden = value === "";
    byId(`edit-${side}-empty`).hidden = value !== "";
  }
  editPreview.hidden = !receipt;
  editSave.disabled = !receipt;
  dialogSubmit.classList.toggle("primary", !receipt);
}

function discardEditDraft(spec, focus = findInput) {
  spec.draft = null;
  if (document.activeElement === editSave || editPreview.contains(document.activeElement)) focus.focus();
  showEditPreview(null);
}

function paintEditDialog() {
  const spec = dialogSpec;
  if (!editDialogOpen(spec)) return;
  const saving = pending === spec.method;
  if (!saving && !spec.stale && (pending || !editSourceMatches(spec))) {
    spec.stale = true;
    discardEditDraft(spec, byId("dialog-cancel"));
    notice(dialogFeedback, sessionReady
      ? "폴더나 문서가 바뀌었습니다. 창을 닫고 변경된 상태를 확인한 뒤 다시 시도하세요."
      : "로컬 세션이 끝났습니다. 실행 명령으로 스튜디오를 다시 여세요.", "warning");
  }
  const blocked = !canEnterEditStage(spec);
  dialogSubmit.setAttribute("aria-disabled", String(blocked || Boolean(spec.draft && !spec.draft.receipt)));
  editSave.setAttribute("aria-disabled", String(blocked || !spec.draft?.receipt));
  findInput.readOnly = replaceInput.readOnly = saving;
}

function paintDocumentControls() {
  const busy = !sessionReady || Boolean(pending);
  const canOpenWorkspace = !busy && !workspaceBlocked();
  byId("workspace-open").disabled = !canOpenWorkspace;
  byId("workspace-open").title = workspaceBlocked() ? "OMP 대화가 대기 중일 때 연결을 끊은 뒤 폴더를 바꾸세요." : "";
  byId("canvas-open").disabled = !canOpenWorkspace;
  byId("canvas-retry").disabled = busy;
  byId("workspace-list").disabled = busy || !state.workspace;
  byId("document-new").disabled = busy || !state.workspace;
  byId("document-refresh").disabled = busy || !state.active;
  byId("document-edit").disabled = busy || !editable() || !live() || watchDetached;
  byId("document-edit").title = state.active && !editable() ? "HWP는 읽기 전용입니다."
    : state.active && !live() ? "현재 HWPX 파일로 돌아간 뒤 편집하세요."
      : watchDetached ? "문서함에서 현재 파일을 다시 선택한 뒤 편집하세요." : "";
  byId("document-export").disabled = busy || !editable();
  byId("document-restore").disabled = busy || !editable() || live();
  byId("document-hancom").disabled = busy || !editable() || !live();
  for (const id of ["document-list", "history-list"]) byId(id).setAttribute("aria-disabled", String(busy));
  paintEditDialog();
}

function paintDocument() {
  const { active, windows } = state;
  paintLibrary();
  put(byId("document-title"), active ? basename(active.path) : "선택된 문서 없음");
  const showPath = active && basename(active.path) !== active.path;
  byId("document-path").hidden = !showPath;
  put(byId("document-path"), showPath ? active.path : "");
  const mode = byId("document-mode");
  mode.hidden = !active;
  const historical = active && !live();
  put(mode, !active ? "" : historical ? active.checkpoint === "original" ? "최초 원본" : "이전 저장본"
    : editable() ? "HWPX · 현재 파일" : "HWP · 읽기 전용");
  mode.dataset.kind = historical ? "warning" : "live";
  byId("document-tools").hidden = !active;
  put(byId("document-refresh"), historical ? "현재 파일로 돌아가기" : "새로고침");
  byId("document-restore").hidden = !editable() || !historical;
  byId("document-hancom").hidden = !windows || !editable() || !live();
  put(byId("document-follow"), !active ? "로컬 쪽 미리보기" : historical ? "이전 저장본 · 자동 갱신 안 함"
    : watchProblem ? `자동 갱신 확인 실패: ${watchProblem}` : "현재 파일 저장을 자동으로 감지합니다");
  paintCanvas();
  paintDocumentControls();
}

function accept(value) {
  state = value;
  paintDocument();
  preview.sync(state.viewerOrigin, state.workspace, state.active);
  chat.contextChanged();
}

function scheduleWatch() {
  clearTimeout(watchTimer);
  if (sessionReady && !pending && !watchDetached && live()) watchTimer = setTimeout(() => void watch(), 2400);
}

async function watch() {
  if (!sessionReady || pending || watchRequest || !live()) return;
  const previous = state;
  const version = documentVersion;
  const request = api("document.watch", {}, previous.revision);
  watchRequest = request;
  paintEditDialog();
  try {
    const value = verifyState(await request);
    if (version !== documentVersion || !live()) return;
    if (value.workspace !== previous.workspace || value.active?.path !== previous.active.path || value.active.checkpoint) {
      watchDetached = true;
      watchProblem = "다른 선택 상태를 받았습니다. 문서 목록에서 파일을 다시 선택하세요.";
      paintDocument();
    } else {
      watchProblem = "";
      accept(value);
    }
  } catch (error) {
    if (version === documentVersion) {
      if (error.status === 412) watchDetached = true;
      watchProblem = error.message;
      paintDocument();
    }
  } finally {
    if (watchRequest === request) watchRequest = null;
    paintEditDialog();
    scheduleWatch();
  }
}

async function documentAction(method, params, options = {}) {
  if (!sessionReady || pending) return false;
  clearTimeout(watchTimer);
  const observed = ++documentVersion;
  pending = method;
  const feedback = options.dialog ? dialogFeedback : documentFeedback;
  notice(documentFeedback, "");
  notice(feedback, "로컬에서 요청을 처리하는 중…");
  paintDocumentControls();
  chat.contextChanged();
  byId("dialog-cancel").disabled = Boolean(options.dialog);
  if (dialogSpec?.kind !== "edit") dialogSubmit.disabled = Boolean(options.dialog);
  try {
    // Let an already dispatched watch finish before changing the single active selection.
    if (watchRequest) await watchRequest.catch(() => {});
    if (observed !== documentVersion || !sessionReady) return false;
    const { refreshFailed, ...value } = verifyState(await api(method, params, options.revision));
    if (observed !== documentVersion || !sessionReady) return false;
    watchProblem = "";
    watchDetached = false;
    accept(value);
    if (refreshFailed === true) {
      notice(feedback, "");
      if (options.dialog) dialog.close();
      showPanel("document");
      notice(documentFeedback, method === "document.restore"
        ? "선택한 버전을 복원했지만 미리보기를 새로 불러오지 못했습니다. 문서함에서 다시 열어 주세요."
        : "본문 변경을 저장했지만 미리보기를 새로 불러오지 못했습니다. 문서함에서 다시 열어 주세요.", "warning");
      return true;
    }
    if (["document.new", "document.open", "document.history"].includes(method)) showPanel("document");
    else if (method === "workspace.open") showPanel("library");
    notice(feedback, "");
    if (options.success) notice(documentFeedback, options.success);
    return true;
  } catch (error) {
    if (options.dialog || sessionReady) notice(feedback, explainFailure(error), "error");
    if (!options.dialog && sessionReady) showPanel("document");
    return false;
  } finally {
    pending = "";
    paintDocumentControls();
    chat.contextChanged();
    byId("dialog-cancel").disabled = false;
    if (dialogSpec?.kind !== "edit") dialogSubmit.disabled = !sessionReady;
    scheduleWatch();
  }
}

let folderRequest = 0;
let browsing = false;
async function browse(path) {
  const id = ++folderRequest;
  const spec = dialogSpec;
  const list = byId("folder-children");
  const up = byId("folder-up");
  browsing = true;
  inputPath.value = path;
  dialogSubmit.disabled = true;
  up.disabled = true;
  list.replaceChildren();
  put(byId("folder-count"), "폴더를 확인하는 중…");
  try {
    const found = await api("workspace.folders", { path });
    if (id !== folderRequest || spec !== dialogSpec || !dialog.open || pending) return;
    inputPath.value = found.path;
    up.disabled = !found.parent;
    up.onclick = () => void browse(found.parent);
    const fragment = document.createDocumentFragment();
    for (const folder of found.folders) {
      const row = document.createElement("li");
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = folder.name;
      button.addEventListener("click", () => void browse(folder.path));
      row.append(button);
      fragment.append(row);
    }
    list.append(fragment);
    put(byId("folder-count"), found.limited ? "목록 일부만 표시합니다. 경로를 직접 입력할 수도 있습니다."
      : found.folders.length ? `하위 폴더 ${found.folders.length}개` : "하위 폴더가 없습니다.");
  } catch (error) {
    if (id === folderRequest && spec === dialogSpec) put(byId("folder-count"), explainFailure(error));
  } finally {
    if (id === folderRequest && spec === dialogSpec) {
      browsing = false;
      dialogSubmit.disabled = !sessionReady || Boolean(pending);
    }
  }
}
byId("folder-show").addEventListener("click", () => void browse(inputPath.value.trim()));
inputPath.addEventListener("input", () => {
  if (dialogSpec?.kind !== "workspace") return;
  folderRequest++;
  browsing = false;
  dialogSubmit.disabled = !sessionReady || Boolean(pending);
});

function openDialog(kind) {
  if (dialog.open || !sessionReady || pending) return;
  const { workspace, active, windows, revision } = state;
  const name = active && basename(active.path);
  const pathHint = "작업 폴더 기준 상대 경로를 입력하세요. 예: 문서/회의록.hwpx. 기존 파일은 덮어쓰지 않습니다.";
  const choices = {
    workspace: { method: "workspace.open", title: "작업 폴더 열기", label: "폴더 전체 경로", submit: "폴더 열기", initial: workspace,
      description: "하위 폴더로 이동하거나 경로를 입력한 뒤 폴더 열기를 누르세요. 실제 원본 대신 작업용 사본을 권장합니다.",
      hint: windows ? "예: C:\\Users\\사용자\\Documents\\검토" : "예: /home/사용자/Documents/검토 또는 /Users/사용자/Documents/검토" },
    new: { method: "document.new", title: "새 HWPX 만들기", label: "새 파일 경로", submit: "만들기", initial: "새 문서.hwpx",
      description: "작업 폴더에 빈 HWPX를 새로 만듭니다.", hint: pathHint, success: "빈 HWPX를 만들었습니다." },
    edit: { method: "document.edit", title: "본문 문구 바꾸기", submit: "변경 미리보기",
      description: `${name}에서 한 번만 나오는 일반 본문 문구를 바꿉니다. 새 빈 문서의 첫 문장을 쓰려면 찾을 문구를 비워 두세요. 변경 전후를 확인한 뒤 저장하세요.`,
      success: "현재 HWPX에 본문 변경을 저장했습니다." },
    restore: { method: "document.restore", title: "이 버전으로 복원할까요?", submit: "현재 파일에 복원",
      description: `${name}의 현재 작업 파일을 화면에 선택된 ${active?.checkpoint === "original" ? "최초 원본" : "이전 저장본"}으로 바꿉니다. 바꾸기 전 버전은 이력에 남습니다.`,
      success: "선택한 버전을 현재 작업 파일에 복원했습니다." },
    export: { method: "document.export", title: "HWPX 사본 저장", label: "사본 파일 경로", submit: "사본 저장",
      initial: name && `${name.slice(0, -5)}-사본.hwpx`,
      description: "지금 선택된 저장본을 새 HWPX 파일로 저장합니다. 문서 이력과 현재 작업 파일은 바뀌지 않습니다.", hint: pathHint,
      success: "작업 폴더에 HWPX 사본을 저장했습니다." }
  };
  if (kind === "workspace" ? workspaceBlocked() : !workspace) return;
  if (["edit", "restore", "export"].includes(kind) && (!editable() ||
      (kind === "edit" && (!live() || watchDetached)) || (kind === "restore" && live()))) return;
  dialogSpec = { ...choices[kind], kind, revision, checkpoint: active?.checkpoint };
  folderRequest++;
  browsing = false;
  if (kind === "edit") Object.assign(dialogSpec, { workspace, path: active.path, sourceSha256: active.sha256, draft: null, stale: false });
  dialogForm.reset();
  put(byId("dialog-title"), dialogSpec.title);
  put(byId("dialog-description"), dialogSpec.description);
  put(dialogSubmit, dialogSpec.submit);
  dialogSubmit.disabled = false;
  dialogSubmit.removeAttribute("aria-disabled");
  editSave.hidden = kind !== "edit";
  showEditPreview(null);
  const hasPath = Boolean(dialogSpec.label);
  byId("dialog-path-field").hidden = !hasPath;
  byId("dialog-edit-fields").hidden = kind !== "edit";
  if (hasPath) {
    put(byId("dialog-path-label"), dialogSpec.label);
    put(byId("dialog-path-hint"), dialogSpec.hint);
    inputPath.value = dialogSpec.initial;
  }
  notice(dialogFeedback, "");
  dialog.showModal();
  paintEditDialog();
  byId("folder-browser").hidden = kind !== "workspace";
  if (kind === "workspace") void browse(workspace);
  const first = hasPath ? inputPath : kind === "edit" ? findInput : byId("dialog-cancel");
  first.focus();
  if (hasPath) inputPath.select();
}

function isAbsoluteWorkspace(path) {
  return state.windows ? /^(?:[a-z]:[\\/]|[\\/]{2}[^\\/]+[\\/][^\\/]+)/iu.test(path) : path.startsWith("/");
}

function isRelativeHwpx(path) {
  return !/^(?:[\\/]|[a-z]:)/iu.test(path) && /\.hwpx$/iu.test(path) &&
    path.split(/[\\/]/u).every(part => part && part !== "." && part !== "..");
}

async function previewEdit(spec) {
  if (!canEnterEditStage(spec) || (spec.draft && !spec.draft.receipt)) return;
  const find = findInput.value;
  const replace = replaceInput.value;
  discardEditDraft(spec);
  if (find === replace) {
    notice(dialogFeedback, "현재 문구와 다른 내용을 입력하세요.", "error");
    paintEditDialog();
    return;
  }
  const origin = document.activeElement;
  const draft = { find, replace, receipt: null };
  spec.draft = draft;
  notice(dialogFeedback, "변경 내용을 미리 확인하는 중…");
  paintEditDialog();
  try {
    const receipt = await api("document.preview", { find, replace }, spec.revision);
    if (!editDialogOpen(spec) || spec.draft !== draft || !editSourceMatches(spec)) return;
    if (!sameEditLiterals(draft)) {
      discardEditDraft(spec);
      notice(dialogFeedback, "");
      return;
    }
    if (receipt?.path !== spec.path || receipt.source_sha256 !== spec.sourceSha256 ||
        !isSha256(receipt.source_sha256) || !isSha256(receipt.sha256) ||
        typeof receipt.before !== "string" || typeof receipt.after !== "string") {
      throw new Error("로컬 서버에서 현재 문서의 변경 미리보기를 확인하지 못했습니다.");
    }
    draft.receipt = receipt;
    showEditPreview(receipt);
    notice(dialogFeedback, "미리보기는 아직 저장되지 않았습니다. 변경 전후를 확인한 뒤 변경 저장을 누르세요.");
    if (document.activeElement === origin && [dialogSubmit, findInput, replaceInput].includes(origin)) editPreviewTitle.focus();
  } catch (error) {
    if (!editDialogOpen(spec) || spec.draft !== draft) return;
    discardEditDraft(spec);
    notice(dialogFeedback, explainFailure(error), "error");
  } finally {
    paintEditDialog();
  }
}

for (const input of [findInput, replaceInput]) input.addEventListener("input", () => {
  const spec = dialogSpec;
  if (!editDialogOpen(spec) || spec.stale || pending) return;
  discardEditDraft(spec);
  notice(dialogFeedback, "");
  paintEditDialog();
});

editSave.addEventListener("click", async () => {
  const spec = dialogSpec;
  if (!canEnterEditStage(spec) || !spec.draft?.receipt) return;
  const draft = spec.draft;
  if (!sameEditLiterals(draft)) {
    discardEditDraft(spec);
    notice(dialogFeedback, "문구가 바뀌었습니다. 변경 내용을 다시 미리보세요.");
    paintEditDialog();
    return;
  }
  // Consume the reviewed candidate before dispatch so it cannot be saved twice.
  spec.draft = null;
  const saved = await documentAction(spec.method, {
    find: draft.find, replace: draft.replace, candidate_sha256: draft.receipt.sha256
  }, { dialog: true, revision: spec.revision, success: spec.success });
  if (!editDialogOpen(spec)) return;
  if (saved) dialog.close();
  else {
    discardEditDraft(spec);
    paintEditDialog();
  }
});

for (const link of document.querySelectorAll(".skip")) link.addEventListener("click", event => {
  event.preventDefault();
  const target = byId(link.hash.slice(1));
  showPanel(target.id === "chat-panel" ? "chat" : "document");
  target.focus();
  target.scrollIntoView({ block: "start" });
});

byId("workspace-open").addEventListener("click", () => openDialog("workspace"));
byId("canvas-open").addEventListener("click", () => openDialog("workspace"));
byId("workspace-list").addEventListener("click", () => void documentAction("workspace.list", {}));
byId("document-new").addEventListener("click", () => openDialog("new"));
byId("document-edit").addEventListener("click", () => openDialog("edit"));
byId("document-restore").addEventListener("click", () => openDialog("restore"));
byId("document-export").addEventListener("click", () => openDialog("export"));
byId("document-refresh").addEventListener("click", () => void documentAction("document.refresh", {}));
byId("document-hancom").addEventListener("click", () => void documentAction("document.hancom", {}, {
  revision: state.revision, success: "Windows에 문서 열기를 요청했습니다."
}));
byId("canvas-retry").addEventListener("click", async () => {
  if (await documentAction("state", {})) preview.retry();
});
byId("dialog-cancel").addEventListener("click", () => { if (!pending) dialog.close(); });
dialog.addEventListener("cancel", event => { if (pending) event.preventDefault(); });
dialog.addEventListener("close", () => {
  if (dialog.open) return;
  showEditPreview(null);
  editSave.hidden = true;
  dialogSpec = null;
  folderRequest++;
  browsing = false;
  dialogSubmit.disabled = !sessionReady;
});
dialogForm.addEventListener("submit", async event => {
  event.preventDefault();
  if (!dialog.open || !dialogSpec || !sessionReady || pending || browsing) return;
  if (dialogSpec.kind === "edit") {
    void previewEdit(dialogSpec);
    return;
  }
  const { method, kind, revision, checkpoint, success } = dialogSpec;
  const failure = message => notice(dialogFeedback, message, "error");
  if (kind === "workspace" && workspaceBlocked()) return failure("OMP 연결을 끊은 뒤 작업 폴더를 바꾸세요.");
  if (kind !== "workspace" && revision !== state.revision) return failure("폴더나 문서가 바뀌었습니다. 창을 닫고 변경된 상태를 확인한 뒤 다시 시도하세요.");
  let params;
  if (kind === "restore") {
    params = { id: checkpoint };
  } else {
    const entered = inputPath.value.trim();
    const path = state.windows && kind !== "workspace" ? entered.replaceAll("\\", "/") : entered;
    if (kind === "workspace" && !isAbsoluteWorkspace(path)) return failure("이 컴퓨터에 있는 폴더의 전체 경로를 입력하세요.");
    if (kind !== "workspace" && !isRelativeHwpx(path)) return failure("작업 폴더 안의 상대 경로와 .hwpx 확장자를 입력하세요.");
    params = { path };
  }
  if (await documentAction(method, params, { dialog: true, revision: kind === "workspace" ? undefined : revision, success }) &&
      dialog.open) dialog.close();
});

async function initialize() {
  try {
    if (code) {
      sessionStorage.removeItem(tokenKey);
      const result = await (await request("/session", json({ code }))).json();
      if (typeof result?.token !== "string" || !result.token) throw new Error("유효한 로컬 세션을 받지 못했습니다.");
      token = result.token;
      sessionStorage.setItem(tokenKey, token);
    } else {
      token = sessionStorage.getItem(tokenKey) || "";
    }
    if (!token) throw new Error("로컬 세션이 없습니다. 실행 명령으로 스튜디오를 열어 주세요.");
    const value = verifyState(await api("state", {}));
    sessionReady = true;
    accept(value);
    notice(sessionBanner, "");
    chat.initialize();
    scheduleWatch();
  } catch (error) {
    notice(sessionBanner, error.status === 401 ? "로컬 세션이 만료되었습니다. 실행 명령으로 스튜디오를 다시 여세요."
      : explainFailure(error), "error");
  }
}

void initialize();
