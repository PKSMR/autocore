const API = "/api/v1";
let currentSessionId = null;
let currentPlan = null;
let mediaRecorder = null;
let audioChunks = [];
let recCancelled = false;

function announce(msg) {
  document.getElementById("liveAnnouncement").textContent = msg;
}

function setFeedback(msg, kind = "info") {
  const box = document.getElementById("feedbackBox");
  box.textContent = msg;
  box.className = "status-box" + (kind === "error" ? " error" : kind === "ok" ? " ok" : kind === "warn" ? " warn" : "");
  announce(msg);
}

function speakText(text) {
  if (!("speechSynthesis" in window) || !text) return;
  window.speechSynthesis.cancel();
  const u = new SpeechSynthesisUtterance(text);
  window.speechSynthesis.speak(u);
}

function isSafeLinkUrl(rawUrl, allowedSchemes) {
  if (typeof rawUrl !== "string" || !rawUrl.trim()) return false;
  if (rawUrl.startsWith("/")) return !rawUrl.startsWith("//");
  try {
    const parsed = new URL(rawUrl, window.location.origin);
    return allowedSchemes.includes(parsed.protocol);
  } catch {
    return false;
  }
}

function createBadge(text) {
  const span = document.createElement("span");
  span.className = "badge";
  span.textContent = text;
  return span;
}

function appendStrongLine(parent, label, text) {
  const p = document.createElement("p");
  p.className = "muted";
  const strong = document.createElement("strong");
  strong.textContent = label + " ";
  p.appendChild(strong);
  p.appendChild(document.createTextNode(text));
  parent.appendChild(p);
}

function appendSafeActionLink(parent, href, label, allowedSchemes, openNewTab = false) {
  if (!isSafeLinkUrl(href, allowedSchemes)) return;
  const p = document.createElement("p");
  const a = document.createElement("a");
  a.className = "btn-link";
  a.href = href;
  a.textContent = label;
  if (openNewTab) {
    a.target = "_blank";
    a.rel = "noopener noreferrer";
  }
  p.appendChild(a);
  parent.appendChild(p);
}

async function apiJson(path, options = {}) {
  const res = await fetch(API + path, {
    credentials: "include",
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  if (res.status === 204) return null;
  const data = await res.json();
  if (!res.ok) {
    const errMsg = data?.error?.message || `Request failed (${res.status})`;
    throw new Error(errMsg);
  }
  return data;
}

async function loadCapabilities() {
  const badgesEl = document.getElementById("capabilityBadges");
  try {
    const cap = await apiJson("/capabilities");
    badgesEl.replaceChildren(
      createBadge(`Mode: ${cap.mode}`),
      document.createTextNode(" "),
      createBadge(`STT: ${cap.stt.state}`),
      document.createTextNode(" "),
      createBadge(`LLM: ${cap.llm.state}`),
      document.createTextNode(" "),
      createBadge("Fallback: ready"),
    );
  } catch {
    badgesEl.textContent = "Capabilities unavailable";
  }
}

function renderPlan(plan) {
  currentPlan = plan;
  const meta = document.getElementById("planMeta");
  const clrArea = document.getElementById("clarificationArea");
  const actArea = document.getElementById("actionsArea");
  const controls = document.getElementById("planControls");

  if (!plan) {
    meta.textContent = "No active plan.";
    clrArea.replaceChildren();
    actArea.replaceChildren();
    controls.style.display = "none";
    return;
  }

  const strongPlan = document.createElement("strong");
  strongPlan.textContent = `Plan ${plan.id}`;
  const strongStatus = document.createElement("strong");
  strongStatus.textContent = String(plan.status_label ?? "");
  const codeMode = document.createElement("code");
  codeMode.textContent = String(plan.interpretation_mode ?? "");
  meta.replaceChildren(
    strongPlan,
    document.createTextNode(` (v${plan.current_version}) — Status: `),
    strongStatus,
    document.createTextNode(" | Mode: "),
    codeMode,
  );

  clrArea.replaceChildren();
  for (const clr of plan.pending_clarifications || []) {
    const div = document.createElement("div");
    div.className = "status-box warn";
    const qP = document.createElement("p");
    const qStrong = document.createElement("strong");
    qStrong.textContent = "Clarification needed: ";
    qP.appendChild(qStrong);
    qP.appendChild(document.createTextNode(String(clr.question ?? "")));
    div.appendChild(qP);

    const row = document.createElement("div");
    row.className = "btn-row";
    for (const opt of clr.options || []) {
      const b = document.createElement("button");
      b.type = "button";
      b.textContent = opt.label + (opt.description ? ` (${opt.description})` : "");
      b.addEventListener("click", () => resolveClarification(clr.id, opt.value, null));
      row.appendChild(b);
    }
    if (clr.allowed_format !== "choice") {
      const inp = document.createElement("input");
      inp.type = "text";
      inp.placeholder = "Enter value...";
      inp.setAttribute("aria-label", String(clr.question ?? "Clarification answer"));
      const sub = document.createElement("button");
      sub.type = "button";
      sub.className = "primary";
      sub.textContent = "Submit Answer";
      sub.addEventListener("click", () => resolveClarification(clr.id, null, inp.value));
      div.appendChild(inp);
      row.appendChild(sub);
    }
    div.appendChild(row);
    clrArea.appendChild(div);
  }

  actArea.replaceChildren();
  for (const a of plan.actions || []) {
    const item = document.createElement("div");
    item.className = "action-item";

    const headerDiv = document.createElement("div");
    const titleStrong = document.createElement("strong");
    titleStrong.textContent = String(a.human_title ?? "");
    headerDiv.appendChild(titleStrong);
    headerDiv.appendChild(document.createTextNode(" "));
    headerDiv.appendChild(createBadge(String(a.status_label ?? "")));
    item.appendChild(headerDiv);

    const descP = document.createElement("p");
    descP.className = "muted";
    descP.textContent = String(a.human_description ?? "");
    item.appendChild(descP);

    if (a.result_summary) {
      appendStrongLine(item, "Result:", String(a.result_summary));
    }
    if (a.result_payload?.whatsapp_url) {
      appendSafeActionLink(
        item,
        String(a.result_payload.whatsapp_url),
        "Open WhatsApp (Tap Send there)",
        ["https:", "http:"],
        true,
      );
    }
    if (a.result_payload?.mailto_url) {
      appendSafeActionLink(
        item,
        String(a.result_payload.mailto_url),
        "Open Email Composer",
        ["mailto:"],
        false,
      );
    }
    if (a.result_payload?.ics_download_url) {
      appendSafeActionLink(
        item,
        String(a.result_payload.ics_download_url),
        "Download .ics File",
        ["https:", "http:"],
        false,
      );
    }
    if (a.error_message) {
      const errP = document.createElement("p");
      errP.className = "error-text";
      const errStrong = document.createElement("strong");
      errStrong.textContent = "Error: ";
      errP.appendChild(errStrong);
      errP.appendChild(document.createTextNode(String(a.error_message)));
      item.appendChild(errP);
    }

    const btnRow = document.createElement("div");
    btnRow.className = "btn-row";
    if (["awaiting_approval", "ready", "needs_clarification"].includes(a.status)) {
      if (a.status === "awaiting_approval") {
        const appBtn = document.createElement("button");
        appBtn.type = "button";
        appBtn.className = "ok";
        appBtn.textContent = "Approve";
        appBtn.addEventListener("click", () => approveActions([a.id], "approved"));
        btnRow.appendChild(appBtn);
      }
      const remBtn = document.createElement("button");
      remBtn.type = "button";
      remBtn.className = "danger";
      remBtn.textContent = "Remove";
      remBtn.addEventListener("click", () => removeAction(a.id));
      btnRow.appendChild(remBtn);
    }
    if (a.status === "failed") {
      const retryBtn = document.createElement("button");
      retryBtn.type = "button";
      retryBtn.textContent = "Retry Action";
      retryBtn.addEventListener("click", () => retryAction(a.id));
      btnRow.appendChild(retryBtn);
    }
    if (btnRow.children.length > 0) item.appendChild(btnRow);
    actArea.appendChild(item);
  }
  controls.style.display = "flex";
}

async function interpret(forceNew = false) {
  const text = document.getElementById("commandInput").value.trim();
  if (!text) return setFeedback("Please enter or dictate a command first.", "warn");
  try {
    const res = await apiJson("/commands/interpret", {
      method: "POST",
      body: JSON.stringify({
        text,
        session_id: forceNew ? null : currentSessionId,
        force_new_plan: forceNew,
        input_source: "manual_text",
      }),
    });
    if (res.plan) {
      currentSessionId = res.plan.session_id;
      renderPlan(res.plan);
    }
    setFeedback(res.spoken_feedback || res.message, "ok");
  } catch (e) {
    setFeedback(e.message, "error");
  }
}

async function resolveClarification(clrId, optionVal, textVal) {
  if (!currentPlan) return;
  try {
    const plan = await apiJson(`/plans/${currentPlan.id}/clarifications/${clrId}/resolve`, {
      method: "POST",
      body: JSON.stringify({
        plan_version: currentPlan.current_version,
        selected_option_value: optionVal,
        free_text_value: textVal,
      }),
    });
    renderPlan(plan);
    setFeedback(plan.spoken_summary, "ok");
  } catch (e) {
    setFeedback(e.message, "error");
  }
}

async function approveActions(actionIds, decision) {
  if (!currentPlan) return;
  try {
    const plan = await apiJson(`/plans/${currentPlan.id}/approve`, {
      method: "POST",
      body: JSON.stringify({
        plan_version: currentPlan.current_version,
        action_ids: actionIds,
        decision,
        approved_via: "ui",
      }),
    });
    renderPlan(plan);
    setFeedback(decision === "approved" ? "Approval recorded. Ready to execute." : "Pending actions cancelled.", "ok");
  } catch (e) {
    setFeedback(e.message, "error");
  }
}

async function executePlan() {
  if (!currentPlan) return;
  try {
    const plan = await apiJson(`/plans/${currentPlan.id}/execute`, {
      method: "POST",
      body: JSON.stringify({ plan_version: currentPlan.current_version }),
    });
    renderPlan(plan);
    setFeedback(plan.spoken_summary, "ok");
    await refreshRecords();
  } catch (e) {
    setFeedback(e.message, "error");
  }
}

async function removeAction(actionId) {
  if (!currentPlan) return;
  try {
    const plan = await apiJson(`/plans/${currentPlan.id}/actions/${actionId}?plan_version=${currentPlan.current_version}`, {
      method: "DELETE",
    });
    renderPlan(plan);
    setFeedback("Action removed.", "ok");
  } catch (e) {
    setFeedback(e.message, "error");
  }
}

async function retryAction(actionId) {
  if (!currentPlan) return;
  try {
    const plan = await apiJson(`/plans/${currentPlan.id}/actions/${actionId}/retry`, {
      method: "POST",
      body: JSON.stringify({ plan_version: currentPlan.current_version }),
    });
    renderPlan(plan);
    await refreshRecords();
  } catch (e) {
    setFeedback(e.message, "error");
  }
}

function buildRecordParagraph(label, itemsText) {
  const p = document.createElement("p");
  const strong = document.createElement("strong");
  strong.textContent = label + " ";
  p.appendChild(strong);
  p.appendChild(document.createTextNode(itemsText || "None"));
  return p;
}

async function refreshRecords() {
  const recordsArea = document.getElementById("recordsArea");
  try {
    const [contacts, events, tasks, reminders, drafts] = await Promise.all([
      apiJson("/contacts"),
      apiJson("/calendar/events"),
      apiJson("/tasks"),
      apiJson("/reminders"),
      apiJson("/drafts"),
    ]);
    recordsArea.replaceChildren(
      buildRecordParagraph(`Contacts (${contacts.length}):`, contacts.map((c) => String(c.name ?? "")).join(", ")),
      buildRecordParagraph(`Calendar Events (${events.length}):`, events.map((e) => String(e.title ?? "")).join(", ")),
      buildRecordParagraph(`Tasks (${tasks.length}):`, tasks.map((t) => `${t.title} [${t.status}]`).join(", ")),
      buildRecordParagraph(`Reminders (${reminders.length}):`, reminders.map((r) => String(r.title ?? "")).join(", ")),
      buildRecordParagraph(
        `Drafts (${drafts.length}):`,
        drafts.map((d) => `${d.channel} to ${d.recipient_name} (${d.status})`).join(", "),
      ),
    );
  } catch (e) {
    recordsArea.textContent = "Failed to load records: " + e.message;
  }
}

document.getElementById("interpretBtn").addEventListener("click", () => interpret(false));
document.getElementById("newPlanBtn").addEventListener("click", () => {
  currentSessionId = null;
  renderPlan(null);
  setFeedback("Started a fresh session.");
});
document.getElementById("approveAllBtn").addEventListener("click", () => approveActions(null, "approved"));
document.getElementById("rejectAllBtn").addEventListener("click", () => approveActions(null, "rejected"));
document.getElementById("executeBtn").addEventListener("click", executePlan);
document.getElementById("refreshRecordsBtn").addEventListener("click", refreshRecords);
document.getElementById("speakBtn").addEventListener("click", () => {
  speakText(currentPlan?.spoken_summary || document.getElementById("feedbackBox").textContent);
});

document.getElementById("seedDemoBtn").addEventListener("click", async () => {
  try {
    await apiJson("/contacts/seed-demo", { method: "POST" });
    await refreshRecords();
    setFeedback("Fictional demo contacts ready.", "ok");
  } catch (e) {
    setFeedback(e.message, "error");
  }
});

document.getElementById("clearHistoryBtn").addEventListener("click", async () => {
  try {
    const res = await apiJson("/history", { method: "DELETE" });
    currentPlan = null;
    currentSessionId = null;
    renderPlan(null);
    setFeedback(res.notice, "warn");
  } catch (e) {
    setFeedback(e.message, "error");
  }
});

// Microphone capture
document.getElementById("recordBtn").addEventListener("click", async () => {
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
    return setFeedback("Microphone API unavailable in this browser. Use Wispr Flow or text input.", "warn");
  }
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    audioChunks = [];
    recCancelled = false;
    mediaRecorder = new MediaRecorder(stream);
    mediaRecorder.ondataavailable = (ev) => {
      if (ev.data.size > 0) audioChunks.push(ev.data);
    };
    mediaRecorder.onstop = async () => {
      stream.getTracks().forEach((t) => t.stop());
      document.getElementById("recordBtn").disabled = false;
      document.getElementById("stopBtn").disabled = true;
      document.getElementById("cancelRecBtn").disabled = true;
      if (recCancelled) {
        document.getElementById("micStatus").textContent = "Recording cancelled.";
        return;
      }
      document.getElementById("micStatus").textContent = "Transcribing audio...";
      const blob = new Blob(audioChunks, { type: mediaRecorder.mimeType || "audio/webm" });
      const res = await fetch(API + "/speech/transcribe", {
        method: "POST",
        credentials: "include",
        headers: { "Content-Type": blob.type || "application/octet-stream" },
        body: blob,
      });
      const data = await res.json();
      document.getElementById("micStatus").textContent = data.message || data.error?.message || "Done.";
      if (data.text) {
        document.getElementById("commandInput").value = data.text;
        setFeedback("Transcription ready for review.", "ok");
      } else {
        setFeedback(data.message || data.error?.message || "Transcription failed.", "warn");
      }
    };
    mediaRecorder.start();
    document.getElementById("recordBtn").disabled = true;
    document.getElementById("stopBtn").disabled = false;
    document.getElementById("cancelRecBtn").disabled = false;
    document.getElementById("micStatus").textContent = "Recording... Speak now.";
  } catch {
    setFeedback("Microphone permission denied or unavailable. Use Wispr Flow dictation or type below.", "warn");
  }
});

document.getElementById("stopBtn").addEventListener("click", () => {
  if (mediaRecorder && mediaRecorder.state === "recording") mediaRecorder.stop();
});
document.getElementById("cancelRecBtn").addEventListener("click", () => {
  recCancelled = true;
  if (mediaRecorder && mediaRecorder.state === "recording") mediaRecorder.stop();
});

loadCapabilities();
refreshRecords();
