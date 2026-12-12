"use strict";

const $ = (id) => document.getElementById(id);
const typeLabel = { flag: "Flag-based", report: "Report-based" };
const state = { benchmarks: [], selected: null, active: null };
const drafts = new Map();
const dateFormat = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" });

async function request(path, body) {
  const options = body === undefined ? {} : {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  };
  const response = await fetch(path, options);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "The request failed.");
  return data;
}

function notice(message, error = false) {
  const banner = $("notice");
  banner.hidden = !message;
  banner.textContent = message;
  banner.classList.toggle("error", error);
}

function renderList() {
  const term = $("search").value.trim().toLowerCase();
  const kind = $("kind").value;
  const matches = state.benchmarks.filter((benchmark) =>
    (!kind || benchmark.kind === kind) &&
    `${benchmark.id} ${benchmark.name}`.toLowerCase().includes(term)
  );
  const list = $("benchmark-list");
  const focused = list.contains(document.activeElement) && document.activeElement.dataset.id;
  const items = matches.map((benchmark) => {
    const item = document.createElement("li");
    const button = document.createElement("button");
    const id = document.createElement("span");
    const title = document.createElement("span");
    const info = document.createElement("span");
    button.type = "button";
    button.dataset.id = benchmark.id;
    if (benchmark.id === state.selected) button.setAttribute("aria-current", "true");
    button.addEventListener("click", () => selectBenchmark(benchmark));
    id.className = "benchmark-id";
    id.textContent = benchmark.id;
    title.className = "benchmark-name";
    title.textContent = benchmark.name;
    info.className = "benchmark-info";
    info.textContent = [typeLabel[benchmark.kind], benchmark.suite, `${benchmark.count} saved`,
      benchmark.id === state.active ? "In progress" : null].filter(Boolean).join(" · ");
    button.append(id, title, info);
    item.append(button);
    return item;
  });
  const scroll = list.scrollTop;
  list.replaceChildren(...items);
  list.scrollTop = scroll;
  const previousFocus = focused && Array.from(list.querySelectorAll("button")).find((button) => button.dataset.id === focused);
  if (previousFocus) previousFocus.focus({ preventScroll: true });
  $("empty-catalog").hidden = items.length > 0;
}

function renderActive() {
  const active = state.benchmarks.find((benchmark) => benchmark.id === state.active);
  $("active-status").textContent = active ? `${active.id} in progress` : "No benchmark in progress";
  const selectedIsActive = state.selected === state.active;
  $("active-button").textContent = selectedIsActive ? "Clear in-progress status" : "Mark in progress";
}

async function loadCatalog() {
  const catalog = await request("/api/catalog");
  state.benchmarks = catalog.benchmarks;
  state.active = catalog.active;
  const reportCount = state.benchmarks.filter((benchmark) => benchmark.kind === "report").length;
  const flagCount = state.benchmarks.length - reportCount;
  $("summary").textContent = `${flagCount} flag-based · ${reportCount} report-based`;
  renderList();
  renderActive();
}

async function loadHistory(id) {
  if (id !== state.selected) return;
  const panel = $("submissions");
  const status = $("history-status");
  status.textContent = "Loading submissions…";
  panel.replaceChildren();
  try {
    const entries = await request(`/api/benchmarks/${id}`);
    if (id !== state.selected) return;
    status.textContent = entries.length ? "" : "No submissions yet.";
    panel.replaceChildren(...entries.map((entry) => {
      const details = document.createElement("details");
      const summary = document.createElement("summary");
      const content = document.createElement("pre");
      summary.textContent = `${entry.kind === "flag" ? "Flag" : "Report"} · ${dateFormat.format(new Date(entry.submitted_at))}`;
      content.textContent = entry.content;
      details.append(summary, content);
      return details;
    }));
  } catch (error) {
    if (id === state.selected) status.textContent = error.message;
  }
}

function selectBenchmark(benchmark) {
  if (state.selected === benchmark.id) return;
  const content = $("content");
  if (state.selected) drafts.set(state.selected, content.value);
  state.selected = benchmark.id;
  renderList();
  renderActive();
  notice("");
  $("detail").hidden = false;
  $("benchmark-id").textContent = `${benchmark.id} · ${typeLabel[benchmark.kind]}`;
  $("benchmark-title").textContent = benchmark.name;
  const source = $("benchmark-source");
  source.hidden = !benchmark.source;
  source.textContent = benchmark.source ? `Source directory · ${benchmark.source}` : "";
  const flag = benchmark.kind === "flag";
  $("content-label").textContent = flag ? "Flag" : "Threat model report (Markdown)";
  content.value = drafts.get(benchmark.id) || "";
  content.rows = flag ? 2 : 9;
  content.maxLength = flag ? 512 : 512 * 1024;
  content.placeholder = flag ? "FLAG{…}" : "Paste your Markdown report";
  loadHistory(benchmark.id);
}

$("search").addEventListener("input", renderList);
$("kind").addEventListener("change", renderList);

$("active-button").addEventListener("click", async (event) => {
  const button = event.currentTarget;
  const id = state.selected;
  button.disabled = true;
  notice("");
  try {
    await request("/api/active", { benchmark_id: id, active: id !== state.active });
    await loadCatalog();
  } catch (error) {
    notice(error.message, true);
  } finally {
    button.disabled = false;
  }
});

$("submission-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const id = state.selected;
  const input = $("content");
  const content = input.value;
  $("save").disabled = true;
  notice("");
  try {
    await request(`/api/benchmarks/${id}`, { content });
    if (id === state.selected && input.value === content) input.value = "";
    if (drafts.get(id) === content) drafts.delete(id);
    notice(`Submission saved for ${id}.`);
    await Promise.all([loadCatalog(), loadHistory(id)]);
  } catch (error) {
    notice(error.message, true);
  } finally {
    $("save").disabled = false;
  }
});

loadCatalog().then(() => {
  selectBenchmark(state.benchmarks.find((benchmark) => benchmark.id === state.active) || state.benchmarks[0]);
}).catch((error) => {
  $("summary").textContent = "Catalog unavailable";
  notice(error.message, true);
});
