const validPage = n => Number.isInteger(n) && n > 0 && n <= 10000;
const validIndex = n => Number.isInteger(n) && n >= 0 && n <= 1000000;
const sha256 = /^[a-f0-9]{64}$/u;

function isolatedOrigin(value) {
  try {
    const url = new URL(value);
    return url.protocol === "http:" && url.hostname === "127.0.0.1" && url.port &&
      url.origin !== location.origin && url.origin === value ? url.origin : "";
  } catch {
    return "";
  }
}

export function createPreview(frame, readBytes, onView, onPassage) {
  let origin = "";
  let ready = false;
  let desired = null;
  let sent = null;
  let rendered = null;
  let pageCount = 0;
  let generation = 0;
  let attempt = null;
  let handshakeTimer;
  let phase = "empty";

  function publish(view) {
    phase = view.phase;
    const visible = phase === "rendered";
    frame.inert = !visible;
    frame.tabIndex = visible ? 0 : -1;
    if (visible) frame.removeAttribute("aria-hidden");
    else frame.setAttribute("aria-hidden", "true");
    onView(view);
  }

  function post(message, transfer = []) {
    frame.contentWindow.postMessage(message, origin, transfer);
  }

  function invalidate() {
    generation++;
    attempt?.abort();
    attempt = null;
    clearTimeout(handshakeTimer);
    sent = null;
  }

  function navigate() {
    ready = false;
    rendered = null;
    frame.hidden = !origin;
    if (origin) frame.src = `${origin}/?app=${location.port}`;
    else frame.removeAttribute("src");
  }

  function reportError(message) {
    invalidate();
    if (ready) post({ type: "clear", generation });
    rendered = null;
    publish({ phase: "error", message });
  }

  async function display() {
    if (!desired || !ready || attempt || sent) return;
    const binding = desired;
    const currentGeneration = generation;
    const controller = new AbortController();
    attempt = controller;
    const current = () => generation === currentGeneration && desired === binding && !controller.signal.aborted;
    try {
      const bytes = await readBytes(binding.sha256, controller.signal);
      if (!current()) return;
      if (bytes.byteLength < 1 || bytes.byteLength > 64 * 1024 * 1024) {
        throw new Error("문서가 미리보기에서 지원하는 크기를 벗어났습니다.");
      }
      sent = binding;
      const preserveView = rendered?.workspace === binding.workspace && rendered.path === binding.path;
      post({ type: "show", generation: currentGeneration, identity: binding.path,
        sha256: binding.sha256, format: binding.format, preserveView, bytes }, [bytes]);
    } catch (error) {
      if (current()) reportError(error.message || "미리보기 문서를 읽지 못했습니다.");
    } finally {
      if (attempt === controller) attempt = null;
    }
  }

  function begin() {
    if (!desired) {
      if (ready) post({ type: "clear", generation });
      rendered = null;
      publish({ phase: "empty" });
      return;
    }
    if (!origin || !sha256.test(desired.sha256) || !["hwp", "hwpx"].includes(desired.format) ||
        typeof desired.path !== "string" || !desired.path || desired.path.length > 1024) {
      reportError("미리보기 주소 또는 문서 확인 정보가 올바르지 않습니다.");
      return;
    }
    publish({ phase: "loading" });
    if (ready) {
      void display();
    } else {
      const waitingGeneration = generation;
      handshakeTimer = setTimeout(() => {
        if (!ready && waitingGeneration === generation) reportError("로컬 문서 렌더러에 연결하지 못했습니다.");
      }, 15000);
    }
  }

  window.addEventListener("message", event => {
    if (!origin || event.origin !== origin || event.source !== frame.contentWindow) return;
    const data = event.data;
    if (!data || typeof data !== "object") return;
    if (data.type === "ready") {
      if (ready || Object.keys(data).length !== 1) return;
      ready = true;
      clearTimeout(handshakeTimer);
      if (phase === "loading") void display();
      else if (phase === "empty") post({ type: "clear", generation });
      return;
    }
    if (!sent || sent !== desired || data.generation !== generation || data.identity !== sent.path ||
        data.sha256 !== sent.sha256) return;
    if (data.type === "error") {
      reportError(typeof data.message === "string" && data.message.slice(0, 1000) || "미리보기에서 문서를 표시하지 못했습니다.");
      return;
    }
    if ((data.type === "rendered" || (data.type === "page" && phase === "rendered")) &&
        validPage(data.page) && validPage(data.pageCount) && data.page <= data.pageCount) {
      rendered = sent;
      pageCount = data.pageCount;
      publish({ phase: "rendered", page: data.page, pageCount: data.pageCount });
      return;
    }
    if (data.type === "passage" && phase === "rendered" && validPage(data.page) && data.page <= pageCount &&
        validIndex(data.sectionIndex) && validIndex(data.paragraphIndex) &&
        typeof data.truncated === "boolean" && typeof data.text === "string" &&
        data.text.length <= 2048 && data.text.trim()) {
      onPassage(sent, data);
    }
  });

  return {
    sync(viewerOrigin, workspace, active) {
      const nextOrigin = isolatedOrigin(viewerOrigin);
      if (nextOrigin === origin && desired && active && workspace === desired.workspace &&
          active.path === desired.path && active.sha256 === desired.sha256 && active.checkpoint === desired.checkpoint &&
          active.format === desired.format) return;
      if (nextOrigin === origin && !active && !desired) return;
      invalidate();
      if (nextOrigin !== origin) {
        origin = nextOrigin;
        navigate();
      }
      desired = active && { workspace, path: active.path, sha256: active.sha256,
        checkpoint: active.checkpoint, format: active.format };
      begin();
    },
    retry() {
      if (!desired || phase !== "error") return;
      invalidate();
      if (!ready && origin) navigate();
      begin();
    },
    reset() {
      invalidate();
      desired = null;
      begin();
    }
  };
}
