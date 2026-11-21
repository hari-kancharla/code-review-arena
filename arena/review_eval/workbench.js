"use strict";
(() => {
  const verdicts = ["known_issue", "novel_issue", "false_positive", "duplicate", "uncertain"];
  const methods = ["", "human_review", "model_assisted", "calibration", "pending", "published_labels"];
  const formKeys = ["verdict", "issue_id", "duplicate_of", "rationale", "evidence"];
  const decided = (item, judgments) => judgments.has(item.id) && judgments.get(item.id).verdict !== "uncertain";
  const accepted = (decision) => ["known_issue", "novel_issue"].includes(decision?.verdict);
  const text = (value, required = false) => typeof value === "string" && value.length <= 6000 && (!required || value.trim().length > 0);

  function visibleIndices(items, judgments, filter) {
    return items.flatMap((item, index) => {
      const done = decided(item, judgments);
      return (filter === "pending" && done) || (filter === "decided" && !done) ? [] : [index];
    });
  }

  function selectVisible(indices, selected) {
    if (indices.includes(selected)) return selected;
    return indices.find((index) => index >= selected) ?? indices.at(-1) ?? -1;
  }

  function findingCopy(finding) {
    const normalize = (value) => (value || "").trim().replace(/\s+/g, " ");
    const title = finding.title || "Untitled finding";
    const summary = finding.summary || "";
    const heading = normalize(summary).startsWith(normalize(title)) ? summary : title;
    const body = normalize(summary) === normalize(heading) ? "" : summary;
    const evidence = normalize(finding.evidence);
    const notes = [];
    if (evidence && ![heading, body].some((value) => normalize(value) === evidence)) {
      notes.push(`Reviewer evidence\n${finding.evidence}`);
    }
    if (finding.suggested_fix) notes.push(`Suggested fix\n${finding.suggested_fix}`);
    return {heading, body, notes: notes.join("\n\n")};
  }

  function validateDraft(value, data, binding) {
    if (!value || value.schema !== "arena.review-workbench-judgments/1" || value.workbench_sha256 !== binding) {
      throw new Error("These judgments belong to a different session.");
    }
    const allowed = ["schema", "workbench_sha256", "assessor", "method", "assessed_at", "decisions", "form_drafts"];
    if (Object.keys(value).some((key) => !allowed.includes(key))) throw new Error("Unknown field in saved judgments.");
    if (!Array.isArray(value.decisions) || value.decisions.length > data.items.length) throw new Error("Invalid decision list.");
    if (!text(value.assessor) || !methods.includes(value.method) || !text(value.assessed_at)) throw new Error("Invalid session details.");
    const items = new Map(data.items.map((item) => [item.id, item]));
    const contexts = new Map(data.contexts.map((context) => [context.id, context]));
    const decisions = new Map();
    function targets(itemId, issueId, duplicateId) {
      const item = items.get(itemId);
      if (issueId && !contexts.get(item.context_id).issues.some((issue) => issue.id === issueId)) throw new Error("Unknown issue in saved judgments.");
      if (duplicateId && (!items.has(duplicateId) || duplicateId === itemId || items.get(duplicateId).review_id !== item.review_id)) throw new Error("Duplicate target must be another finding in the same review.");
    }
    for (const decision of value.decisions) {
      if (!decision || !items.has(decision.item_id) || decisions.has(decision.item_id)) throw new Error("Unknown or repeated finding in saved judgments.");
      if (Object.keys(decision).some((key) => !["item_id", ...formKeys].includes(key))) throw new Error("Unknown decision field.");
      if (!verdicts.includes(decision.verdict) || !text(decision.rationale, true) || !text(decision.evidence, true)) throw new Error("Each saved decision needs a valid verdict, reason and evidence.");
      if (decision.verdict === "known_issue" ? !decision.issue_id : decision.issue_id != null) throw new Error("Invalid issue target.");
      if (decision.verdict === "duplicate" ? !decision.duplicate_of : decision.duplicate_of != null) throw new Error("Invalid duplicate target.");
      targets(decision.item_id, decision.issue_id, decision.duplicate_of);
      if (value.method === "pending" && decision.verdict !== "uncertain") throw new Error("Pending-only sessions cannot include decided findings.");
      decisions.set(decision.item_id, decision);
    }
    const forms = new Map();
    if (!Array.isArray(value.form_drafts ?? [])) throw new Error("Invalid unfinished forms.");
    for (const pair of value.form_drafts ?? []) {
      if (!Array.isArray(pair) || pair.length !== 2 || !items.has(pair[0]) || forms.has(pair[0])) throw new Error("Unknown or repeated unfinished form.");
      const form = pair[1];
      if (!form || Object.keys(form).some((key) => !formKeys.includes(key)) || formKeys.some((key) => !text(form[key])) || !verdicts.includes(form.verdict)) throw new Error("Invalid unfinished form.");
      targets(pair[0], form.issue_id, form.duplicate_of);
      forms.set(pair[0], form);
    }
    return {decisions, forms};
  }

  function exportProblem(value, data, binding, forms) {
    try { validateDraft(value, data, binding); } catch (error) { return error.message; }
    if (forms.size) return "Save your edited decisions before exporting.";
    if (!value.assessor.trim() || !value.method || !/^\d{4}-\d{2}-\d{2}$/.test(value.assessed_at)) return "Add your name, method and date in Session.";
    const judgments = new Map(value.decisions.map((decision) => [decision.item_id, decision]));
    if (value.decisions.some((decision) => decision.verdict === "duplicate" && !accepted(judgments.get(decision.duplicate_of)))) return "A duplicate must point to a saved known or new issue.";
    return null;
  }

  // The same state rules run in the browser and the dependency-free regression tests.
  if (typeof document === "undefined") {
    module.exports = {visibleIndices, selectVisible, findingCopy, validateDraft, exportProblem};
    return;
  }

  const $ = (id) => document.getElementById(id);
  const data = JSON.parse($("workbench-data").textContent);
  const binding = JSON.parse($("workbench-digest").textContent);
  const contexts = new Map(data.contexts.map((context) => [context.id, context]));
  const items = new Map(data.items.map((item) => [item.id, item]));
  const drafts = new Map();
  const formDrafts = new Map();
  const storageKey = `review-adjudication:${binding}`;
  let selected = 0;
  let visible = [];
  let renderedContext = null;
  const message = (value) => { $("status").textContent = value; };

  function documentValue() {
    return {
      schema: "arena.review-workbench-judgments/1", workbench_sha256: binding,
      assessor: $("assessor").value.trim(), method: $("method").value,
      assessed_at: $("assessed-at").value, decisions: [...drafts.values()],
    };
  }

  function persist() {
    try {
      localStorage.setItem(storageKey, JSON.stringify({...documentValue(), form_drafts: [...formDrafts.entries()]}));
      return true;
    } catch {
      message("Browser storage is unavailable. Export saved decisions to keep a copy.");
      return false;
    }
  }

  function restore(value) {
    const validated = validateDraft(value, data, binding);
    // Validation completes before any current work is replaced.
    drafts.clear(); formDrafts.clear();
    for (const [id, decision] of validated.decisions) drafts.set(id, decision);
    for (const [id, form] of validated.forms) formDrafts.set(id, form);
    $("assessor").value = value.assessor;
    $("method").value = value.method;
    $("assessed-at").value = value.assessed_at;
  }

  function queue() {
    visible = visibleIndices(data.items, drafts, $("queue-filter").value);
    selected = selectVisible(visible, selected);
    const fragment = document.createDocumentFragment();
    for (const index of visible) {
      const item = data.items[index];
      const button = document.createElement("button");
      const number = document.createElement("span");
      const title = document.createElement("span");
      number.className = "queue-number";
      number.textContent = decided(item, drafts) ? "✓" : String(index + 1).padStart(2, "0");
      title.className = "queue-title"; title.textContent = item.finding.title;
      button.append(number, title);
      button.setAttribute("aria-current", String(index === selected));
      button.setAttribute("aria-label", `Finding ${index + 1}: ${item.finding.title}`);
      button.dataset.decided = String(decided(item, drafts));
      button.onclick = () => { selected = index; message(""); show(); };
      fragment.append(button);
    }
    if (!visible.length) {
      const empty = document.createElement("p"); empty.className = "queue-empty";
      empty.textContent = "No matching findings."; fragment.append(empty);
    }
    $("queue").replaceChildren(fragment);
    $("progress").textContent = `${data.items.filter((item) => decided(item, drafts)).length} / ${data.finding_count} reviewed`;
  }

  function verdictFields() {
    $("issue-field").hidden = $("verdict").value !== "known_issue";
    $("duplicate-field").hidden = $("verdict").value !== "duplicate";
    const item = data.items[selected];
    const issue = item && contexts.get(item.context_id).issues.find((entry) => entry.id === $("issue").value);
    $("issue-summary").textContent = issue?.summary || "";
  }

  function option(select, value, label) {
    const element = document.createElement("option");
    element.value = value; element.textContent = label; select.append(element);
  }

  function renderDiff(value) {
    const lines = value.split(/(?<=\n)/);
    if (lines.length > 5000) { $("diff").textContent = value; return; }
    const fragment = document.createDocumentFragment();
    for (const line of lines) {
      const span = document.createElement("span");
      span.textContent = line;
      span.className = line.startsWith("@@") ? "diff-hunk" : /^(diff |---|\+\+\+)/.test(line) ? "diff-file" : line.startsWith("+") ? "diff-add" : line.startsWith("-") ? "diff-delete" : "";
      fragment.append(span);
    }
    $("diff").replaceChildren(fragment);
  }

  function renderContext(context) {
    if (renderedContext === context.id) return;
    renderedContext = context.id;
    renderDiff(context.diff);
    const origin = context.source;
    $("source").replaceChildren();
    if (/^[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+$/.test(origin.repository)) {
      const link = document.createElement("a");
      link.textContent = `${origin.repository} #${origin.pull_request}`;
      link.href = `https://github.com/${origin.repository}/pull/${origin.pull_request}`;
      link.target = "_blank"; link.rel = "noopener noreferrer";
      $("source").append(link);
    } else $("source").textContent = `${origin.repository} #${origin.pull_request}`;
    $("label-status").textContent = `Issue inventory: ${context.label_status} · Context: ${context.context_status}`;
    $("revisions").textContent = `Base ${origin.base_revision}\nHead ${origin.head_revision}`;
    const fragment = document.createDocumentFragment();
    for (const [path, content] of Object.entries(context.files)) {
      const details = document.createElement("details"); details.className = "file";
      const summary = document.createElement("summary"); summary.textContent = path;
      const pre = document.createElement("pre");
      details.ontoggle = () => { if (details.open && !pre.hasChildNodes()) pre.textContent = content; };
      details.append(summary, pre); fragment.append(details);
    }
    $("files").replaceChildren(fragment);
  }

  function show() {
    queue();
    const item = data.items[selected];
    $("workspace").hidden = !item;
    $("empty-view").hidden = Boolean(item);
    if (!item) {
      $("empty-title").textContent = data.items.length ? "No findings in this filter" : "No findings captured";
      $("previous").disabled = $("next").disabled = true;
      return;
    }
    const context = contexts.get(item.context_id);
    const decision = formDrafts.get(item.id) || drafts.get(item.id);
    const copy = findingCopy(item.finding);
    $("item-position").textContent = `Finding ${selected + 1} of ${data.items.length}`;
    $("finding-title").textContent = copy.heading;
    $("finding-body").textContent = copy.body;
    $("finding-body").hidden = !copy.body;
    $("finding-notes").textContent = copy.notes;
    $("finding-json").textContent = JSON.stringify(item.finding, null, 2);
    $("location").textContent = `${item.finding.file}:${item.finding.line_start}–${item.finding.line_end} · ${item.finding.severity}`;
    renderContext(context);
    $("issue").replaceChildren(); option($("issue"), "", "Choose issue");
    for (const issue of context.issues) option($("issue"), issue.id, `${issue.id}: ${issue.summary}`);
    $("duplicate").replaceChildren(); option($("duplicate"), "", "Choose original");
    for (const other of data.items.filter((entry) => entry.review_id === item.review_id && entry.id !== item.id)) {
      option($("duplicate"), other.id, `Finding ${other.position}: ${other.finding.title}`);
    }
    $("verdict").value = decision?.verdict || "uncertain";
    $("rationale").value = decision?.rationale || "";
    $("evidence").value = decision?.evidence || "";
    $("issue").value = decision?.issue_id || "";
    $("duplicate").value = decision?.duplicate_of || "";
    const position = visible.indexOf(selected);
    $("previous").disabled = position <= 0;
    $("next").disabled = position === visible.length - 1;
    verdictFields();
  }

  $("judgment-form").onsubmit = (event) => {
    event.preventDefault();
    const item = data.items[selected]; if (!item) return;
    const verdict = $("verdict").value;
    const rationale = $("rationale").value.trim(), evidence = $("evidence").value.trim();
    if (verdict !== "uncertain" && (!rationale || !evidence)) { message("Add a reason and evidence before saving a decision."); return; }
    if (verdict === "known_issue" && !$("issue").value) { message("Choose the matching known issue."); return; }
    if (verdict === "duplicate" && !accepted(drafts.get($("duplicate").value))) { message("Choose a saved known or new issue as the original."); return; }
    if ($("method").value === "pending" && verdict !== "uncertain") { message("Change the pending-only method in Session before deciding findings."); return; }
    drafts.set(item.id, {
      item_id: item.id, verdict, issue_id: verdict === "known_issue" ? $("issue").value : null,
      duplicate_of: verdict === "duplicate" ? $("duplicate").value : null,
      rationale: rationale || "Pending review of the underlying defect.",
      evidence: evidence || "Pending source or reproducer evidence.",
    });
    formDrafts.delete(item.id);
    const retained = persist(); show();
    if (retained) message("Saved on this browser.");
  };

  $("export").onclick = () => {
    const value = documentValue();
    const problem = exportProblem(value, data, binding, formDrafts);
    if (problem) {
      message(problem);
      if (!value.assessor || !value.method || !value.assessed_at) $("session").open = true;
      return;
    }
    const blob = new Blob([JSON.stringify(value, null, 2) + "\n"], {type: "application/json"});
    const url = URL.createObjectURL(blob), link = document.createElement("a");
    link.href = url; link.download = "review-judgments.json"; link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    message(`Exported ${value.decisions.length} decisions.`);
  };

  $("export-file").onchange = async () => {
    const file = $("export-file").files[0]; if (!file) return;
    if (file.size > 20000000) { message("Saved judgments exceed the 20 MB limit."); return; }
    try { restore(JSON.parse(await file.text())); const retained = persist(); show(); if (retained) message("Judgments loaded."); }
    catch (error) { message(`${error.message} Your current work was kept.`); }
    finally { $("export-file").value = ""; }
  };

  function retainForm() {
    const item = data.items[selected]; if (!item) return;
    formDrafts.set(item.id, {
      verdict: $("verdict").value, issue_id: $("issue").value, duplicate_of: $("duplicate").value,
      rationale: $("rationale").value, evidence: $("evidence").value,
    });
    if (persist()) message("Unsaved decision.");
  }
  $("verdict").onchange = () => { retainForm(); verdictFields(); };
  $("issue").onchange = () => { retainForm(); verdictFields(); };
  $("duplicate").onchange = retainForm;
  $("rationale").oninput = retainForm;
  $("evidence").oninput = retainForm;
  $("queue-filter").onchange = () => { message(""); show(); };
  for (const [id, direction] of [["previous", -1], ["next", 1]]) {
    $(id).onclick = () => { const next = visible[visible.indexOf(selected) + direction]; if (next !== undefined) { selected = next; message(""); show(); } };
  }
  for (const id of ["assessor", "method", "assessed-at"]) $(id).onchange = persist;

  const statuses = Object.entries(data.statuses).map(([key, count]) => `${count} ${key === "collected" ? "captured" : key}`).join(" · ");
  $("population").textContent = `${data.unique_pr_count} PRs · ${data.planned_review_count} reviews · ${statuses}`;
  const rows = document.createDocumentFragment();
  for (const attempt of data.attempts) {
    const row = document.createElement("tr"), origin = contexts.get(attempt.context_id).source;
    for (const value of [attempt.id.slice(0, 8), `${origin.repository} #${origin.pull_request}`, attempt.status, attempt.parse_status, attempt.finding_count]) {
      const cell = document.createElement("td"); cell.textContent = value; row.append(cell);
    }
    rows.append(row);
  }
  $("attempts").replaceChildren(rows);
  try { const saved = localStorage.getItem(storageKey); if (saved) restore(JSON.parse(saved)); }
  catch (error) { message(`Could not restore the local draft: ${error.message}`); }
  show();
})();
