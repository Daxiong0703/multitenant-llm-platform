const state = { status: "", tasks: [], apiKey: sessionStorage.getItem("llmApiKey") || "dev-tenant-key", timer: null };
const $ = (selector) => document.querySelector(selector);
const $$ = (selector) => [...document.querySelectorAll(selector)];

const statusNames = { QUEUED: "排队", DISPATCHED: "处理中", COMPLETED: "已完成", FAILED: "失败" };
const backendNames = { mock: "Mock", nano_vllm: "Nano-vLLM", openai_compatible: "OpenAI Compatible" };

function escapeHtml(value = "") {
  return String(value).replace(/[&<>'"]/g, (character) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", "'": "&#39;", '"': "&quot;" }[character]));
}

function toast(message, error = false) {
  const element = $("#toast");
  element.textContent = message;
  element.className = `toast show${error ? " error" : ""}`;
  clearTimeout(element.hideTimer);
  element.hideTimer = setTimeout(() => { element.className = "toast"; }, 3500);
}

async function api(path, options = {}) {
  const headers = { "X-Api-Key": state.apiKey, ...(options.body ? { "Content-Type": "application/json" } : {}), ...(options.headers || {}) };
  const response = await fetch(path, { ...options, headers });
  if (!response.ok) {
    let message = `请求失败（${response.status}）`;
    try { const body = await response.json(); message = body.detail || body.message || body.error || message; } catch (_) { /* response has no JSON body */ }
    throw new Error(message);
  }
  return response.status === 204 ? null : response.json();
}

function addItem(prompt = "", reference = "") {
  const container = $("#items");
  const row = document.createElement("div");
  row.className = "item-row";
  row.innerHTML = `
    <span class="item-number"></span>
    <label class="field"><span>提示词</span><textarea class="item-prompt" required maxlength="32768" placeholder="输入要发送给模型的内容">${escapeHtml(prompt)}</textarea></label>
    <label class="field reference-field"><span>参考答案（可选）</span><textarea class="item-reference" maxlength="32768" placeholder="用于自动计算评测指标">${escapeHtml(reference)}</textarea></label>
    <button class="remove-item" type="button" title="移除" aria-label="移除这条输入">×</button>`;
  row.querySelector(".remove-item").addEventListener("click", () => { if ($$(".item-row").length > 1) { row.remove(); renumberItems(); } else { toast("至少保留一条输入", true); } });
  container.append(row);
  renumberItems();
}

function renumberItems() { $$(".item-number").forEach((element, index) => { element.textContent = String(index + 1).padStart(2, "0"); }); }

function syncBackend() {
  const backend = $("#backend").value;
  const scheduler = $("#schedulerPolicy");
  const temperature = $("#temperature");
  scheduler.disabled = backend !== "nano_vllm";
  if (backend !== "nano_vllm") scheduler.value = "upstream";
  if (backend === "mock") {
    $("#model").value = "deterministic-echo"; temperature.value = "0";
    $("#formHint").textContent = "Mock 后端会原样返回输入，适合验证平台流程。";
  } else if (backend === "nano_vllm") {
    if ($("#model").value === "deterministic-echo") $("#model").value = "/workspace/models/Qwen3-0.6B";
    if (Number(temperature.value) <= 1e-10) temperature.value = "0.7";
    $("#formHint").textContent = "需先在 GPU 主机启动 Nano-vLLM 服务，并让 Worker 连接该服务。";
  } else {
    if ($("#model").value === "deterministic-echo" || $("#model").value.includes("Qwen3-0.6B")) $("#model").value = "provider-model-name";
    $("#formHint").textContent = "需在 Worker 中配置兼容服务的地址与访问密钥。";
  }
}

function taskPayload() {
  const metrics = $$('input[name="metric"]:checked').map((input) => input.value);
  if (!metrics.length) throw new Error("请至少选择一个评测指标");
  const items = $$(".item-row").map((row, index) => {
    const prompt = row.querySelector(".item-prompt").value.trim();
    const reference = row.querySelector(".item-reference").value.trim();
    if (!prompt) throw new Error(`第 ${index + 1} 条提示词不能为空`);
    return { item_id: `item-${String(index + 1).padStart(3, "0")}`, prompt, ...(reference ? { reference } : {}) };
  });
  return {
    model: { backend: $("#backend").value, model: $("#model").value.trim(), scheduler_policy: $("#schedulerPolicy").value },
    generation: { max_tokens: Number($("#maxTokens").value), temperature: Number($("#temperature").value) },
    evaluation: { metrics }, items,
  };
}

async function submitTask(event) {
  event.preventDefault();
  const button = $("#submitButton");
  try {
    const payload = taskPayload();
    button.disabled = true; button.querySelector("span").textContent = "正在提交…";
    const task = await api("/api/v1/tasks", { method: "POST", headers: { "Idempotency-Key": crypto.randomUUID() }, body: JSON.stringify(payload) });
    toast(`任务 ${task.id.slice(0, 8)} 已进入队列`);
    state.status = ""; setActiveFilter(""); await loadTasks();
  } catch (error) { toast(error.message, true); }
  finally { button.disabled = false; button.querySelector("span").textContent = "提交任务"; }
}

function renderTasks() {
  const list = $("#taskList");
  if (!state.tasks.length) {
    list.innerHTML = `<div class="empty"><strong>暂无任务</strong><small>提交第一批请求后，状态与结果会显示在这里。</small></div>`;
  } else {
    list.innerHTML = state.tasks.map((task) => `
      <article class="task-card" data-id="${escapeHtml(task.id)}" tabindex="0" role="button" aria-label="查看任务 ${escapeHtml(task.id)}">
        <div class="task-top"><span class="task-id">${escapeHtml(task.id.slice(0, 8))}</span><span class="status ${escapeHtml(task.status)}">${statusNames[task.status] || escapeHtml(task.status)}</span></div>
        <div class="task-model">${escapeHtml(task.model_name)}</div>
        <div class="task-meta"><span>${backendNames[task.model_backend] || escapeHtml(task.model_backend)}</span><time>${formatTime(task.created_at)}</time></div>
      </article>`).join("");
    $$(".task-card").forEach((card) => {
      const open = () => showTask(card.dataset.id);
      card.addEventListener("click", open); card.addEventListener("keydown", (event) => { if (event.key === "Enter" || event.key === " ") open(); });
    });
  }
  const counts = state.tasks.reduce((all, task) => ({ ...all, [task.status]: (all[task.status] || 0) + 1 }), {});
  $("#statTotal").textContent = state.tasks.length;
  $("#statCompleted").textContent = counts.COMPLETED || 0;
  $("#statActive").textContent = (counts.QUEUED || 0) + (counts.DISPATCHED || 0);
  $("#statFailed").textContent = counts.FAILED || 0;
}

async function loadTasks(silent = false) {
  const refresh = $("#refreshButton");
  if (!silent) { refresh.classList.add("loading"); $("#taskList").innerHTML = `<div class="skeleton"></div><div class="skeleton"></div>`; }
  try {
    const query = new URLSearchParams({ page: "0", size: "50", ...(state.status ? { status: state.status } : {}) });
    const page = await api(`/api/v1/tasks?${query}`);
    state.tasks = page.items || []; renderTasks();
    $(".service-state").classList.add("ready"); $("#serviceText").textContent = "平台已连接";
    schedulePolling();
  } catch (error) {
    state.tasks = []; renderTasks(); $(".service-state").classList.remove("ready"); $("#serviceText").textContent = "连接异常";
    if (!silent) toast(error.message, true);
  } finally { refresh.classList.remove("loading"); }
}

function schedulePolling() {
  clearTimeout(state.timer);
  const hasActive = state.tasks.some((task) => ["QUEUED", "DISPATCHED"].includes(task.status));
  if (hasActive) state.timer = setTimeout(() => loadTasks(true), 2500);
}

function setActiveFilter(status) { $$(".filter").forEach((button) => button.classList.toggle("active", button.dataset.status === status)); }
function formatTime(value) { return value ? new Intl.DateTimeFormat("zh-CN", { month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit" }).format(new Date(value)) : "—"; }
function formatNumber(value, digits = 1) { return value === null || value === undefined ? "—" : Number(value).toFixed(digits); }

async function showTask(id) {
  const dialog = $("#detailDialog");
  $("#detailTitle").textContent = `任务 ${id.slice(0, 8)}`;
  $("#detailBody").innerHTML = `<div class="skeleton"></div><div class="skeleton"></div>`;
  dialog.showModal();
  try {
    const task = await api(`/api/v1/tasks/${encodeURIComponent(id)}`);
    const request = task.request || {}; const result = task.result || {};
    const predictions = result.predictions || [];
    const policy = request.model?.scheduler_policy || "upstream";
    $("#detailBody").innerHTML = `
      <div class="detail-summary">
        <article><span>状态</span><strong>${statusNames[task.status] || escapeHtml(task.status)}</strong></article>
        <article><span>后端</span><strong>${backendNames[task.model_backend] || escapeHtml(task.model_backend)}</strong></article>
        <article><span>调度策略</span><strong>${escapeHtml(policy)}</strong></article>
        <article><span>创建时间</span><strong>${formatTime(task.created_at)}</strong></article>
      </div>
      ${task.error_message ? `<p class="error-message">${escapeHtml(task.error_message)}</p>` : ""}
      ${predictions.length ? predictions.map(predictionHtml).join("") : `<div class="empty"><strong>结果尚未生成</strong><small>任务完成后，这里会显示模型输出与评测信息。</small></div>`}`;
  } catch (error) { $("#detailBody").innerHTML = `<div class="empty"><strong>无法读取任务</strong><small>${escapeHtml(error.message)}</small></div>`; }
}

function predictionHtml(prediction, index) {
  const metrics = Object.entries(prediction.metrics || {}).map(([name, value]) => `<span class="metric-chip">${escapeHtml(name)} · ${formatNumber(value, 3)}</span>`).join("");
  const runtime = prediction.runtime;
  const runtimeHtml = runtime ? `<div class="runtime-grid"><span>TTFT · ${formatNumber(runtime.ttft_ms)} ms</span><span>平均 ITL · ${formatNumber(runtime.mean_itl_ms)} ms</span><span>总耗时 · ${formatNumber(runtime.elapsed_ms)} ms</span><span>Token · ${runtime.prompt_tokens} → ${runtime.output_tokens}</span><span>KV 峰值 · ${runtime.peak_kv_blocks ?? "—"} blocks</span><span>策略 · ${escapeHtml(runtime.scheduler_policy)}</span></div>` : "";
  return `<article class="prediction"><div class="prediction-head"><span>${escapeHtml(prediction.item_id || `item-${index + 1}`)}</span><span>输出 ${index + 1}</span></div><div class="prediction-text">${escapeHtml(prediction.text)}</div>${metrics ? `<div class="metric-chips">${metrics}</div>` : ""}${runtimeHtml}</article>`;
}

function init() {
  addItem("Hello, ModelOps!", "Hello, ModelOps!");
  $("#apiKey").value = state.apiKey;
  $("#addItem").addEventListener("click", () => addItem());
  $("#backend").addEventListener("change", syncBackend);
  $("#taskForm").addEventListener("submit", submitTask);
  $("#refreshButton").addEventListener("click", () => loadTasks());
  $$(".filter").forEach((button) => button.addEventListener("click", () => { state.status = button.dataset.status; setActiveFilter(state.status); loadTasks(); }));
  $("#credentialButton").addEventListener("click", () => $("#credentialDialog").showModal());
  $$(".credential-close").forEach((button) => button.addEventListener("click", () => $("#credentialDialog").close()));
  $("#credentialForm").addEventListener("submit", (event) => { event.preventDefault(); state.apiKey = $("#apiKey").value.trim(); sessionStorage.setItem("llmApiKey", state.apiKey); $("#credentialDialog").close(); toast("租户密钥已更新"); loadTasks(); });
  $("#detailClose").addEventListener("click", () => $("#detailDialog").close());
  syncBackend(); loadTasks();
}

document.addEventListener("DOMContentLoaded", init);
