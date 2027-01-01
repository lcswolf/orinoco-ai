// DOM references and shared UI state. Keep element IDs in sync with static/index.html.
const connection = document.getElementById("connection-status");
const modelTitle = document.getElementById("model-title");
const modelDescription = document.getElementById("model-description");
const modelPill = document.getElementById("model-pill");
const accountAction = document.getElementById("account-action");
const deleteChatButton = document.getElementById("delete-chat-action");
const userName = document.getElementById("user-name");
const userRole = document.getElementById("user-role");
const userAvatar = document.getElementById("user-avatar");
const loginDialog = document.getElementById("login-dialog");
const setupDialog = document.getElementById("setup-dialog");
const setupForm = document.getElementById("setup-form");
const setupError = document.getElementById("setup-error");
const setupSubmit = document.getElementById("setup-submit");
const adminRecoveryDialog = document.getElementById("admin-recovery-dialog");
const adminRecoveryForm = document.getElementById("admin-recovery-form");
const adminRecoveryError = document.getElementById("admin-recovery-error");
const adminRecoverySubmit = document.getElementById("admin-recovery-submit");
const loginForm = document.getElementById("login-form");
const loginError = document.getElementById("login-error");
const loginSubmit = document.getElementById("login-submit");
const newChatButton = document.getElementById("new-chat");
const conversationList = document.getElementById("conversation-list");
const mobileConversations = document.getElementById("mobile-conversations");
const chatThread = document.getElementById("chat-thread");
const chatInput = document.getElementById("chat-input");
const chatForm = document.getElementById("chat-form");
const sendButton = document.getElementById("send-message");
const webSearchToggle = document.getElementById("chat-web-search");
const chatHint = document.getElementById("chat-hint");
const settingsButton = document.getElementById("settings-button");
const settingsDialog = document.getElementById("settings-dialog");
const adminTools = document.getElementById("admin-tools");
const adminLink = document.getElementById("admin-link");
const adminView = document.getElementById("admin-view");
const adminPersonaTools = document.getElementById("admin-persona-tools");
const adminIdentityTools = document.getElementById("admin-identity-tools");
const memoriesLink = document.getElementById("memories-link");
const documentsLink = document.getElementById("documents-link");
const chatLink = document.getElementById("chat-link");
const chatView = document.querySelector(".welcome");
const documentsView = document.getElementById("documents-view");
const memoriesView = document.getElementById("memories-view");
const researchLink = document.getElementById("research-link");
const researchView = document.getElementById("research-view");
const updateApprovalsLink = document.getElementById("update-approvals-link");
const updateApprovalsView = document.getElementById("update-approvals-view");
const sharedDocumentTools = document.getElementById("shared-document-tools");
let currentUser = null;
let currentConversationId = null;
let customerUpdateApprovalsRequestSequence = 0;
let sendingMessage = false;

// Mobile navigation is a keyboard-accessible drawer; the desktop sidebar stays in normal flow.
const mobileBrand = document.querySelector(".mobile-brand");
const sidebar = document.getElementById("sidebar");
const mainPanel = document.querySelector(".main-panel");
const sidebarBackdrop = document.getElementById("sidebar-backdrop");
const mobileNavClose = document.getElementById("mobile-nav-close");
const mobileNavQuery = window.matchMedia("(max-width: 720px)");

function syncMobileNavigation() {
  const mobile = mobileNavQuery.matches;
  if (!mobile) sidebar.classList.remove("mobile-open");
  const open = mobile && sidebar.classList.contains("mobile-open");
  sidebar.inert = mobile && !open;
  mainPanel.inert = open;
  document.body.classList.toggle("mobile-nav-open", open);
  if (mobile) {
    sidebar.setAttribute("aria-hidden", String(!open));
    mainPanel.setAttribute("aria-hidden", String(open));
  } else {
    sidebar.removeAttribute("aria-hidden");
    mainPanel.removeAttribute("aria-hidden");
  }
  sidebarBackdrop.hidden = !open;
  mobileBrand.setAttribute("aria-expanded", String(open));
  mobileBrand.setAttribute("aria-label", open ? "Close navigation menu" : "Open navigation menu");
}

function closeMobileNavigation(restoreFocus = true) {
  sidebar.classList.remove("mobile-open");
  syncMobileNavigation();
  if (restoreFocus && mobileNavQuery.matches) mobileBrand.focus();
}

function openMobileNavigation() {
  if (!mobileNavQuery.matches) return;
  sidebar.classList.add("mobile-open");
  syncMobileNavigation();
  sidebar.querySelector(".nav-link")?.focus();
}

mobileBrand.addEventListener("click", () => {
  if (sidebar.classList.contains("mobile-open")) closeMobileNavigation();
  else openMobileNavigation();
});
sidebarBackdrop.addEventListener("click", () => closeMobileNavigation());
mobileNavClose.addEventListener("click", () => closeMobileNavigation());
sidebar.querySelectorAll(".nav-link").forEach((link) => {
  link.addEventListener("click", () => closeMobileNavigation());
});
sidebar.addEventListener("click", (event) => {
  if (event.target.closest("#new-chat, #conversation-list button")) {
    closeMobileNavigation(false);
    chatInput.focus();
  }
});
document.addEventListener("keydown", (event) => {
  if (!mobileNavQuery.matches || !sidebar.classList.contains("mobile-open")) return;
  if (event.key === "Escape") {
    event.preventDefault();
    closeMobileNavigation();
    return;
  }
  if (event.key !== "Tab") return;
  const focusable = Array.from(sidebar.querySelectorAll(
    'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled])'
  ));
  if (!focusable.length) {
    event.preventDefault();
    return;
  }
  const first = focusable[0];
  const last = focusable[focusable.length - 1];
  if (event.shiftKey && document.activeElement === first) {
    event.preventDefault();
    last.focus();
  } else if (!event.shiftKey && document.activeElement === last) {
    event.preventDefault();
    first.focus();
  }
});
if (typeof mobileNavQuery.addEventListener === "function") {
  mobileNavQuery.addEventListener("change", syncMobileNavigation);
} else {
  mobileNavQuery.addListener(syncMobileNavigation);
}
syncMobileNavigation();


// Keep destructive chat controls disabled unless an owned conversation is selected.
function syncDeleteChatButton() {
  deleteChatButton.disabled = !currentUser || !currentConversationId || sendingMessage;
}

// Search results are external data. Only create clickable links for absolute HTTP(S) URLs.
function safeExternalUrl(value) {
  if (typeof value !== "string") return null;
  try {
    const parsed = new URL(value);
    if (!["http:", "https:"].includes(parsed.protocol) || !parsed.hostname) return null;
    if (parsed.username || parsed.password) return null;
    return parsed.href;
  } catch {
    return null;
  }
}

// Service status is informational; readiness is checked by the server's /readyz endpoint.
async function refreshStatus() {
  try {
    const response = await fetch("/readyz", { headers: { Accept: "application/json" } });
    const result = await response.json();

    if (response.ok && result.status === "ready") {
      connection.className = "connection ready";
      connection.lastElementChild.textContent = "Local model ready";
      modelTitle.textContent = "Your local AI is ready";
      modelDescription.textContent = result.model + " is installed and responding.";
      modelPill.textContent = "Ready";
      modelPill.className = "status-pill ready";
      return;
    }

    if (result.status === "model_missing") {
      connection.className = "connection error";
      connection.lastElementChild.textContent = "Model not installed";
      modelTitle.textContent = "The model still needs setting up";
      modelDescription.textContent = "Orinoco is running, but " + result.model + " is not installed yet.";
      modelPill.textContent = "Model missing";
      modelPill.className = "status-pill error";
      return;
    }

    throw new Error("Local model service is not ready");
  } catch {
    connection.className = "connection error";
    connection.lastElementChild.textContent = "Model service unavailable";
    modelTitle.textContent = "Still getting things ready";
    modelDescription.textContent = "Orinoco cannot reach its local model service yet.";
    modelPill.textContent = "Offline";
    modelPill.className = "status-pill error";
  }
}

// Apply the authenticated/anonymous UI state and clear account-specific content on sign-out.
function showAccount(user) {
  customerUpdateApprovalsRequestSequence += 1;
  const accountChanged = currentUser?.id !== user?.id;
  if (accountChanged) {
    document.getElementById("update-approval-list").replaceChildren();
    const approvalCount = document.getElementById("update-approval-count");
    approvalCount.textContent = "";
    approvalCount.hidden = true;
    const approvalFeedback = document.getElementById("update-approval-feedback");
    approvalFeedback.textContent = "";
    approvalFeedback.hidden = true;
    approvalFeedback.className = "settings-feedback";
  }
  currentUser = user;
  if (user) {
    settingsButton.disabled = false;
    adminLink.hidden = user.role !== "admin";
    adminTools.hidden = user.role !== "admin";
    adminPersonaTools.hidden = user.role !== "admin";
    adminIdentityTools.hidden = user.role !== "admin";
    sharedDocumentTools.hidden = user.role !== "admin";
    memoriesLink.classList.remove("unavailable");
    memoriesLink.setAttribute("aria-disabled", "false");
    documentsLink.classList.remove("unavailable");
    documentsLink.setAttribute("aria-disabled", "false");
    researchLink.classList.remove("unavailable");
    researchLink.setAttribute("aria-disabled", "false");
    updateApprovalsLink.hidden = false;
    userName.textContent = user.username;
    userRole.textContent = user.role === "admin" ? "Administrator" : "Standard account";
    userAvatar.textContent = user.username.charAt(0).toUpperCase();
    accountAction.textContent = "Sign out";
    accountAction.dataset.authenticated = "true";
    newChatButton.disabled = false;
    chatInput.disabled = false;
    sendButton.disabled = false;
    webSearchToggle.disabled = false;
    chatInput.placeholder = "Message Orinoco…";
    chatHint.textContent = "Your conversation is private and saved to your account.";
    syncDeleteChatButton();
  } else {
    settingsButton.disabled = true;
    adminLink.hidden = true;
    adminTools.hidden = true;
    adminPersonaTools.hidden = true;
    adminIdentityTools.hidden = true;
    sharedDocumentTools.hidden = true;
    memoriesLink.classList.add("unavailable");
    memoriesLink.setAttribute("aria-disabled", "true");
    documentsLink.classList.add("unavailable");
    documentsLink.setAttribute("aria-disabled", "true");
    researchLink.classList.add("unavailable");
    researchLink.setAttribute("aria-disabled", "true");
    updateApprovalsLink.hidden = true;
    userName.textContent = "Not signed in";
    userRole.textContent = "Your private workspace";
    userAvatar.textContent = "?";
    accountAction.textContent = "Sign in";
    delete accountAction.dataset.authenticated;
    newChatButton.disabled = true;
    chatInput.disabled = true;
    sendButton.disabled = true;
    webSearchToggle.disabled = true;
    webSearchToggle.checked = false;
    chatInput.placeholder = "Sign in to start a private conversation…";
    chatHint.textContent = "Sign in to start a private conversation. Your chats are saved to your own account.";
    currentConversationId = null;
    syncDeleteChatButton();
    showChatView();
    clearThread();
    conversationList.replaceChildren();
    mobileConversations.replaceChildren(new Option("Recent chats", ""));
    document.getElementById("private-document-list").replaceChildren();
    document.getElementById("shared-document-list").replaceChildren();
  }
}

function clearThread() {
  chatThread.replaceChildren();
  const empty = document.createElement("div");
  empty.className = "chat-empty";
  const spark = document.createElement("span");
  spark.className = "empty-spark";
  spark.textContent = "✳";
  spark.setAttribute("aria-hidden", "true");
  const heading = document.createElement("strong");
  heading.textContent = "Your next idea starts here.";
  const description = document.createElement("span");
  description.textContent = "Ask Orinoco a question, or just say hello.";
  empty.append(spark, heading, description);
  chatThread.append(empty);
}

function appendMessage(role, content, state = "") {
  const empty = chatThread.querySelector(".chat-empty");
  if (empty) empty.remove();

  const message = document.createElement("div");
  message.className = "chat-message " + role + (state ? " " + state : "");
  const label = document.createElement("span");
  label.className = "chat-message-role";
  label.textContent = state === "notice" ? "MEMORY" : (role === "user" ? "You" : "Orinoco");
  const body = document.createElement("div");
  body.className = "chat-message-body";
  body.textContent = content;
  message.append(label, body);
  chatThread.append(message);
  chatThread.scrollTop = chatThread.scrollHeight;
  return message;
}


function appendResearchMessage(answer, sources, businessSources = [], originalQuestion = null, conversationId = null, allowDeeper = true) {
  const message = appendMessage("assistant", answer);
  const body = message.querySelector(".chat-message-body");
  const combined = [
    ...(Array.isArray(sources) ? sources : []),
    ...(Array.isArray(businessSources) ? businessSources : []),
  ];
  if (!body) return message;

  if (combined.length) {
  const heading = document.createElement("strong");
  heading.textContent = "Sources and business links";
  const list = document.createElement("ul");
  list.className = "research-source-list";

  for (const source of combined.slice(0, 8)) {
    if (!source || typeof source.title !== "string" || typeof source.url !== "string") continue;
    let url;
    try {
      url = new URL(source.url);
    } catch {
      continue;
    }
    const isBusinessSource = source.source_type === "website" || source.source_type === "whmcs";
    if (
      !["https:", "http:"].includes(url.protocol)
      || (isBusinessSource && url.protocol !== "https:")
      || url.username
      || url.password
    ) continue;

    const item = document.createElement("li");
    const link = document.createElement("a");
    link.href = url.href;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.textContent = source.title.slice(0, 240);
    item.append(link);
    if (source.source_type === "whmcs") {
      const label = document.createElement("span");
      label.className = "research-source-date";
      label.textContent = " — WHMCS product/order page";
      item.append(label);
    } else if (source.source_type === "website") {
      const label = document.createElement("span");
      label.className = "research-source-date";
      label.textContent = " — business website";
      item.append(label);
    }
    if (typeof source.published_date === "string" && source.published_date.trim()) {
      const date = document.createElement("span");
      date.className = "research-source-date";
      date.textContent = " — published/updated " + source.published_date.slice(0, 80);
      item.append(date);
    }
    list.append(item);
  }

  if (list.childElementCount) {
    body.append(document.createElement("br"), heading, list);
  }
  }

  if (allowDeeper && typeof originalQuestion === "string" && originalQuestion
      && Number.isInteger(conversationId) && conversationId > 0) {
    const action = document.createElement("button");
    action.type = "button";
    action.className = "deeper-answer-action";
    action.textContent = "Give me a deeper answer · Gofyn am ateb manylach";
    action.addEventListener("click", () => requestDeeperAnswer(action, originalQuestion, conversationId));
    body.append(document.createElement("br"), action);
  }
  return message;
}

async function requestDeeperAnswer(action, question, conversationId) {
  if (sendingMessage || action.disabled || accountAction.dataset.authenticated !== "true") return;
  sendingMessage = true;
  action.disabled = true;
  action.textContent = "Preparing a deeper answer… · Yn paratoi ateb manylach…";
  syncDeleteChatButton();
  sendButton.disabled = true;
  chatInput.disabled = true;
  const pending = appendMessage("assistant", "Orinoco is preparing a more detailed answer… · Mae Orinoco yn paratoi ateb manylach…", "pending");

  try {
    const csrf = await getCsrfToken();
    const response = await fetch("/api/chat", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-CSRF-Token": csrf,
      },
      body: JSON.stringify({
        message: question,
        conversation_id: conversationId,
        web_search: webSearchToggle.checked,
        deeper_answer: true,
      }),
    });
    const result = await response.json();
    pending.remove();
    if (!response.ok) {
      if (response.status === 401) showAccount(null);
      throw new Error(result.detail || "Orinoco could not prepare a deeper answer.");
    }
    currentConversationId = result.conversation_id;
    appendResearchMessage(result.assistant_message, result.web_sources, result.business_sources, null, null, false);
    await refreshConversations();
  } catch (error) {
    pending.remove();
    appendMessage("assistant", error.message || "Could not prepare a deeper answer. Your original answer is still available.", "error");
    action.disabled = false;
    action.textContent = "Try a deeper answer again · Rhoi cynnig arall ar ateb manylach";
  } finally {
    sendingMessage = false;
    syncDeleteChatButton();
    chatInput.disabled = accountAction.dataset.authenticated !== "true";
    sendButton.disabled = chatInput.disabled;
    chatInput.focus();
  }
}

// Conversation list and history are always fetched from account-scoped API endpoints.
async function refreshConversations() {
  if (accountAction.dataset.authenticated !== "true") return;
  try {
    const response = await fetch("/api/conversations", { headers: { Accept: "application/json" } });
    if (!response.ok) return;
    const result = await response.json();
    conversationList.replaceChildren();
    mobileConversations.replaceChildren(new Option("Recent chats", ""));

    if (!result.conversations.length) {
      const empty = document.createElement("div");
      empty.className = "conversation-empty";
      empty.textContent = "No saved chats yet.";
      conversationList.append(empty);
      return;
    }

    for (const item of result.conversations) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "conversation-item" +
        (item.id === currentConversationId ? " active" : "");
      button.textContent = item.title;
      button.title = item.title;
      button.addEventListener("click", () => loadConversation(item.id));
      conversationList.append(button);
      const option = new Option(item.title, String(item.id));
      if (item.id === currentConversationId) option.selected = true;
      mobileConversations.add(option);
    }
  } catch {
    conversationList.replaceChildren();
  }
}

async function loadConversation(id) {
  try {
    const response = await fetch("/api/conversations/" + encodeURIComponent(id), {
      headers: { Accept: "application/json" },
    });
    if (!response.ok) throw new Error("Could not load that conversation.");
    const conversation = await response.json();
    currentConversationId = conversation.id;
    syncDeleteChatButton();
    chatThread.replaceChildren();
    for (const message of conversation.messages) {
      appendMessage(message.role, message.content);
    }
    if (!conversation.messages.length) clearThread();
    await refreshConversations();
  } catch (error) {
    appendMessage("assistant", error.message || "Could not load that conversation.", "error");
  }
}

// Customer-facing review of proposed game-server updates. Decisions are consent only;
// this interface never starts an update or contacts the Game Panel.
function showUpdateApprovalsView() {
  if (!currentUser) { loginDialog.showModal(); return; }
  chatView.hidden = true;
  documentsView.hidden = true;
  memoriesView.hidden = true;
  researchView.hidden = true;
  updateApprovalsView.hidden = false;
  adminView.hidden = true;
  setActiveNavigation(updateApprovalsLink);
  loadCustomerUpdateApprovals();
}

function appendApprovalField(parent, label, value) {
  if (value === null || value === undefined || value === "") return;
  const field = document.createElement("div");
  field.className = "update-approval-field";
  const heading = document.createElement("strong");
  heading.textContent = label;
  const detail = document.createElement("span");
  detail.textContent = Array.isArray(value) ? value.join(", ") : String(value);
  field.append(heading, detail);
  parent.append(field);
}

function appendApprovalSource(parent, label, value) {
  if (!value) return;
  try {
    const url = new URL(value);
    if (url.protocol !== "https:" && url.protocol !== "http:") return;
    const link = document.createElement("a");
    link.href = url.href;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.textContent = label;
    parent.append(link);
  } catch { /* Omit invalid provenance instead of rendering an unsafe link. */ }
}

function formatApprovalDowntime(seconds) {
  if (!Number.isInteger(seconds) || seconds < 0) return "Not specified";
  if (seconds < 60) return seconds + " seconds";
  const minutes = Math.round(seconds / 60);
  return minutes + (minutes === 1 ? " minute" : " minutes");
}

function renderCustomerUpdateApprovals(approvals) {
  const list = document.getElementById("update-approval-list");
  const count = document.getElementById("update-approval-count");
  list.replaceChildren();
  count.hidden = !approvals.length;
  count.textContent = String(approvals.length);
  if (!approvals.length) {
    const empty = document.createElement("p");
    empty.className = "conversation-empty";
    empty.textContent = "There are no update proposals waiting for your decision.";
    list.append(empty);
    return;
  }
  for (const approval of approvals) {
    const card = document.createElement("article");
    card.className = "update-approval-card";
    const heading = document.createElement("div");
    heading.className = "update-approval-heading";
    const title = document.createElement("h3");
    title.textContent = [approval.game, approval.software].filter(Boolean).join(" · ") || "Game-server update";
    const versions = document.createElement("p");
    versions.className = "update-approval-version";
    versions.textContent = (approval.installed_version || "Unknown installed version") + " → " +
      (approval.target_version || "Unknown target version");
    heading.append(title, versions);
    card.append(heading);

    const fields = document.createElement("div");
    fields.className = "update-approval-fields";
    appendApprovalField(fields, "Compatibility", approval.compatibility);
    appendApprovalField(fields, "Preservation scope", approval.preservation_scope);
    appendApprovalField(fields, "Backup required", approval.backup_required ? "Yes — before any update" : "Not specified");
    appendApprovalField(fields, "Rollback", approval.rollback_available ? (approval.rollback_method || "Available") : "Not confirmed");
    appendApprovalField(fields, "Expected downtime", formatApprovalDowntime(approval.expected_downtime_seconds));
    if (approval.expires_at) appendApprovalField(fields, "Decision deadline", new Date(approval.expires_at).toLocaleString());
    card.append(fields);

    const sources = document.createElement("div");
    sources.className = "update-approval-sources";
    appendApprovalSource(sources, "Release information", approval.release_source);
    appendApprovalSource(sources, "Compatibility evidence", approval.compatibility_source);
    if (sources.childElementCount) card.append(sources);

    const note = document.createElement("p");
    note.className = "update-approval-card-note";
    note.textContent = "Your decision applies only to this proposal. Approving does not start the update; backup verification and a separate authorised execution step are still required.";
    card.append(note);

    const actions = document.createElement("div");
    actions.className = "update-approval-actions";
    const decline = document.createElement("button");
    decline.type = "button";
    decline.className = "update-approval-decline";
    decline.textContent = "Decline proposal";
    const approve = document.createElement("button");
    approve.type = "button";
    approve.className = "login-submit";
    approve.textContent = "Approve proposal";
    decline.addEventListener("click", () => decideCustomerUpdateApproval(approval.approval_id, false, decline, approve));
    approve.addEventListener("click", () => decideCustomerUpdateApproval(approval.approval_id, true, approve, decline));
    actions.append(decline, approve);
    card.append(actions);
    list.append(card);
  }
}

async function loadCustomerUpdateApprovals() {
  const requestUser = currentUser;
  if (!requestUser) return;
  const requestSequence = ++customerUpdateApprovalsRequestSequence;
  const list = document.getElementById("update-approval-list");
  const feedback = document.getElementById("update-approval-feedback");
  list.replaceChildren();
  const loading = document.createElement("p");
  loading.className = "conversation-empty";
  loading.textContent = "Checking for update proposals…";
  list.append(loading);
  feedback.hidden = true;
  try {
    const response = await fetch("/api/game-server-updates/approvals", { headers: { Accept: "application/json" } });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || "Could not load update proposals.");
    if (currentUser !== requestUser || requestSequence !== customerUpdateApprovalsRequestSequence) return;
    renderCustomerUpdateApprovals(Array.isArray(result.approvals) ? result.approvals : []);
  } catch (error) {
    if (currentUser !== requestUser || requestSequence !== customerUpdateApprovalsRequestSequence) return;
    list.replaceChildren();
    const message = document.createElement("p");
    message.className = "conversation-empty";
    message.textContent = error.message || "Could not load update proposals.";
    list.append(message);
  }
}

async function decideCustomerUpdateApproval(approvalId, approve, primaryButton, secondaryButton) {
  const decisionUser = currentUser;
  if (!decisionUser) return;
  const confirmation = approve
    ? "Approve this exact update proposal? This records your consent only. It will NOT start an update."
    : "Decline this update proposal? Your decision will be recorded and no server changes will be made.";
  if (!window.confirm(confirmation)) return;
  primaryButton.disabled = true;
  secondaryButton.disabled = true;
  const feedback = document.getElementById("update-approval-feedback");
  try {
    const csrf = await getCsrfToken();
    const response = await fetch("/api/game-server-updates/approvals/" + encodeURIComponent(approvalId) + "/decision", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
      body: JSON.stringify({ approve }),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || "Could not record your decision.");
    if (currentUser !== decisionUser) return;
    await loadCustomerUpdateApprovals();
    if (currentUser !== decisionUser) return;
    feedback.textContent = result.message || "Your decision has been recorded.";
    feedback.className = "settings-feedback";
    feedback.hidden = false;
  } catch (error) {
    if (currentUser !== decisionUser) return;
    feedback.textContent = error.message || "Could not record your decision.";
    feedback.className = "settings-feedback error";
    feedback.hidden = false;
    primaryButton.disabled = false;
    secondaryButton.disabled = false;
  }
}


// All browser mutations obtain a session-bound CSRF token before sending a request.
async function getCsrfToken() {
  const response = await fetch("/api/auth/csrf", { headers: { Accept: "application/json" } });
  if (!response.ok) throw new Error("Could not start a secure session. Refresh and try again.");
  const result = await response.json();
  return result.csrf_token;
}

async function refreshAccount() {
  try {
    const response = await fetch("/api/auth/me", { headers: { Accept: "application/json" } });
    const result = await response.json();
    showAccount(result.authenticated ? result.user : null);
    if (result.authenticated) await refreshConversations();
  } catch {
    showAccount(null);
  }
}

// Sign-in and sign-out flows. The server remains authoritative for session validity.
accountAction.addEventListener("click", async () => {
  if (accountAction.dataset.authenticated === "true") {
    try {
      const csrf = await getCsrfToken();
      const response = await fetch("/api/auth/logout", {
        method: "POST",
        headers: { "X-CSRF-Token": csrf },
      });
      if (!response.ok) throw new Error("Sign-out failed");
      showAccount(null);
    } catch {
      window.alert("Orinoco could not sign you out. Please refresh and try again.");
    }
    return;
  }

  loginError.hidden = true;
  loginError.textContent = "";
  loginForm.reset();
  loginDialog.showModal();
  document.getElementById("login-username").focus();
});

document.getElementById("login-cancel").addEventListener("click", () => loginDialog.close());

document.getElementById("admin-recovery-open").addEventListener("click", () => {
  loginDialog.close();
  adminRecoveryError.hidden = true;
  adminRecoveryForm.reset();
  adminRecoveryDialog.showModal();
  document.getElementById("admin-recovery-token").focus();
});

document.getElementById("admin-recovery-cancel").addEventListener("click", () => {
  adminRecoveryDialog.close();
});

adminRecoveryForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  adminRecoveryError.hidden = true;
  adminRecoverySubmit.disabled = true;
  adminRecoverySubmit.textContent = "Recovering access…";
  const newPassword = document.getElementById("admin-recovery-password").value;
  const confirmation = document.getElementById("admin-recovery-password-confirm").value;
  if (newPassword !== confirmation) {
    adminRecoveryError.textContent = "The passwords do not match.";
    adminRecoveryError.hidden = false;
    adminRecoverySubmit.disabled = false;
    adminRecoverySubmit.textContent = "Reset administrator password";
    return;
  }

  try {
    const csrf = await getCsrfToken();
    const response = await fetch("/api/auth/recover-admin", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-CSRF-Token": csrf,
      },
      body: JSON.stringify({
        token: document.getElementById("admin-recovery-token").value,
        username: document.getElementById("admin-recovery-username").value,
        new_password: newPassword,
      }),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || "Administrator recovery failed.");
    adminRecoveryForm.reset();
    adminRecoveryDialog.close();
    showAccount(result.user);
    await refreshConversations();
  } catch (error) {
    adminRecoveryError.textContent = error.message || "Administrator recovery failed.";
    adminRecoveryError.hidden = false;
  } finally {
    adminRecoverySubmit.disabled = false;
    adminRecoverySubmit.textContent = "Reset administrator password";
  }
});


document.getElementById("setup-cancel").addEventListener("click", () => setupDialog.close());

async function checkFirstRunSetup() {
  try {
    const response = await fetch("/api/auth/setup-status", { headers: { Accept: "application/json" } });
    if (!response.ok) return;
    const status = await response.json();
    if (!status.setup_required) return;
    setupDialog.showModal();
    if (!status.bootstrap_enabled) {
      setupError.textContent = "First-run setup is not armed yet. In the Game Panel, set the hidden First Administrator Setup Token variable to a random value of at least 32 characters, then restart Orinoco.";
      setupError.hidden = false;
      setupSubmit.disabled = true;
    }
  } catch {
    // A temporary status-check failure must not prevent the sign-in screen from loading.
  }
}

setupForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  setupError.hidden = true;
  setupSubmit.disabled = true;
  setupSubmit.textContent = "Creating administrator…";
  const password = document.getElementById("setup-password").value;
  const confirmation = document.getElementById("setup-password-confirm").value;
  if (password !== confirmation) {
    setupError.textContent = "The passwords do not match.";
    setupError.hidden = false;
    setupSubmit.disabled = false;
    setupSubmit.textContent = "Create administrator";
    return;
  }

  try {
    const csrf = await getCsrfToken();
    const response = await fetch("/api/auth/bootstrap", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-CSRF-Token": csrf,
      },
      body: JSON.stringify({
        token: document.getElementById("setup-token").value,
        username: document.getElementById("setup-username").value,
        password,
      }),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || "Could not complete first-run setup.");
    setupForm.reset();
    setupDialog.close();
    showAccount(result.user);
    await refreshConversations();
  } catch (error) {
    setupError.textContent = error.message || "Could not complete first-run setup.";
    setupError.hidden = false;
  } finally {
    setupSubmit.disabled = false;
    setupSubmit.textContent = "Create administrator";
  }
});


loginForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  loginError.hidden = true;
  loginSubmit.disabled = true;
  loginSubmit.textContent = "Signing in…";

  try {
    const csrf = await getCsrfToken();
    const response = await fetch("/api/auth/login", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-CSRF-Token": csrf,
      },
      body: JSON.stringify({
        username: document.getElementById("login-username").value,
        password: document.getElementById("login-password").value,
      }),
    });
    const result = await response.json();

    if (!response.ok) {
      throw new Error(result.detail || "Sign-in failed. Please try again.");
    }

    showAccount(result.user);
    loginForm.reset();
    loginDialog.close();
    await refreshConversations();
  } catch (error) {
    loginError.textContent = error.message || "Sign-in failed. Please try again.";
    loginError.hidden = false;
  } finally {
    loginSubmit.disabled = false;
    loginSubmit.textContent = "Sign in";
  }
});

mobileConversations.addEventListener("change", () => {
  const id = Number(mobileConversations.value);
  if (id > 0) loadConversation(id);
});

deleteChatButton.addEventListener("click", async () => {
  if (!currentConversationId || !currentUser || sendingMessage) return;
  if (!window.confirm("Delete this conversation and all its messages from Orinoco? Encrypted backups may retain previous copies until their retention expires.")) return;
  const conversationId = currentConversationId;
  deleteChatButton.disabled = true;
  try {
    const csrf = await getCsrfToken();
    const response = await fetch("/api/conversations/" + encodeURIComponent(conversationId), {
      method: "DELETE",
      headers: { "X-CSRF-Token": csrf, Accept: "application/json" },
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || "Could not delete this conversation.");
    if (currentConversationId === conversationId) {
      currentConversationId = null;
      clearThread();
    }
    await refreshConversations();
  } catch (error) {
    appendMessage("assistant", error.message || "Could not delete this conversation.", "error");
  } finally {
    syncDeleteChatButton();
  }
});

newChatButton.addEventListener("click", () => {
  showChatView();
  currentConversationId = null;
  syncDeleteChatButton();
  clearThread();
  refreshConversations();
  chatInput.focus();
});

// Chat submission is single-flight in this UI; server-side ownership checks remain mandatory.
chatForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const message = chatInput.value.trim();
  if (!message || sendingMessage || accountAction.dataset.authenticated !== "true") return;

  sendingMessage = true;
  syncDeleteChatButton();
  sendButton.disabled = true;
  chatInput.disabled = true;
  appendMessage("user", message);
  chatInput.value = "";
  const pending = appendMessage("assistant", "Orinoco is thinking…", "pending");

  try {
    const csrf = await getCsrfToken();
    const response = await fetch("/api/chat", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-CSRF-Token": csrf,
      },
      body: JSON.stringify({
        message,
        conversation_id: currentConversationId,
        web_search: webSearchToggle.checked,
      }),
    });
    const result = await response.json();
    pending.remove();

    if (!response.ok) {
      if (response.status === 401) showAccount(null);
      throw new Error(result.detail || "Orinoco could not complete that request.");
    }

    currentConversationId = result.conversation_id;
    syncDeleteChatButton();
    appendResearchMessage(result.assistant_message, result.web_sources, result.business_sources, message, currentConversationId);
    if (Array.isArray(result.saved_memories) && result.saved_memories.length) {
      appendMessage("assistant", "I saved a useful note to your personal memories. You can review or delete it in My memories.", "notice");
    }
    await refreshConversations();
  } catch (error) {
    pending.remove();
    const message = error instanceof TypeError
      ? "The connection to Orinoco was interrupted before the reply arrived. Check Recent chats before retrying, as your message may not have been saved."
      : (error.message || "Something went wrong. Please try again.");
    appendMessage("assistant", message, "error");
  } finally {
    sendingMessage = false;
    syncDeleteChatButton();
    chatInput.disabled = accountAction.dataset.authenticated !== "true";
    sendButton.disabled = chatInput.disabled;
    chatInput.focus();
  }
});

chatInput.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey) {
    event.preventDefault();
    chatForm.requestSubmit();
  }
});

clearThread();
refreshStatus();
checkFirstRunSetup();
refreshAccount();



// Main workspace navigation and document-library rendering/upload helpers.
function setActiveNavigation(activeLink) {
  for (const link of [chatLink, memoriesLink, documentsLink, researchLink, updateApprovalsLink, adminLink]) {
    link.classList.toggle("active", link === activeLink);
    if (link === activeLink) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
}

function showChatView() {
  chatView.hidden = false;
  documentsView.hidden = true;
  memoriesView.hidden = true;
  researchView.hidden = true;
  updateApprovalsView.hidden = true;
  adminView.hidden = true;
  setActiveNavigation(chatLink);
}

function showDocumentsView() {
  if (!currentUser) {
    loginDialog.showModal();
    return;
  }
  chatView.hidden = true;
  documentsView.hidden = false;
  memoriesView.hidden = true;
  researchView.hidden = true;
  updateApprovalsView.hidden = true;
  adminView.hidden = true;
  setActiveNavigation(documentsLink);
  loadDocuments();
}

function showMemoriesView() {
  if (!currentUser) {
    loginDialog.showModal();
    return;
  }
  chatView.hidden = true;
  documentsView.hidden = true;
  memoriesView.hidden = false;
  researchView.hidden = true;
  updateApprovalsView.hidden = true;
  adminView.hidden = true;
  setActiveNavigation(memoriesLink);
  loadMemories();
}

function showResearchView() {
  if (!currentUser) {
    loginDialog.showModal();
    return;
  }
  chatView.hidden = true;
  documentsView.hidden = true;
  memoriesView.hidden = true;
  researchView.hidden = false;
  updateApprovalsView.hidden = true;
  adminView.hidden = true;
  setActiveNavigation(researchLink);
}

async function loadAdminAlerts() {
  const summary = document.getElementById("admin-alert-summary");
  const list = document.getElementById("admin-alert-list");
  if (!summary || !list) return;
  summary.textContent = "Checking recent incidents…";
  list.replaceChildren();
  try {
    const response = await fetch("/api/admin/alerts?active_only=false", {
      headers: { Accept: "application/json" },
      credentials: "same-origin",
      cache: "no-store",
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || "Operational alerts are unavailable.");
    const alerts = Array.isArray(result.alerts) ? result.alerts : [];
    const active = alerts.filter(alert => alert.status === "active");
    const recovered = alerts.filter(alert => alert.status === "recovered");
    summary.textContent = active.length
      ? active.length + " active incident" + (active.length === 1 ? "" : "s") + " · " + recovered.length + " recovered"
      : "No active incidents · " + recovered.length + " recently recovered";
    const labels = {
      high_cpu: "Sustained high CPU pressure",
      model_unavailable: "Local AI model unavailable",
      queue_stuck: "Request queue appears stuck",
      request_failed: "Repeated request failures",
      startup_failed: "Service startup failure",
      timeout: "Service timeout",
      unavailable: "Component unavailable",
      degraded: "Component degraded",
    };
    const componentLabels = {
      app: "Application", database: "Database", discord: "Discord",
      llm: "Local AI", model: "Model", performance: "Performance",
      scheduler: "Scheduler", service: "Service", storage: "Storage", web: "Web application",
    };
    for (const alert of alerts) {
      const item = document.createElement("article");
      item.className = "admin-alert-item severity-" + (["info", "warning", "critical"].includes(alert.severity) ? alert.severity : "warning");
      const heading = document.createElement("div");
      heading.className = "admin-alert-title";
      const title = document.createElement("strong");
      title.textContent = labels[alert.alert_code] || "Operational event";
      const status = document.createElement("span");
      status.className = "admin-alert-status " + (alert.status === "active" ? "active" : "recovered");
      status.textContent = alert.status === "active" ? "Active" : "Recovered";
      heading.append(title, status);
      const meta = document.createElement("p");
      const component = componentLabels[alert.component] || "Orinoco component";
      const count = Number.isInteger(alert.occurrence_count) ? alert.occurrence_count : 1;
      meta.textContent = component + " · " + String(alert.severity || "warning").toUpperCase() +
        " · " + count + " occurrence" + (count === 1 ? "" : "s");
      const times = document.createElement("small");
      const date = new Date(alert.last_seen_at);
      times.textContent = Number.isFinite(date.getTime()) ? "Last observed " + date.toLocaleString() : "Observation time unavailable";
      item.append(heading, meta, times);
      if (alert.acknowledged_at) {
        const acknowledged = document.createElement("small");
        const dateAcknowledged = new Date(alert.acknowledged_at);
        acknowledged.textContent = "Acknowledged by administrator #" + alert.acknowledged_by_user_id +
          (Number.isFinite(dateAcknowledged.getTime()) ? " · " + dateAcknowledged.toLocaleString() : "");
        item.append(acknowledged);
      } else if (alert.status === "active") {
        const button = document.createElement("button");
        button.type = "button";
        button.className = "admin-alert-acknowledge";
        button.textContent = "Acknowledge";
        button.addEventListener("click", async () => {
          button.disabled = true;
          button.textContent = "Saving…";
          try {
            const csrf = await getCsrfToken();
            const response = await fetch("/api/admin/alerts/" + encodeURIComponent(alert.alert_key) + "/acknowledge", {
              method: "POST",
              headers: { Accept: "application/json", "X-CSRF-Token": csrf },
            });
            const payload = await response.json();
            if (!response.ok) throw new Error(payload.detail || "Could not acknowledge this alert.");
            await loadAdminAlerts();
          } catch (error) {
            button.disabled = false;
            button.textContent = error.message || "Try again";
          }
        });
        item.append(button);
      }
      list.append(item);
    }
    if (!alerts.length) {
      const empty = document.createElement("p");
      empty.className = "admin-health-empty";
      empty.textContent = "No operational alerts have been recorded.";
      list.append(empty);
    }
  } catch (error) {
    summary.textContent = error.message || "Could not retrieve operational alerts.";
    const retry = document.createElement("p");
    retry.className = "admin-health-empty";
    retry.textContent = "Use Refresh alerts to try again.";
    list.append(retry);
  }
}

function formatHealthBytes(value) {
  if (!Number.isFinite(value) || value < 0) return "";
  const units = ["B", "KiB", "MiB", "GiB", "TiB", "PiB", "EiB"];
  let scaled = value;
  let unit = 0;
  while (scaled >= 1024 && unit < units.length - 1) {
    scaled /= 1024;
    unit += 1;
  }
  return scaled.toFixed(unit === 0 ? 0 : 1) + " " + units[unit];
}

async function loadAdminHealth() {
  const overall = document.getElementById("admin-health-overall");
  const components = document.getElementById("admin-health-components");
  const updated = document.getElementById("admin-health-updated");
  if (!overall || !components || !updated) return;
  overall.replaceChildren();
  components.replaceChildren();
  const indicator = document.createElement("span");
  indicator.className = "admin-health-indicator state-unknown";
  const label = document.createElement("strong");
  label.textContent = "Checking system health…";
  overall.append(indicator, label);
  try {
    const response = await fetch("/api/admin/health", {
      headers: { Accept: "application/json" },
      cache: "no-store",
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || "Health status is unavailable.");
    const states = {
      healthy: "Healthy",
      degraded: "Degraded",
      unhealthy: "Unhealthy",
      unknown: "Unknown",
    };
    const overallState = states[result.status] ? result.status : "unknown";
    indicator.className = "admin-health-indicator state-" + overallState;
    label.textContent = states[overallState];
    const observed = document.createElement("span");
    observed.textContent = result.status === "unknown"
      ? "No recent health observations."
      : (Array.isArray(result.components) ? result.components.length : 0) + " component checks";
    overall.append(indicator, label, observed);

    const componentNames = {
      web: "Web application",
      model_readiness: "Local AI model",
      database: "Database",
      disk_space: "Disk space",
      "worker.discord": "Discord gateway",
      "worker.discord_queue": "Discord request queue",
      "worker.backup_scheduler": "Backup scheduler",
      backup_cycle: "Automatic backup cycle",
      "worker.hosting_monitoring": "Hosting monitor",
      resources: "Container resources",
    };
    const componentStates = {
      healthy: "Healthy",
      degraded: "Degraded",
      unhealthy: "Unhealthy",
      unknown: "Unknown",
    };
    for (const component of (Array.isArray(result.components) ? result.components : [])) {
      const row = document.createElement("article");
      row.className = "admin-health-component";
      const name = document.createElement("strong");
      name.textContent = componentNames[component.name] || "Other monitored component";
      const state = document.createElement("span");
      const stateKey = componentStates[component.status] ? component.status : "unknown";
      state.className = "admin-health-state state-" + stateKey;
      state.textContent = componentStates[stateKey];
      row.append(name, state);
      if (component.name.startsWith("worker.") && Number.isFinite(component.process_age_seconds)) {
        const age = Math.max(0, Math.floor(component.process_age_seconds));
        const hours = Math.floor(age / 3600);
        const minutes = Math.floor((age % 3600) / 60);
        const detail = document.createElement("small");
        detail.textContent = "Current process uptime: " + (hours ? hours + "h " : "") + minutes + "m";
        row.append(detail);
        if (Number.isFinite(component.restart_count_15m)) {
          const restarts = document.createElement("small");
          restarts.textContent = "Restarts in the last 15 minutes: " + Math.max(0, Math.floor(component.restart_count_15m));
          row.append(restarts);
        }
        if (Number.isFinite(component.stable_seconds)) {
          const stable = Math.max(0, Math.floor(component.stable_seconds));
          const stableLabel = document.createElement("small");
          stableLabel.textContent = "Current run stable for: " + (Math.floor(stable / 3600) ? Math.floor(stable / 3600) + "h " : "") + Math.floor((stable % 3600) / 60) + "m";
          row.append(stableLabel);
        }
      }
      if (component.name === "worker.discord_queue" || component.name === "backup_cycle" || component.name === "resources") {
        const metrics = [];
        if (component.name === "worker.discord_queue") {
          if (Number.isFinite(component.queue_depth)) metrics.push("Queue: " + component.queue_depth);
          if (Number.isFinite(component.oldest_wait_seconds)) metrics.push("Oldest wait: " + Math.round(component.oldest_wait_seconds) + "s");
          if (Number.isFinite(component.processing_seconds)) metrics.push("Active request: " + Math.round(component.processing_seconds) + "s");
        } else if (component.name === "backup_cycle") {
          if (Number.isFinite(component.last_success_age_seconds)) {
            metrics.push("Last successful backup: " + Math.floor(component.last_success_age_seconds / 3600) + "h ago");
          } else {
            metrics.push("No verified successful backup recorded");
          }
          if (Number.isFinite(component.last_attempt_age_seconds)) {
            metrics.push("Last attempt: " + Math.floor(component.last_attempt_age_seconds / 3600) + "h ago");
          }
        } else {
          if (Number.isFinite(component.cpu_capacity)) {
            metrics.push("CPU allocation: " + component.cpu_capacity.toFixed(2).replace(/\.?0+$/, "") + " cores");
          } else if (Number.isInteger(component.cpu_count)) metrics.push("CPU allocation: " + component.cpu_count);
          if (Number.isFinite(component.cpu_usage_percent)) {
            metrics.push("CPU usage: " + component.cpu_usage_percent.toFixed(1) + "%");
          }
          if (Number.isFinite(component.memory_current_bytes) && Number.isFinite(component.memory_limit_bytes)) {
            const memory = "Memory: " + formatHealthBytes(component.memory_current_bytes) +
              " / " + formatHealthBytes(component.memory_limit_bytes);
            const available = Number.isFinite(component.memory_available_bytes)
              ? " (" + formatHealthBytes(component.memory_available_bytes) + " available)"
              : "";
            metrics.push(memory + available);
          }
        }
        if (metrics.length) {
          const detail = document.createElement("small");
          detail.textContent = metrics.join(" · ");
          row.append(detail);
        }
      }
      components.append(row);
    }
    if (!components.childElementCount) {
      const empty = document.createElement("p");
      empty.className = "admin-health-empty";
      empty.textContent = "No component observations have been recorded yet.";
      components.append(empty);
    }
    const historyContainer = document.getElementById("admin-health-history");
    if (historyContainer) {
      historyContainer.replaceChildren();
      const history = (Array.isArray(result.resource_history) ? result.resource_history : [])
        .filter(sample => {
          const date = new Date(sample.observed_at);
          return Number.isFinite(date.getTime()) && date.getTime() <= Date.now()
            && date.getTime() >= Date.now() - 24 * 60 * 60 * 1000;
        }).slice(-144);
      const series = [
        { label: "CPU utilisation", value: sample => Number.isFinite(sample.cpu_usage_percent) ? sample.cpu_usage_percent : null },
        { label: "Memory utilisation", value: sample => (
          Number.isFinite(sample.memory_current_bytes) && Number.isFinite(sample.memory_limit_bytes)
          && sample.memory_limit_bytes > 0
        ) ? sample.memory_current_bytes / sample.memory_limit_bytes * 100 : null },
      ];
      if (!history.length) {
        const emptyHistory = document.createElement("p");
        emptyHistory.className = "admin-health-empty";
        emptyHistory.textContent = "Resource history will build as the watchdog records one sample every 10 minutes.";
        historyContainer.append(emptyHistory);
      } else {
        const caption = document.createElement("p");
        caption.className = "admin-health-history-caption";
        caption.textContent = history.length + " samples · up to 24 hours retained";
        historyContainer.append(caption);
        for (const metric of series) {
          const row = document.createElement("div");
          row.className = "admin-health-history-series";
          const heading = document.createElement("strong");
          heading.textContent = metric.label;
          const bars = document.createElement("div");
          bars.className = "admin-health-history-bars";
          bars.setAttribute("role", "img");
          bars.setAttribute("aria-label", metric.label + " over the last 24 hours");
          for (const sample of history) {
            const value = metric.value(sample);
            const bar = document.createElement("span");
            const date = new Date(sample.observed_at);
            bar.className = "admin-health-history-bar" + (value === null ? " missing" : "");
            if (value !== null && Number.isFinite(value)) {
              const bounded = Math.max(0, Math.min(100, value));
              bar.style.height = Math.max(2, bounded) + "%";
              bar.title = date.toLocaleString() + " · " + bounded.toFixed(1) + "%";
            } else {
              bar.style.height = "2%";
              bar.title = date.toLocaleString() + " · unavailable";
            }
            bars.append(bar);
          }
          row.append(heading, bars);
          historyContainer.append(row);
        }
      }
    }
    const timestamp = typeof result.observed_at === "string" ? new Date(result.observed_at) : null;
    updated.textContent = timestamp && Number.isFinite(timestamp.getTime())
      ? "Last watchdog aggregation: " + timestamp.toLocaleString() + ". Checks older than 90 seconds are marked unknown."
      : "Watchdog timestamp unavailable. Checks older than 90 seconds are marked unknown.";
  } catch (error) {
    indicator.className = "admin-health-indicator state-unknown";
    label.textContent = "Health unavailable";
    const detail = document.createElement("span");
    detail.textContent = error.message || "Could not retrieve health status.";
    overall.append(indicator, label, detail);
    updated.textContent = "The administrator health endpoint could not be read.";
  }
}

async function loadAdminModules() {
  const list = document.getElementById("admin-module-list");
  const feedback = document.getElementById("admin-module-feedback");
  if (!list) return;
  list.replaceChildren();
  feedback.hidden = true;
  try {
    const response = await fetch("/api/admin/modules", { headers: { Accept: "application/json" } });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || "Could not load module status.");
    const modules = Array.isArray(result.modules) ? result.modules : [];
    const counts = modules.reduce((summary, moduleInfo) => {
      const state = ["enabled", "disabled", "needs_configuration", "not_implemented"].includes(moduleInfo.state)
        ? moduleInfo.state : "unknown";
      summary[state] = (summary[state] || 0) + 1;
      return summary;
    }, {});
    const summary = document.createElement("p");
    summary.className = "admin-module-summary";
    summary.textContent = `${counts.enabled || 0} ready · ${counts.needs_configuration || 0} need setup · ${counts.disabled || 0} disabled · ${counts.not_implemented || 0} not implemented`;
    list.append(summary);
    for (const moduleInfo of modules) {
      const item = document.createElement("article");
      item.className = "admin-module-item";
      const copy = document.createElement("div");
      const name = document.createElement("strong");
      name.textContent = moduleInfo.name || "Unnamed feature";
      const description = document.createElement("p");
      description.textContent = moduleInfo.description || "No description is available.";
      const control = document.createElement("p");
      control.className = "admin-module-control";
      control.textContent = `Managed in: ${moduleInfo.control_plane || "Orinoco administrator settings"}`;
      const state = document.createElement("span");
      const knownStates = {
        enabled: "Configured · enabled",
        disabled: "Disabled in configuration",
        needs_configuration: "Enabled · setup required",
        not_implemented: "Not implemented",
      };
      const stateKey = knownStates[moduleInfo.state] ? moduleInfo.state : "unknown";
      state.className = "admin-module-state state-" + stateKey;
      state.textContent = knownStates[stateKey] || "Status unavailable";
      copy.append(name, description, control);
      if (moduleInfo.requires_restart) {
        const restart = document.createElement("p");
        restart.className = "admin-module-restart";
        restart.textContent = "Configuration changes require an Orinoco restart.";
        copy.append(restart);
      }
      item.append(copy, state);
      list.append(item);
    }
    if (!modules.length) {
      const empty = document.createElement("p");
      empty.className = "admin-module-summary";
      empty.textContent = "No optional feature status is currently available.";
      list.append(empty);
    }
    feedback.textContent = "This is configuration readiness only, not a live worker-health check. Use the control location shown on each feature; deployment-level values remain in the selected game server installation definition.";
    feedback.hidden = false;
  } catch (error) {
    feedback.textContent = error.message || "Could not load module status.";
    feedback.hidden = false;
  }
}
function getHostWorkerHeartbeatOrigin() {
  const input = document.getElementById("host-worker-heartbeat-url");
  const value = input instanceof HTMLInputElement ? input.value.trim() : "";
  if (!value) return null;
  try {
    const url = new URL(value);
    if (
      url.protocol !== "https:" ||
      !url.hostname ||
      url.username ||
      url.password ||
      (url.pathname !== "" && url.pathname !== "/") ||
      url.search ||
      url.hash ||
      url.hostname.toLowerCase() === window.location.hostname.toLowerCase()
    ) return null;
    return url.origin;
  } catch {
    return null;
  }
}

function renderHostWorkerTestRun(container, status, completedAt, checks, runId, correlationId, hostId) {
  container.replaceChildren();
  const heading = document.createElement("strong");
  heading.textContent = status === "passed" ? "Latest Test Centre evidence: passed" :
    status === "failed" ? "Latest Test Centre evidence: failed" : "Test Centre evidence not yet run";
  container.append(heading);
  if (completedAt) {
    const timestamp = document.createElement("small");
    const date = new Date(completedAt);
    timestamp.textContent = Number.isFinite(date.getTime()) ? "Completed " + date.toLocaleString() : "Completion time unavailable";
    container.append(timestamp);
  }
  if (runId || correlationId) {
    const reference = document.createElement("small");
    reference.textContent = "Run " + String(runId || "unknown") + " · Correlation " + String(correlationId || "unknown");
    container.append(reference);
  }
  if (!Array.isArray(checks) || !checks.length) {
    const empty = document.createElement("p");
    empty.textContent = "No recorded check results.";
    container.append(empty);
    return;
  }
  const list = document.createElement("ul");
  for (const check of checks) {
    const item = document.createElement("li");
    item.textContent = (check.status === "passed" ? "PASS" : "FAIL") + " — " +
      String(check.check_id || "unknown check") + ": " + String(check.message || "No explanation recorded.");
    list.append(item);
  }
  container.append(list);
  if (runId) {
    const downloadButton = document.createElement("button");
    downloadButton.type = "button";
    downloadButton.className = "dialog-cancel";
    downloadButton.textContent = "Download evidence";
    downloadButton.addEventListener("click", () => {
      const evidence = {
        schema_version: 1,
        evidence_type: "orinoco_host_worker_test_centre",
        host_id: hostId || null,
        run_id: runId,
        correlation_id: correlationId || null,
        status,
        completed_at: completedAt || null,
        checks,
      };
      const blob = new Blob([JSON.stringify(evidence, null, 2)], { type: "application/json" });
      const objectUrl = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = objectUrl;
      link.download = "orinoco-host-worker-test-" + String(runId) + ".json";
      document.body.append(link);
      link.click();
      link.remove();
      window.setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
    });
    container.append(downloadButton);
  }
}

async function loadHostWorkers() {
  const summary = document.getElementById("host-worker-summary");
  const list = document.getElementById("host-worker-installations");
  const ownerSelect = document.getElementById("host-worker-owner");
  if (!summary || !list || !ownerSelect) return;
  summary.textContent = "Loading registered hosts…";
  list.replaceChildren();
  try {
    const [usersResponse, hostsResponse] = await Promise.all([
      fetch("/api/admin/users", { credentials: "same-origin", cache: "no-store", headers: { Accept: "application/json" } }),
      fetch("/api/admin/host-workers", { credentials: "same-origin", cache: "no-store", headers: { Accept: "application/json" } }),
    ]);
    const [usersPayload, hostsPayload] = await Promise.all([usersResponse.json(), hostsResponse.json()]);
    if (!usersResponse.ok) throw new Error(usersPayload.detail || "Customer accounts are unavailable.");
    if (!hostsResponse.ok) throw new Error(hostsPayload.detail || "Host inventory is unavailable.");
    const customers = (Array.isArray(usersPayload.users) ? usersPayload.users : [])
      .filter(user => user.role === "user" && user.active === true);
    const selectedOwner = ownerSelect.value;
    ownerSelect.replaceChildren();
    const placeholder = document.createElement("option");
    placeholder.value = "";
    placeholder.textContent = customers.length ? "Choose a customer account" : "No active customer accounts";
    ownerSelect.append(placeholder);
    for (const customer of customers) {
      const option = document.createElement("option");
      option.value = String(customer.id);
      option.textContent = customer.username + " (account #" + customer.id + ")";
      ownerSelect.append(option);
    }
    if (customers.some(customer => String(customer.id) === selectedOwner)) ownerSelect.value = selectedOwner;

    const hosts = Array.isArray(hostsPayload.hosts) ? hostsPayload.hosts : [];
    summary.textContent = hosts.length + " registered host record" + (hosts.length === 1 ? "" : "s");
    if (!hosts.length) {
      const empty = document.createElement("p");
      empty.className = "conversation-empty";
      empty.textContent = "No host records have been registered yet.";
      list.append(empty);
      return;
    }
    const stateLabels = {
      pending_pairing: "Prepared — awaiting pairing",
      paired: "Paired — awaiting Test Centre verification",
      verified: "Verified — Test Centre checks recorded",
      revoked: "Revoked",
    };
    for (const host of hosts) {
      const item = document.createElement("article");
      item.className = "admin-alert-item";
      const heading = document.createElement("div");
      heading.className = "admin-alert-title";
      const title = document.createElement("strong");
      title.textContent = host.display_name || "Unnamed host";
      const state = document.createElement("span");
      state.textContent = stateLabels[host.status] || "Unknown state";
      heading.append(title, state);
      const meta = document.createElement("p");
      meta.textContent = "Customer account #" + String(host.owner_user_id) +
        " · Host ID " + String(host.host_id) +
        (host.is_disposable_test ? " · Disposable test VM" : "");
      const created = document.createElement("small");
      const date = new Date(host.created_at);
      created.textContent = Number.isFinite(date.getTime()) ? "Registered " + date.toLocaleString() : "Registration time unavailable";
      item.append(heading, meta, created);
      const heartbeat = document.createElement("small");
      const heartbeatStateLabels = { fresh: "Fresh", stale: "Stale", unavailable: "Unavailable", unknown: "Unknown" };
      const heartbeatState = heartbeatStateLabels[host.heartbeat_state] || "Unknown";
      const receivedAt = host.last_heartbeat_received_at ? new Date(host.last_heartbeat_received_at) : null;
      const observedAt = host.last_heartbeat_observed_at ? new Date(host.last_heartbeat_observed_at) : null;
      if (receivedAt && Number.isFinite(receivedAt.getTime())) {
        heartbeat.textContent = "Heartbeat status: " + heartbeatState + ". Last authenticated heartbeat received: " + receivedAt.toLocaleString();
        if (observedAt && Number.isFinite(observedAt.getTime())) {
          heartbeat.textContent += " (host observed " + observedAt.toLocaleString() + ")";
        }
      } else {
        heartbeat.textContent = "Heartbeat status: " + heartbeatState + ". " + (host.status === "paired"
          ? "No authenticated heartbeat received — this host is not yet verified."
          : "No authenticated heartbeat evidence is recorded.");
      }
      item.append(heartbeat);
      if (host.status === "paired" || host.status === "verified") {
        const testCentre = document.createElement("div");
        testCentre.className = "settings-subsection host-worker-test-centre";
        const checks = (() => {
          try {
            return host.last_test_run_results_json ? JSON.parse(host.last_test_run_results_json) : [];
          } catch {
            return [];
          }
        })();
        renderHostWorkerTestRun(
          testCentre,
          host.last_test_run_status || null,
          host.last_test_run_completed_at || null,
          checks,
          host.last_test_run_id || null,
          host.last_test_run_correlation_id || null,
          host.host_id
        );
        const verifyButton = document.createElement("button");
        verifyButton.type = "button";
        verifyButton.className = "dialog-cancel";
        verifyButton.textContent = "Verify latest heartbeat evidence";
        verifyButton.disabled = !host.last_heartbeat_received_at;
        verifyButton.title = verifyButton.disabled
          ? "Waiting for the first authenticated heartbeat."
          : "Evaluate the latest authenticated heartbeat. This does not execute remote commands or change services.";
        verifyButton.addEventListener("click", async () => {
          verifyButton.disabled = true;
          verifyButton.textContent = "Checking evidence…";
          try {
            const csrf = await getCsrfToken();
            const response = await fetch(
              "/api/admin/host-workers/" + encodeURIComponent(host.host_id) + "/test-centre/verify",
              {
                method: "POST",
                credentials: "same-origin",
                cache: "no-store",
                headers: {
                  Accept: "application/json",
                  "X-CSRF-Token": csrf,
                },
              }
            );
            const result = await response.json();
            if (!response.ok) throw new Error(result.detail || "Test Centre verification failed.");
            renderHostWorkerTestRun(
              testCentre,
              result.status,
              result.completed_at,
              result.checks,
              result.run_id,
              result.correlation_id,
              result.host_id
            );
            const feedback = document.getElementById("host-worker-feedback");
            if (feedback) {
              feedback.textContent = result.verified
                ? "Test Centre checks passed. The host is now Verified."
                : "Test Centre checks failed. The host remains Paired; review the recorded results.";
              feedback.className = result.verified ? "settings-feedback success" : "settings-feedback error";
              feedback.hidden = false;
            }
            await loadHostWorkers();
          } catch (error) {
            const feedback = document.getElementById("host-worker-feedback");
            if (feedback) {
              feedback.textContent = error.message || "Test Centre verification failed.";
              feedback.className = "settings-feedback error";
              feedback.hidden = false;
            }
            verifyButton.disabled = !host.last_heartbeat_received_at;
            verifyButton.textContent = "Retry evidence verification";
          }
        });
        const explanation = document.createElement("p");
        explanation.className = "settings-description";
        explanation.textContent = "Evidence evaluation only: checks pairing, certificate and installation binding, heartbeat freshness, worker version, service, timer and self-check. No remote shell, restart or extra log collection.";
        testCentre.append(verifyButton, explanation);
        item.append(testCentre);
      }
      if ((host.status === "paired" || host.status === "verified") && host.is_disposable_test) {
        const rebootPanel = document.createElement("div");
        rebootPanel.className = "settings-subsection host-worker-reboot-test";
        const rebootHeading = document.createElement("strong");
        rebootHeading.textContent = "Disposable VM reboot acceptance";
        const rebootStatus = document.createElement("p");
        rebootStatus.className = "settings-description";
        const pendingReboot = host.last_reboot_test_status === "pending";
        rebootStatus.textContent = pendingReboot
          ? "Reboot baseline recorded. Reboot this disposable VM manually using its provider or host console, then wait for the next authenticated heartbeat."
          : host.last_reboot_test_status === "passed"
            ? "Latest reboot acceptance passed."
            : host.last_reboot_test_status === "failed"
              ? "Latest reboot acceptance failed. Review the result and correct the worker service before retrying."
              : host.last_reboot_test_status === "expired"
                ? "Previous reboot acceptance expired. Start a new run when the VM is ready."
                : "Records the current kernel boot identity, then checks that a manual reboot returns with a fresh heartbeat and active worker service/timer.";
        if (host.last_reboot_test_started_at) {
          const started = new Date(host.last_reboot_test_started_at);
          if (Number.isFinite(started.getTime())) {
            const startedLabel = document.createElement("small");
            startedLabel.textContent = "Reboot acceptance started: " + started.toLocaleString();
            rebootPanel.append(startedLabel);
          }
        }
        if (host.last_reboot_test_result_json) {
          try {
            const rebootResults = JSON.parse(host.last_reboot_test_result_json);
            if (Array.isArray(rebootResults) && rebootResults.length) {
              const resultList = document.createElement("ul");
              for (const check of rebootResults) {
                if (!check || typeof check.message !== "string") continue;
                const entry = document.createElement("li");
                entry.textContent = (check.status === "passed" ? "Passed: " : "Failed: ") + check.message;
                resultList.append(entry);
              }
              rebootPanel.append(resultList);
            } else if (rebootResults && typeof rebootResults.reason === "string") {
              const reason = document.createElement("p");
              reason.className = "settings-description";
              reason.textContent = rebootResults.reason;
              rebootPanel.append(reason);
            }
          } catch {
            const invalid = document.createElement("p");
            invalid.className = "settings-description";
            invalid.textContent = "Reboot acceptance result details are unavailable.";
            rebootPanel.append(invalid);
          }
        }
        if (host.last_reboot_test_status && host.last_reboot_test_started_at) {
          const rebootDownload = document.createElement("button");
          rebootDownload.type = "button";
          rebootDownload.className = "dialog-cancel";
          rebootDownload.textContent = "Download reboot evidence";
          rebootDownload.addEventListener("click", () => {
            let rebootResults = null;
            try {
              rebootResults = host.last_reboot_test_result_json
                ? JSON.parse(host.last_reboot_test_result_json)
                : null;
            } catch {
              rebootResults = { unavailable: true };
            }
            const evidence = {
              schema_version: 1,
              evidence_type: "orinoco_host_worker_reboot_acceptance",
              host_id: host.host_id,
              status: host.last_reboot_test_status,
              started_at: host.last_reboot_test_started_at,
              completed_at: host.last_reboot_test_completed_at || null,
              results: rebootResults,
            };
            const blob = new Blob([JSON.stringify(evidence, null, 2)], { type: "application/json" });
            const objectUrl = URL.createObjectURL(blob);
            const link = document.createElement("a");
            link.href = objectUrl;
            link.download = "orinoco-host-worker-reboot-" + String(host.host_id) + ".json";
            document.body.append(link);
            link.click();
            link.remove();
            window.setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
          });
          rebootPanel.append(rebootDownload);
        }
        const rebootButton = document.createElement("button");
        rebootButton.type = "button";
        rebootButton.className = "dialog-cancel";
        rebootButton.textContent = pendingReboot ? "Check post-reboot heartbeat" : "Start reboot acceptance";
        rebootButton.disabled = !pendingReboot && (
          host.heartbeat_state !== "fresh" || !host.last_heartbeat_boot_id
        );
        rebootButton.title = rebootButton.disabled
          ? "A fresh authenticated heartbeat with boot identity is required first."
          : pendingReboot
            ? "Check for a new boot identity and healthy worker heartbeat."
            : "Record a baseline before you manually reboot this disposable VM.";
        rebootButton.addEventListener("click", async () => {
          if (!pendingReboot && !window.confirm(
            "Start reboot acceptance for this disposable VM? Orinoco will not reboot it. You must reboot it manually through the provider or host console."
          )) return;
          rebootButton.disabled = true;
          rebootButton.textContent = pendingReboot ? "Checking reboot evidence…" : "Recording reboot baseline…";
          try {
            const csrf = await getCsrfToken();
            const endpoint = "/api/admin/host-workers/" + encodeURIComponent(host.host_id) +
              (pendingReboot ? "/test-centre/reboot/verify" : "/test-centre/reboot/start");
            const response = await fetch(endpoint, {
              method: "POST",
              credentials: "same-origin",
              cache: "no-store",
              headers: { Accept: "application/json", "X-CSRF-Token": csrf },
            });
            const result = await response.json();
            if (!response.ok) throw new Error(result.detail || "Reboot acceptance request failed.");
            const feedback = document.getElementById("host-worker-feedback");
            if (feedback) {
              feedback.textContent = result.instructions || result.message ||
                (result.status === "passed" ? "Disposable VM reboot acceptance passed." :
                 result.status === "failed" ? "Disposable VM reboot acceptance failed." :
                 "Reboot acceptance is waiting for post-reboot evidence.");
              feedback.className = result.status === "passed"
                ? "settings-feedback success"
                : result.status === "failed" || result.status === "expired"
                  ? "settings-feedback error"
                  : "settings-feedback";
              feedback.hidden = false;
            }
            await loadHostWorkers();
          } catch (error) {
            const feedback = document.getElementById("host-worker-feedback");
            if (feedback) {
              feedback.textContent = error.message || "Reboot acceptance request failed.";
              feedback.className = "settings-feedback error";
              feedback.hidden = false;
            }
            rebootButton.disabled = false;
            rebootButton.textContent = pendingReboot ? "Retry reboot evidence check" : "Retry reboot acceptance";
          }
        });
        rebootPanel.append(rebootHeading, rebootStatus, rebootButton);
        item.append(rebootPanel);
      }
      if (host.worker_id) {
        const worker = document.createElement("small");
        worker.textContent = "Worker identity " + String(host.worker_id);
        item.append(worker);
      }
      if (host.status === "pending_pairing") {
        const pairButton = document.createElement("button");
        pairButton.type = "button";
        pairButton.className = "dialog-cancel host-worker-pair-button";
        pairButton.dataset.hostWorkerPairButton = "true";
        pairButton.textContent = "Generate pairing token";
        const heartbeatOrigin = getHostWorkerHeartbeatOrigin();
        pairButton.disabled = !hostWorkerCAFingerprint || window.location.protocol !== "https:" || !heartbeatOrigin;
        pairButton.title = pairButton.disabled
          ? "Provision the isolated signer, open Orinoco over HTTPS and enter a separate worker-only HTTPS hostname before pairing."
          : "Generate a short-lived, single-use token and a command configured for the dedicated mTLS heartbeat hostname.";
        pairButton.addEventListener("click", async () => {
          const heartbeatOrigin = getHostWorkerHeartbeatOrigin();
          if (!heartbeatOrigin) {
            const feedback = document.getElementById("host-worker-feedback");
            if (feedback) {
              feedback.textContent = "Enter a valid HTTPS worker-only hostname that differs from the browser/admin hostname before generating a pairing token.";
              feedback.className = "settings-feedback error";
              feedback.hidden = false;
            }
            return;
          }
          if (pairButton.dataset.issued === "true" &&
              !window.confirm("Generate a replacement token? The previous unused token will stop working.")) return;
          pairButton.disabled = true;
          try {
            const csrf = await getCsrfToken();
            const response = await fetch(
              "/api/admin/host-workers/" + encodeURIComponent(host.host_id) + "/pairing-token",
              {
                method: "POST",
                credentials: "same-origin",
                cache: "no-store",
                headers: {
                  Accept: "application/json",
                  "Content-Type": "application/json",
                  "X-CSRF-Token": csrf,
                },
                body: JSON.stringify({ ttl_seconds: 300 }),
              }
            );
            const result = await response.json();
            if (!response.ok) throw new Error(result.detail || "Could not create a pairing token.");
            if (typeof result.token !== "string" || !result.token) {
              throw new Error("Orinoco did not return a pairing token.");
            }
            const oldPanel = item.querySelector(".host-worker-pairing-panel");
            if (oldPanel) oldPanel.remove();
            const panel = document.createElement("div");
            panel.className = "settings-subsection host-worker-pairing-panel";
            const expiry = new Date(result.expires_at_utc || result.expires_at * 1000);
            const expiryText = Number.isFinite(expiry.getTime()) ? expiry.toLocaleString() : "approximately five minutes";
            const instructions = document.createElement("p");
            instructions.className = "settings-description";
            instructions.textContent = "On the target host, run the command below as shown. The worker will prompt for the one-time token; paste it there. The token is not part of the command or shell history and expires at " + expiryText + ".";
            const tokenLabel = document.createElement("label");
            tokenLabel.textContent = "One-time pairing token";
            const tokenArea = document.createElement("textarea");
            tokenArea.rows = 2;
            tokenArea.readOnly = true;
            tokenArea.spellcheck = false;
            tokenArea.value = result.token;
            const copyToken = document.createElement("button");
            copyToken.type = "button";
            copyToken.className = "dialog-cancel";
            copyToken.textContent = "Copy token";
            copyToken.addEventListener("click", async () => {
              try {
                await navigator.clipboard.writeText(tokenArea.value);
                copyToken.textContent = "Token copied";
              } catch {
                tokenArea.focus();
                tokenArea.select();
                copyToken.textContent = "Select and copy token";
              }
            });
            const commandLabel = document.createElement("label");
            commandLabel.textContent = "Pairing command — contains no secret token";
            const commandArea = document.createElement("textarea");
            commandArea.rows = 4;
            commandArea.readOnly = true;
            commandArea.spellcheck = false;
            commandArea.value =
              "sudo -u orinoco-worker env PYTHONPATH=/opt/orinoco-host-worker " +
              "/opt/orinoco-host-worker/venv/bin/python -m orinoco_host_worker.worker " +
              "--state-dir /var/lib/orinoco-host-worker --pair " +
              "--orinoco-url " + window.location.origin +
              " --heartbeat-url " + heartbeatOrigin +
              " --ca-fingerprint " + hostWorkerCAFingerprint;
            const copyCommand = document.createElement("button");
            copyCommand.type = "button";
            copyCommand.className = "dialog-cancel";
            copyCommand.textContent = "Copy pairing command";
            copyCommand.addEventListener("click", async () => {
              try {
                await navigator.clipboard.writeText(commandArea.value);
                copyCommand.textContent = "Command copied";
              } catch {
                commandArea.focus();
                commandArea.select();
                copyCommand.textContent = "Select and copy command";
              }
            });
            const note = document.createElement("p");
            note.className = "settings-description";
            note.textContent = "After the command succeeds, refresh the host list. The unprivileged worker timer will send bounded mTLS heartbeats to " + heartbeatOrigin + ". Orinoco will show Paired until the Test Centre completes its verification checks.";
            panel.append(instructions, tokenLabel, tokenArea, copyToken, commandLabel, commandArea, copyCommand, note);
            item.append(panel);
            pairButton.dataset.issued = "true";
            pairButton.textContent = "Generate replacement token";
            pairButton.disabled = false;
          } catch (error) {
            const feedback = document.getElementById("host-worker-feedback");
            if (feedback) {
              feedback.textContent = error.message || "Could not create a pairing token.";
              feedback.className = "settings-feedback error";
              feedback.hidden = false;
            }
            pairButton.disabled = false;
          }
        });
        item.append(pairButton);
      }
      if (host.status !== "revoked") {
        const revoke = document.createElement("button");
        revoke.type = "button";
        revoke.className = "document-delete";
        revoke.textContent = "Revoke host record";
        revoke.addEventListener("click", async () => {
          if (!window.confirm("Revoke this Host Worker record and invalidate any outstanding pairing tokens?")) return;
          revoke.disabled = true;
          try {
            const csrf = await getCsrfToken();
            const response = await fetch("/api/admin/host-workers/" + encodeURIComponent(host.host_id) + "/revoke", {
              method: "POST",
              credentials: "same-origin",
              headers: { Accept: "application/json", "X-CSRF-Token": csrf },
              cache: "no-store",
            });
            const result = await response.json();
            if (!response.ok) throw new Error(result.detail || "Could not revoke this host.");
            await loadHostWorkers();
          } catch (error) {
            revoke.disabled = false;
            const feedback = document.getElementById("host-worker-feedback");
            feedback.textContent = error.message || "Could not revoke this host.";
            feedback.className = "settings-feedback error";
            feedback.hidden = false;
          }
        });
        item.append(revoke);
      }
      list.append(item);
    }
  } catch (error) {
    summary.textContent = error.message || "Host inventory is unavailable.";
  }
}

function showAdminView() {
  if (!currentUser || currentUser.role !== "admin") {
    showChatView();
    return;
  }
  chatView.hidden = true;
  documentsView.hidden = true;
  memoriesView.hidden = true;
  researchView.hidden = true;
  updateApprovalsView.hidden = true;
  adminView.hidden = false;
  setActiveNavigation(adminLink);
  loadAdminModules();
  loadAdminHealth();
  loadComponentRegistry();
  loadHostWorkerReleaseManifest();
  loadHostWorkerCAStatus().then(() => loadHostWorkers());
  loadAdminAlerts();
}

function setDocumentFeedback(id, message, isError = false) {
  const element = document.getElementById(id);
  element.textContent = message;
  element.className = "settings-feedback" + (isError ? " error" : "");
  element.hidden = false;
}

function renderDocumentList(element, documents, shared = false) {
  element.replaceChildren();
  if (!documents.length) {
    const empty = document.createElement("p");
    empty.className = "conversation-empty";
    empty.textContent = "No documents here yet.";
    element.append(empty);
    return;
  }

  for (const documentInfo of documents) {
    const item = document.createElement("article");
    item.className = "document-item";
    const details = document.createElement("div");
    details.className = "document-copy";
    const name = document.createElement("strong");
    name.textContent = documentInfo.original_name;
    const meta = document.createElement("span");
    const size = Number(documentInfo.size_bytes || 0);
    meta.textContent = (documentInfo.scope === "shared" ? "Shared library" : "Private to you") +
      " · " + documentInfo.file_type.toUpperCase() +
      " · " + (size < 1024 * 1024 ? Math.max(1, Math.round(size / 1024)) + " KB" : (size / (1024 * 1024)).toFixed(1) + " MB");
    details.append(name, meta);
    const actions = document.createElement("div");
    actions.className = "document-actions";
    const download = document.createElement("a");
    download.href = "/api/documents/" + encodeURIComponent(documentInfo.id) + "/download";
    download.textContent = "Download";
    download.className = "document-download";
    actions.append(download);

    if (documentInfo.scope === "private" || (shared && currentUser && currentUser.role === "admin")) {
      const remove = document.createElement("button");
      remove.type = "button";
      remove.className = "document-delete";
      remove.textContent = "Delete";
      remove.addEventListener("click", async () => {
        if (!window.confirm("Delete " + documentInfo.original_name + " and its extracted content? Encrypted backups may retain previous copies until their retention expires.")) return;
        remove.disabled = true;
        try {
          const csrf = await getCsrfToken();
          const endpoint = documentInfo.scope === "shared"
            ? "/api/admin/shared-documents/" + encodeURIComponent(documentInfo.id)
            : "/api/documents/" + encodeURIComponent(documentInfo.id);
          const response = await fetch(endpoint, { method: "DELETE", headers: { "X-CSRF-Token": csrf } });
          const result = await response.json();
          if (!response.ok) throw new Error(result.detail || "Could not delete this document.");
          await loadDocuments();
        } catch (error) {
          window.alert(error.message || "Could not delete this document.");
          remove.disabled = false;
        }
      });
      actions.append(remove);
    }
    item.append(details, actions);
    element.append(item);
  }
}

// The API returns only this user's private files plus the authorised shared library.
async function loadDocuments() {
  if (!currentUser) return;
  const privateList = document.getElementById("private-document-list");
  const sharedList = document.getElementById("shared-document-list");
  privateList.replaceChildren();
  const loading = document.createElement("p");
  loading.className = "conversation-empty";
  loading.textContent = "Loading your documents…";
  privateList.append(loading);
  try {
    const response = await fetch("/api/documents", { headers: { Accept: "application/json" } });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || "Could not load documents.");
    const privateDocs = result.documents.filter(item => item.scope === "private");
    const sharedDocs = result.documents.filter(item => item.scope === "shared");
    renderDocumentList(privateList, privateDocs);
    renderDocumentList(sharedList, sharedDocs, true);
  } catch (error) {
    privateList.replaceChildren();
    const message = document.createElement("p");
    message.className = "settings-feedback error";
    message.textContent = error.message || "Could not load documents.";
    privateList.append(message);
  }
}

async function uploadDocument(formId, inputId, feedbackId, endpoint) {
  const form = document.getElementById(formId);
  const input = document.getElementById(inputId);
  const button = form.querySelector("button[type=submit]");
  const file = input.files && input.files[0];
  if (!file) {
    setDocumentFeedback(feedbackId, "Choose a document first.", true);
    return;
  }
  if (file.size > 10 * 1024 * 1024) {
    setDocumentFeedback(feedbackId, "That file is larger than the 10 MiB limit.", true);
    return;
  }
  button.disabled = true;
  try {
    const csrf = await getCsrfToken();
    const data = new FormData();
    data.append("file", file);
    const response = await fetch(endpoint, { method: "POST", headers: { "X-CSRF-Token": csrf }, body: data });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || "Could not upload this document.");
    form.reset();
    setDocumentFeedback(feedbackId, "Document uploaded and indexed for Orinoco's document search.");
    await loadDocuments();
  } catch (error) {
    setDocumentFeedback(feedbackId, error.message || "Could not upload this document.", true);
  } finally {
    button.disabled = false;
  }
}

documentsLink.addEventListener("click", event => {
  event.preventDefault();
  showDocumentsView();
});
researchLink.addEventListener("click", event => {
  event.preventDefault();
  showResearchView();
});
updateApprovalsLink.addEventListener("click", event => {
  event.preventDefault();
  showUpdateApprovalsView();
});
document.getElementById("update-approvals-refresh").addEventListener("click", loadCustomerUpdateApprovals);
adminLink.addEventListener("click", event => {
  event.preventDefault();
  showAdminView();
});
document.querySelectorAll("[data-admin-section]").forEach(button => {
  button.addEventListener("click", async () => {
    if (!currentUser || currentUser.role !== "admin") return;
    const target = document.getElementById(button.dataset.adminSection);
    if (!target) return;
    const containingPanel = target.closest("[data-settings-panel]");
    const panelId = containingPanel ? containingPanel.dataset.settingsPanel : button.dataset.adminSection;
    settingsHubTrigger = null;
    settingsDialog.showModal();
    showSettingsPanel(panelId);
    if (panelId === "admin-app-settings") await loadApplicationSettings();
    if (panelId === "admin-tools") { await loadAdminUsers(); await loadGameServerApprovals(); }
    if (panelId === "admin-credentials") await loadOperatorCredentialStatus();
    if (panelId === "admin-business-knowledge") { await loadBusinessWebsiteStatus(); await loadWhmcsCatalogueStatus(); }
    if (panelId === "admin-discord-tools") { await loadDiscordBotCredentialStatus(); await loadDiscordChannelPolicies(); }
    if (panelId === "admin-identity-tools") await loadAdminIdentity();
    if (panelId === "admin-persona-tools") await loadAdminPersona();
    if (panelId === "admin-support-knowledge") await loadAdminSupportKnowledge();
    if (target.id === "admin-diagnostics") target.scrollIntoView({ behavior: "smooth", block: "start" });
  });
});
document.getElementById("admin-module-refresh").addEventListener("click", loadAdminModules);
document.getElementById("admin-health-refresh").addEventListener("click", loadAdminHealth);
document.getElementById("admin-alerts-refresh").addEventListener("click", loadAdminAlerts);

document.getElementById("host-worker-refresh").addEventListener("click", loadHostWorkers);
document.getElementById("host-worker-heartbeat-url").addEventListener("change", loadHostWorkers);
document.getElementById("host-worker-form").addEventListener("submit", async event => {
  event.preventDefault();
  const ownerId = Number(document.getElementById("host-worker-owner").value);
  const displayName = document.getElementById("host-worker-name").value.trim();
  const disposableTest = document.getElementById("host-worker-disposable-test")?.checked === true;
  const feedback = document.getElementById("host-worker-feedback");
  const submit = document.getElementById("host-worker-create");
  if (!Number.isSafeInteger(ownerId) || ownerId <= 0 || !displayName) {
    feedback.textContent = "Choose an active customer account and enter a host name.";
    feedback.className = "settings-feedback error";
    feedback.hidden = false;
    return;
  }
  submit.disabled = true;
  feedback.hidden = true;
  try {
    const csrf = await getCsrfToken();
    const response = await fetch("/api/admin/host-workers", {
      method: "POST",
      credentials: "same-origin",
      headers: { Accept: "application/json", "Content-Type": "application/json", "X-CSRF-Token": csrf },
      body: JSON.stringify({
        owner_user_id: ownerId,
        display_name: displayName,
        is_disposable_test: disposableTest,
      }),
      cache: "no-store",
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || "Could not register this host.");
    document.getElementById("host-worker-name").value = "";
    const disposableControl = document.getElementById("host-worker-disposable-test");
    if (disposableControl) disposableControl.checked = false;
    feedback.textContent = disposableTest
      ? "Disposable test host registered. Test Centre reboot acceptance will be available after pairing and a fresh heartbeat."
      : "Host record registered. Its state is Pending pairing; no software has been installed or connected.";
    feedback.className = "settings-feedback";
    feedback.hidden = false;
    await loadHostWorkers();
  } catch (error) {
    feedback.textContent = error.message || "Could not register this host.";
    feedback.className = "settings-feedback error";
    feedback.hidden = false;
  } finally {
    submit.disabled = false;
  }
});

const supportKnowledgeList = document.getElementById("support-knowledge-list");
const supportKnowledgeFeedback = document.getElementById("support-knowledge-feedback");
const supportKnowledgeForm = document.getElementById("support-knowledge-form");

function supportKnowledgeMessage(message, isError = false) {
  if (!supportKnowledgeFeedback) return;
  supportKnowledgeFeedback.textContent = message;
  supportKnowledgeFeedback.className = isError ? "settings-feedback error" : "settings-feedback";
  supportKnowledgeFeedback.hidden = false;
}
function resetSupportKnowledgeForm() {
  if (!supportKnowledgeForm) return;
  supportKnowledgeForm.reset();
  document.getElementById("support-knowledge-id").readOnly = false;
  document.getElementById("support-knowledge-approved").disabled = false;
  updateSupportKnowledgeFreshnessState();
  document.getElementById("support-knowledge-form-heading").textContent = "Add a support answer";
  document.getElementById("support-knowledge-save").textContent = "Save support answer";
}
function updateSupportKnowledgeFreshnessState() {
  const freshness = document.getElementById("support-knowledge-freshness");
  const clearExpiry = document.getElementById("support-knowledge-clear-expiry");
  if (!freshness || !clearExpiry) return;
  const volatile = freshness.value === "volatile";
  clearExpiry.disabled = volatile;
  if (volatile) clearExpiry.checked = false;
}
document.getElementById("support-knowledge-freshness")?.addEventListener("change", updateSupportKnowledgeFreshnessState);

function editSupportKnowledgeEntry(entry) {
  document.getElementById("support-knowledge-id").value = entry.entry_id || "";
  document.getElementById("support-knowledge-id").readOnly = true;
  document.getElementById("support-knowledge-questions").value = (entry.question_variants || []).join("\n");
  document.getElementById("support-knowledge-category").value = entry.category || "";
  document.getElementById("support-knowledge-language").value = entry.language || "en";
  document.getElementById("support-knowledge-answer").value = entry.answer || "";
  document.getElementById("support-knowledge-source-url").value = entry.source_url || "";
  document.getElementById("support-knowledge-source-title").value = entry.source_title || "";
  const expiry = Number(entry.expires_at);
  const freshnessClass = entry.freshness_class || "static";
  document.getElementById("support-knowledge-ttl").value = freshnessClass === "volatile" && Number.isInteger(entry.ttl_seconds)
    ? String(entry.ttl_seconds)
    : (Number.isFinite(expiry) && expiry > Date.now() / 1000
      ? String(Math.max(60, Math.ceil(expiry - Date.now() / 1000))) : "");
  document.getElementById("support-knowledge-clear-expiry").checked = false;
  document.getElementById("support-knowledge-freshness").value = freshnessClass;
  updateSupportKnowledgeFreshnessState();
  // Editing is not a publication action. Require a separate review/approval
  // after content or provenance changes; the backend enforces this too.
  document.getElementById("support-knowledge-approved").checked = false;
  document.getElementById("support-knowledge-approved").disabled = true;
  document.getElementById("support-knowledge-enabled").checked = Boolean(entry.enabled);
  document.getElementById("support-knowledge-form-heading").textContent = "Edit " + (entry.entry_id || "support answer");
  document.getElementById("support-knowledge-save").textContent = "Update support answer";
  supportKnowledgeForm.scrollIntoView({ behavior: "smooth", block: "start" });
}
async function supportKnowledgeRequest(url, options = {}) {
  const csrf = await getCsrfToken();
  const response = await fetch(url, {
    ...options,
    headers: {
      Accept: "application/json",
      ...(options.body ? { "Content-Type": "application/json" } : {}),
      ...(options.method && options.method !== "GET" ? { "X-CSRF-Token": csrf } : {}),
      ...(options.headers || {}),
    },
  });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(payload.detail || "The support knowledge request failed.");
  return payload;
}
async function loadSupportKnowledgeMetrics() {
  const panel = document.getElementById("support-knowledge-metrics");
  if (!panel || !currentUser || currentUser.role !== "admin") return;
  try {
    const response = await fetch("/api/admin/knowledge/metrics", {
      headers: { Accept: "application/json" }, cache: "no-store",
    });
    const metrics = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(metrics.detail || "Knowledge metrics are unavailable.");
    document.getElementById("support-knowledge-served").textContent = String(metrics.model_calls_avoided ?? metrics.approved_answers_served ?? 0);
    document.getElementById("support-knowledge-context").textContent = String(metrics.context_hits ?? 0);
    document.getElementById("support-knowledge-exact").textContent = String(metrics.exact_hits ?? 0);
    document.getElementById("support-knowledge-lexical").textContent = String(metrics.lexical_hits ?? 0);
    document.getElementById("support-knowledge-misses").textContent = String(metrics.misses ?? 0);
    const timingSamples = Number(metrics.direct_lookup_timing_samples ?? 0);
    const timingAverage = Number(metrics.direct_lookup_avg_ms ?? 0);
    document.getElementById("support-knowledge-fast-path-time").textContent = timingSamples > 0 && Number.isFinite(timingAverage)
      ? timingAverage.toFixed(2) + " ms" : "—";
    panel.setAttribute("aria-label", "Aggregate support knowledge lookup metrics, including measured direct-answer lookup time");
  } catch {
    panel.querySelectorAll("strong").forEach(value => { value.textContent = "—"; });
  }
}

let supportKnowledgeRequestSequence = 0;
async function loadAdminSupportKnowledge() {
  if (!supportKnowledgeList || !currentUser || currentUser.role !== "admin") return;
  const requestSequence = ++supportKnowledgeRequestSequence;
  supportKnowledgeList.replaceChildren();
  supportKnowledgeMessage("Loading shared support knowledge…");
  void loadSupportKnowledgeMetrics();
  try {
    const filter = document.getElementById("support-knowledge-filter").value;
    const category = document.getElementById("support-knowledge-category-filter").value.trim();
    const language = document.getElementById("support-knowledge-language-filter").value;
    const search = document.getElementById("support-knowledge-search").value.trim();
    const params = new URLSearchParams({ status: filter, limit: "1000" });
    if (category) params.set("category", category);
    if (language) params.set("language", language);
    if (search) params.set("search", search);
    const payload = await supportKnowledgeRequest("/api/admin/knowledge?" + params.toString());
    if (requestSequence !== supportKnowledgeRequestSequence) return;
    const entries = Array.isArray(payload.entries) ? payload.entries : [];
    if (!entries.length) {
      const empty = document.createElement("p"); empty.className = "admin-health-empty";
      empty.textContent = "No entries match this filter."; supportKnowledgeList.append(empty);
    }
    for (const entry of entries) {
      const card = document.createElement("article"); card.className = "admin-user support-knowledge-item";
      card.dataset.search = [entry.entry_id, entry.category, entry.answer, entry.source_url, entry.source_title, ...(entry.question_variants || [])].join(" ").toLocaleLowerCase();
      const heading = document.createElement("strong"); heading.textContent = entry.entry_id + " · " + entry.category;
      const state = document.createElement("p"); state.className = "settings-description";
      state.textContent = (entry.approved ? "Approved" : "Awaiting approval") + " · " + (entry.enabled ? "Enabled" : "Disabled") + " · " + (entry.freshness_class === "volatile" ? "Volatile" : "Static") + " · " + (entry.review_needed ? "Review needed" : (entry.stale ? "Expired / stale" : "Fresh")) + " · " + String(entry.language || "").toUpperCase();
      const updated = document.createElement("p"); updated.className = "settings-description";
      const updatedAt = Number(entry.updated_at);
      updated.textContent = Number.isFinite(updatedAt) && updatedAt > 0
        ? "Last edited: " + new Date(updatedAt * 1000).toLocaleString()
        : "Last edited: unknown";
      const questions = document.createElement("p"); questions.className = "settings-description";
      questions.textContent = "Questions: " + (entry.question_variants || []).join(" · ");
      const answer = document.createElement("p"); answer.className = "support-knowledge-answer-preview"; answer.textContent = entry.answer || "";
      const source = document.createElement("a"); source.href = entry.source_url; source.target = "_blank"; source.rel = "noopener noreferrer";
      source.textContent = (entry.source_title || "Source") + " · " + entry.source_url;
      const verified = document.createElement("p"); verified.className = "settings-description";
      const verifiedAt = Number(entry.last_verified_at);
      verified.textContent = Number.isFinite(verifiedAt) && verifiedAt > 0
        ? "Last verified: " + new Date(verifiedAt * 1000).toLocaleString()
        : "Last verified: never";
      const actions = document.createElement("div"); actions.className = "settings-actions";
      const edit = document.createElement("button"); edit.type = "button"; edit.className = "document-refresh"; edit.textContent = "Edit";
      edit.addEventListener("click", () => editSupportKnowledgeEntry(entry)); actions.append(edit);
      const verify = document.createElement("button"); verify.type = "button";
      verify.className = "document-refresh"; verify.textContent = entry.freshness_class === "volatile" ? "Verify & renew expiry" : "Mark source verified";
      verify.addEventListener("click", async () => {
        verify.disabled = true;
        try {
          await supportKnowledgeRequest("/api/admin/knowledge/" + encodeURIComponent(entry.entry_id) + "/verify", { method: "POST" });
          await loadAdminSupportKnowledge();
        } catch (error) {
          supportKnowledgeMessage(error.message || "Could not verify this source.", true);
        } finally {
          verify.disabled = false;
        }
      });
      actions.append(verify);
      if (!entry.approved) {
        const approve = document.createElement("button"); approve.type = "button"; approve.className = "document-refresh"; approve.textContent = "Approve";
        approve.addEventListener("click", () => changeSupportKnowledgeState(entry.entry_id, { approved: true })); actions.append(approve);
      }
      const toggle = document.createElement("button"); toggle.type = "button"; toggle.className = "document-refresh";
      toggle.textContent = entry.enabled ? "Disable" : "Enable";
      toggle.addEventListener("click", () => changeSupportKnowledgeState(entry.entry_id, { enabled: !entry.enabled }));
      const remove = document.createElement("button"); remove.type = "button"; remove.className = "dialog-cancel"; remove.textContent = "Delete";
      remove.addEventListener("click", async () => {
        if (!window.confirm("Delete this shared support answer and its question variants?")) return;
        try { await supportKnowledgeRequest("/api/admin/knowledge/" + encodeURIComponent(entry.entry_id), { method: "DELETE" }); await loadAdminSupportKnowledge(); }
        catch (error) { supportKnowledgeMessage(error.message || "Could not delete this entry.", true); }
      });
      actions.append(toggle, remove); card.append(heading, state, updated, verified, questions, answer, source, actions); supportKnowledgeList.append(card);
    }
    supportKnowledgeMessage(entries.length + " support knowledge entr" + (entries.length === 1 ? "y" : "ies") + " loaded.");
  } catch (error) {
    if (requestSequence !== supportKnowledgeRequestSequence) return;
    supportKnowledgeMessage(error.message || "Could not load support knowledge.", true);
  }
}
async function changeSupportKnowledgeState(entryId, changes) {
  try {
    await supportKnowledgeRequest("/api/admin/knowledge/" + encodeURIComponent(entryId) + "/state", { method: "PATCH", body: JSON.stringify(changes) });
    await loadAdminSupportKnowledge();
  } catch (error) { supportKnowledgeMessage(error.message || "Could not update this entry.", true); }
}
if (supportKnowledgeForm) {
  supportKnowledgeForm.addEventListener("submit", async event => {
    event.preventDefault();
    const button = document.getElementById("support-knowledge-save"); button.disabled = true;
    try {
      const entryId = document.getElementById("support-knowledge-id").value.trim();
      const variants = document.getElementById("support-knowledge-questions").value.split("\n").map(value => value.trim()).filter(Boolean);
      const ttlValue = document.getElementById("support-knowledge-ttl").value.trim();
      const payload = {
        question_variants: variants, answer: document.getElementById("support-knowledge-answer").value,
        category: document.getElementById("support-knowledge-category").value.trim(),
        language: document.getElementById("support-knowledge-language").value,
        source_url: document.getElementById("support-knowledge-source-url").value.trim(),
        source_title: document.getElementById("support-knowledge-source-title").value.trim(),
        approved: document.getElementById("support-knowledge-approved").checked,
        enabled: document.getElementById("support-knowledge-enabled").checked,
        clear_expiry: document.getElementById("support-knowledge-clear-expiry").checked,
        freshness_class: document.getElementById("support-knowledge-freshness").value,
      };
      if (ttlValue) payload.ttl_seconds = Number(ttlValue);
      await supportKnowledgeRequest("/api/admin/knowledge/" + encodeURIComponent(entryId), { method: "PUT", body: JSON.stringify(payload) });
      resetSupportKnowledgeForm(); await loadAdminSupportKnowledge(); supportKnowledgeMessage("Support answer saved successfully.");
    } catch (error) { supportKnowledgeMessage(error.message || "Could not save this support answer.", true); }
    finally { button.disabled = false; }
  });
}
document.getElementById("support-knowledge-refresh")?.addEventListener("click", loadAdminSupportKnowledge);
document.getElementById("support-knowledge-filter")?.addEventListener("change", loadAdminSupportKnowledge);
document.getElementById("support-knowledge-category-filter")?.addEventListener("change", loadAdminSupportKnowledge);
document.getElementById("support-knowledge-language-filter")?.addEventListener("change", loadAdminSupportKnowledge);
let supportKnowledgeSearchTimer = null;
document.getElementById("support-knowledge-search")?.addEventListener("input", () => {
  if (supportKnowledgeSearchTimer !== null) clearTimeout(supportKnowledgeSearchTimer);
  supportKnowledgeSearchTimer = setTimeout(() => {
    supportKnowledgeSearchTimer = null;
    loadAdminSupportKnowledge();
  }, 250);
});
document.getElementById("support-knowledge-reset")?.addEventListener("click", resetSupportKnowledgeForm);


// Administrator-managed trusted public knowledge sources.
// Administrator Egg Manager: browse the cached official catalogue and review snapshots.
const eggCatalogueState = { entries: [], selectedId: null, requestId: null };
const eggCatalogueList = document.getElementById("egg-catalogue-list");
const eggCatalogueStatus = document.getElementById("egg-catalogue-status");
const eggCatalogueSearch = document.getElementById("egg-catalogue-search");
const eggReviewPanel = document.getElementById("egg-review-panel");
const eggReviewContent = document.getElementById("egg-review-content");
const eggManagerFeedback = document.getElementById("egg-manager-feedback");

function eggManagerMessage(message, isError = false) {
  eggManagerFeedback.textContent = message;
  eggManagerFeedback.className = "settings-feedback" + (isError ? " error" : "");
  eggManagerFeedback.hidden = false;
}

function renderEggCatalogue() {
  eggCatalogueList.replaceChildren();
  const query = eggCatalogueSearch.value.trim().toLowerCase();
  const matches = eggCatalogueState.entries.filter(entry =>
    [entry.name, entry.category, entry.description].some(value =>
      String(value || "").toLowerCase().includes(query)
    )
  );
  if (!matches.length) {
    const empty = document.createElement("p");
    empty.className = "conversation-empty";
    empty.textContent = query ? "No installation definitions match that search." : "The catalogue is empty. Refresh to check the official source.";
    eggCatalogueList.append(empty);
    return;
  }
  for (const entry of matches) {
    const item = document.createElement("article");
    item.className = "document-item egg-catalogue-item";
    const copy = document.createElement("div");
    copy.className = "document-copy";
    const name = document.createElement("strong");
    name.textContent = entry.name;
    const description = document.createElement("span");
    description.textContent = entry.description || "No description supplied.";
    const meta = document.createElement("span");
    meta.textContent = entry.category + " · Catalogue ID " + entry.id + " · Updated " + (entry.lastUpdated || "unknown");
    copy.append(name, description, meta);
    const actions = document.createElement("div");
    actions.className = "document-actions";
    const review = document.createElement("button");
    review.type = "button";
    review.className = "document-refresh";
    review.textContent = "Review versions";
    review.addEventListener("click", () => loadEggReview(entry.id));
    const download = document.createElement("button");
    download.type = "button";
    download.className = "document-refresh";
    download.textContent = "Fetch definition";
    download.addEventListener("click", () => fetchEggDefinition(entry.id, download));
    actions.append(review, download);
    item.append(copy, actions);
    eggCatalogueList.append(item);
  }
}

async function loadEggCatalogue() {
  eggCatalogueStatus.textContent = "Loading cached catalogue status…";
  eggManagerFeedback.hidden = true;
  try {
    const response = await fetch("/api/admin/eggs/catalogue", { headers: { Accept: "application/json" } });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || "Could not load the installation catalogue.");
    eggCatalogueState.entries = Array.isArray(result.entries) ? result.entries : [];
    const checked = result.last_checked_at ? new Date(result.last_checked_at).toLocaleString() : "never";
    const fetched = result.fetched_at ? new Date(result.fetched_at).toLocaleString() : "not yet";
    const status = result.status === "current" ? "Current" : result.status === "stale" ? "Stale — showing last known-good data" : "Not checked";
    eggCatalogueStatus.textContent = status + " · " + result.entry_count + " installation definitions · Last checked " + checked + " · Last successful fetch " + fetched;
    if (result.last_error_code) eggCatalogueStatus.textContent += " · Last error: " + result.last_error_code;
    renderEggCatalogue();
  } catch (error) {
    eggCatalogueStatus.textContent = error.message || "Could not load the installation catalogue.";
    eggCatalogueState.entries = [];
    renderEggCatalogue();
  }
}

async function refreshEggCatalogue() {
  const button = document.getElementById("egg-catalogue-refresh");
  button.disabled = true;
  button.textContent = "Refreshing…";
  try {
    const csrf = await getCsrfToken();
    const response = await fetch("/api/admin/eggs/catalogue/refresh", {
      method: "POST",
      headers: { "X-CSRF-Token": csrf, Accept: "application/json" },
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || "Catalogue refresh failed.");
    await loadEggCatalogue();
    if (result.status === "current") eggManagerMessage("Catalogue refreshed: " + result.entry_count + " installation definitions.");
    else eggManagerMessage("Refresh did not complete. Orinoco retained the last known-good catalogue.", true);
  } catch (error) {
    eggManagerMessage(error.message || "Catalogue refresh failed.", true);
  } finally {
    button.disabled = false;
    button.textContent = "Refresh catalogue";
  }
}

async function fetchEggDefinition(catalogueId, button) {
  button.disabled = true;
  const oldLabel = button.textContent;
  button.textContent = "Fetching…";
  try {
    const csrf = await getCsrfToken();
    const response = await fetch("/api/admin/eggs/catalogue/" + encodeURIComponent(catalogueId) + "/download", {
      method: "POST",
      headers: { "X-CSRF-Token": csrf, Accept: "application/json" },
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || "Installation definition download failed.");
    eggManagerMessage("Validated installation definition saved. SHA-256: " + result.downloaded_sha256);
    await loadEggReview(catalogueId);
  } catch (error) {
    eggManagerMessage(error.message || "Installation definition download failed.", true);
  } finally {
    button.disabled = false;
    button.textContent = oldLabel;
  }
}

async function loadEggReview(catalogueId) {
  eggReviewPanel.hidden = false;
  eggReviewContent.replaceChildren();
  const loading = document.createElement("p");
  loading.className = "conversation-empty";
  loading.textContent = "Loading installation definition history…";
  eggReviewContent.append(loading);
  eggCatalogueState.selectedId = catalogueId;
  try {
    const response = await fetch("/api/admin/eggs/catalogue/" + encodeURIComponent(catalogueId) + "/review", {
      headers: { Accept: "application/json" },
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || "Could not load installation definition review.");
    eggReviewContent.replaceChildren();
    if (!result.versions || !result.versions.length) {
      const empty = document.createElement("p");
      empty.className = "conversation-empty";
      empty.textContent = "No definition has been fetched yet. Use Fetch definition to create the first review snapshot.";
      eggReviewContent.append(empty);
    }
    for (const version of result.versions || []) {
      const item = document.createElement("article");
      item.className = "egg-version-item";
      const heading = document.createElement("strong");
      heading.textContent = version.name + " · " + new Date(version.fetched_at).toLocaleString();
      const checksum = document.createElement("code");
      checksum.textContent = "SHA-256 " + version.sha256;
      const changes = document.createElement("p");
      changes.textContent = version.change_count
        ? version.changes.map(change => change.field + (change.sensitive ? " (sensitive)" : "")).join(", ")
        : "No top-level changes against the previous stored version.";
      item.append(heading, checksum, changes);
      const exportButton = document.createElement("button");
      exportButton.type = "button";
      exportButton.className = "document-refresh";
      exportButton.textContent = "Export this JSON snapshot";
      exportButton.addEventListener("click", () => {
        window.location.assign("/api/admin/eggs/catalogue/" + encodeURIComponent(catalogueId) + "/export/" + encodeURIComponent(version.id));
      });
      item.append(exportButton);
      if (eggCatalogueState.requestId) {
        const linkButton = document.createElement("button");
        linkButton.type = "button";
        linkButton.className = "document-refresh";
        linkButton.textContent = "Link this version to setup request";
        linkButton.addEventListener("click", async () => {
          linkButton.disabled = true;
          try {
            const csrf = await getCsrfToken();
            const response = await fetch(
              "/api/admin/server-setup-requests/" + encodeURIComponent(eggCatalogueState.requestId) + "/definition",
              {
                method: "POST",
                headers: {
                  "Content-Type": "application/json",
                  "X-CSRF-Token": csrf,
                  Accept: "application/json",
                },
                credentials: "same-origin",
                body: JSON.stringify({
                  catalogue_id: catalogueId,
                  version_id: version.id,
                  sha256: version.sha256,
                }),
              }
            );
            const payload = await response.json().catch(() => ({}));
            if (!response.ok) throw new Error(payload.detail || "Could not link this definition to the request.");
            eggManagerMessage(
              "Validated definition linked to the setup request. The exact version and SHA-256 are pinned; import and Game Panel verification remain separate steps."
            );
            eggCatalogueState.requestId = null;
            await loadServerSetupAdminQueue();
          } catch (error) {
            eggManagerMessage(error.message || "Could not link this definition to the request.", true);
          } finally {
            linkButton.disabled = false;
          }
        });
        item.append(linkButton);
      }
      eggReviewContent.append(item);
    }
    eggReviewPanel.scrollIntoView({ behavior: "smooth", block: "nearest" });
  } catch (error) {
    eggReviewContent.replaceChildren();
    const failure = document.createElement("p");
    failure.className = "settings-feedback error";
    failure.textContent = error.message || "Could not load installation definition review.";
    eggReviewContent.append(failure);
  }
}

async function openEggManagerForSetupRequest(gameName, requestId) {
  if (!currentUser || currentUser.role !== "admin") return;
  const panel = document.getElementById("egg-manager-panel");
  if (!panel) return;
  eggCatalogueState.requestId = String(requestId || "");
  panel.hidden = false;
  panel.scrollIntoView({ behavior: "smooth", block: "start" });
  const search = document.getElementById("egg-catalogue-search");
  if (search) search.value = String(gameName || "").slice(0, 120);
  await loadEggCatalogue();
  await loadCustomDefinitions();
  if (search) {
    search.value = String(gameName || "").slice(0, 120);
    renderEggCatalogue();
  }
  eggManagerMessage(
    "Searching the trusted installation catalogue for " + String(gameName || "this request") +
    ". Fetch and review a suitable definition, then link its exact version to this request."
  );
}

document.getElementById("open-egg-manager").addEventListener("click", async () => {
  if (!currentUser || currentUser.role !== "admin") return;
  eggCatalogueState.requestId = null;
  const panel = document.getElementById("egg-manager-panel");
  panel.hidden = false;
  panel.scrollIntoView({ behavior: "smooth", block: "start" });
  await loadEggCatalogue();
  await loadCustomDefinitions();
});
document.getElementById("egg-catalogue-refresh").addEventListener("click", refreshEggCatalogue);
eggCatalogueSearch.addEventListener("input", renderEggCatalogue);



// Read-only comparison against definitions installed in the Cymru Hosting Game Panel.
async function compareInstalledEggs() {
  const button = document.getElementById("egg-compare-installed");
  const panel = document.getElementById("egg-installed-panel");
  const results = document.getElementById("egg-installed-results");
  const summary = document.getElementById("egg-installed-summary");
  button.disabled = true;
  button.textContent = "Checking Panel…";
  panel.hidden = false;
  results.replaceChildren();
  const loading = document.createElement("p");
  loading.className = "conversation-empty";
  loading.textContent = "Reading installed server definitions using the administrator read-only API key…";
  results.append(loading);
  try {
    const response = await fetch("/api/admin/eggs/installed", { headers: { Accept: "application/json" } });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || "Could not compare installed definitions.");
    results.replaceChildren();
    summary.textContent = result.installed_egg_count + " installed definitions · " + result.nest_count + " categories · checked " + new Date(result.checked_at).toLocaleString();
    const warning = document.createElement("p");
    warning.className = "settings-description";
    warning.textContent = "Important: matches are based only on normalised exact names. They are low-confidence hints, not proof that two definitions are the same. Do not update a definition without checking its source, author, variables and local customisations.";
    results.append(warning);
    for (const item of result.comparisons || []) {
      const article = document.createElement("article");
      article.className = "egg-version-item";
      const title = document.createElement("strong");
      title.textContent = item.catalogue_name + " — " + (item.status === "possible_name_match" ? "Possible name match" : "No name match found");
      article.append(title);
      if (item.matches && item.matches.length) {
        for (const match of item.matches) {
          const detail = document.createElement("p");
          detail.textContent = "Game Panel definition #" + match.panel_egg_id + " · " + match.panel_egg_name + " · Category: " + match.nest_name + " (#" + match.nest_id + ") · Panel updated: " + (match.updated_at || "unknown");
          article.append(detail);
        }
      } else {
        const detail = document.createElement("p");
        detail.textContent = item.warning;
        article.append(detail);
      }
      results.append(article);
    }
    if (result.unmatched_installed_eggs && result.unmatched_installed_eggs.length) {
      const heading = document.createElement("h4");
      heading.textContent = "Installed definitions without a catalogue name match";
      results.append(heading);
      for (const egg of result.unmatched_installed_eggs) {
        const line = document.createElement("p");
        line.className = "settings-description";
        line.textContent = "Game Panel definition #" + egg.panel_egg_id + " · " + egg.panel_egg_name + " · Category: " + egg.nest_name + " (#" + egg.nest_id + ")";
        results.append(line);
      }
    }
    eggManagerMessage("Installed definition comparison completed. No Game Panel settings or definitions were changed.");
    panel.scrollIntoView({ behavior: "smooth", block: "nearest" });
  } catch (error) {
    results.replaceChildren();
    const failure = document.createElement("p");
    failure.className = "settings-feedback error";
    failure.textContent = error.message || "Could not compare installed definitions.";
    results.append(failure);
    summary.textContent = "Comparison unavailable";
  } finally {
    button.disabled = false;
    button.textContent = "Compare with installed Game Panel definitions";
  }
}

document.getElementById("egg-compare-installed").addEventListener("click", compareInstalledEggs);

function customDefinitionTemplate() {
  return {
    name: "My Custom Game Server",
    author: "admin@example.invalid",
    description: "Replace this starter text with a reviewed description.",
    startup: "java -jar server.jar",
    config: { files: {}, startup: {}, logs: {}, stop: "stop" },
    scripts: {
      installation: {
        script: "echo install",
        container: "ghcr.io/example/installers:java",
        entrypoint: "bash"
      }
    },
    docker_images: { "Java 21": "ghcr.io/example/yolks:java_21" },
    variables: []
  };
}

async function loadCustomDefinitions() {
  const list = document.getElementById("custom-definition-list");
  list.replaceChildren();
  try {
    const response = await fetch("/api/admin/eggs/custom", { headers: { Accept: "application/json" } });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || "Could not load custom definitions.");
    if (!result.definitions || !result.definitions.length) {
      const empty = document.createElement("p");
      empty.className = "conversation-empty";
      empty.textContent = "No custom definitions have been created yet.";
      list.append(empty);
      return;
    }
    for (const definition of result.definitions) {
      const item = document.createElement("article");
      item.className = "egg-version-item";
      const title = document.createElement("strong");
      title.textContent = definition.name + " · Draft";
      const metadata = document.createElement("p");
      metadata.textContent = "Created " + new Date(definition.created_at).toLocaleString() + " · SHA-256 " + definition.sha256;
      const review = document.createElement("button");
      review.type = "button";
      review.className = "document-refresh";
      review.textContent = "Review and export";
      review.addEventListener("click", () => loadEggReview(definition.id));
      item.append(title, metadata, review);
      list.append(item);
    }
  } catch (error) {
    const failure = document.createElement("p");
    failure.className = "settings-feedback error";
    failure.textContent = error.message || "Could not load custom definitions.";
    list.append(failure);
  }
}

document.getElementById("custom-definition-template").addEventListener("click", () => {
  document.getElementById("custom-definition-json").value = JSON.stringify(customDefinitionTemplate(), null, 2);
  eggManagerMessage("Starter template inserted. Replace the example values and review every installation command before saving.");
});

document.getElementById("custom-definition-save").addEventListener("click", async () => {
  const button = document.getElementById("custom-definition-save");
  const editor = document.getElementById("custom-definition-json");
  let definition;
  try {
    definition = JSON.parse(editor.value);
    if (!definition || typeof definition !== "object" || Array.isArray(definition)) {
      throw new Error("The definition must be a JSON object.");
    }
  } catch (error) {
    eggManagerMessage(error.message || "Definition JSON is invalid.", true);
    return;
  }
  button.disabled = true;
  button.textContent = "Validating…";
  try {
    const csrf = await getCsrfToken();
    const response = await fetch("/api/admin/eggs/custom", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf, Accept: "application/json" },
      body: JSON.stringify({ definition })
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || "Custom definition could not be saved.");
    eggManagerMessage("Validated custom definition saved as a draft. SHA-256: " + result.sha256);
    await loadCustomDefinitions();
    await loadEggReview(result.id);
  } catch (error) {
    eggManagerMessage(error.message || "Custom definition could not be saved.", true);
  } finally {
    button.disabled = false;
    button.textContent = "Validate and save draft";
  }
});


// Administrator-managed trusted public knowledge sources.
async function loadTrustedKnowledgeSources() {
  const list = document.getElementById("trusted-source-list");
  const feedback = document.getElementById("trusted-source-feedback");
  list.replaceChildren();
  try {
    const response = await fetch("/api/admin/knowledge/sources", { headers: { Accept: "application/json" } });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || "Could not load trusted sources.");
    if (!result.sources.length) {
      const empty = document.createElement("p");
      empty.className = "conversation-empty";
      empty.textContent = "No trusted sources added yet.";
      list.append(empty);
      return;
    }
    for (const source of result.sources) {
      const item = document.createElement("article");
      item.className = "document-item";
      const copy = document.createElement("div");
      copy.className = "document-copy";
      const name = document.createElement("strong");
      name.textContent = source.label;
      const url = document.createElement("span");
      url.textContent = source.url;
      const meta = document.createElement("span");
      const priority = ({ high: "High priority", normal: "Normal priority", supporting: "Supporting source" })[source.priority] || source.priority;
      const eggScope = source.egg_id ? "Definition ID " + source.egg_id : (source.egg_name ? "definition " + source.egg_name : "All definitions");
      meta.textContent = (source.source_type === "github" ? "GitHub repository" : "Website") + " · " + source.category + " · " + priority + " · " + (source.product || "All products") + " · " + (source.version || "All versions") + " · " + eggScope + " · " + (source.enabled ? "Enabled" : "Paused");
      copy.append(name, url, meta);
      const actions = document.createElement("div");
      actions.className = "document-actions";
      const toggle = document.createElement("button");
      toggle.type = "button";
      toggle.className = "document-refresh";
      toggle.textContent = source.enabled ? "Pause" : "Enable";
      toggle.addEventListener("click", () => updateTrustedKnowledgeSource(source, !source.enabled));
      const remove = document.createElement("button");
      remove.type = "button";
      remove.className = "document-delete";
      remove.textContent = "Remove";
      remove.addEventListener("click", async () => {
        if (!window.confirm("Remove " + source.label + " from trusted sources?")) return;
        remove.disabled = true;
        try {
          const csrf = await getCsrfToken();
          const deletion = await fetch("/api/admin/knowledge/sources/" + source.id, { method: "DELETE", headers: { "X-CSRF-Token": csrf } });
          const payload = await deletion.json();
          if (!deletion.ok) throw new Error(payload.detail || "Could not remove source.");
          await loadTrustedKnowledgeSources();
        } catch (error) {
          showFeedback(feedback, error.message || "Could not remove source.", true);
          remove.disabled = false;
        }
      });
      const pageBudget = document.createElement("input");
      pageBudget.type = "number";
      pageBudget.min = "1";
      pageBudget.max = "250";
      pageBudget.step = "1";
      pageBudget.value = "100";
      pageBudget.setAttribute("aria-label", "Maximum pages to index");
      pageBudget.title = "Maximum pages to index (1–250)";
      pageBudget.className = "trusted-source-page-budget";
      pageBudget.disabled = !source.enabled;
      const research = document.createElement("button");
      research.type = "button";
      research.className = "document-refresh";
      research.textContent = "Research now";
      research.disabled = !source.enabled;
      research.addEventListener("click", async () => {
        const budget = Number.parseInt(pageBudget.value, 10);
        if (!Number.isInteger(budget) || budget < 1 || budget > 250) {
          showFeedback(feedback, "Choose a page limit between 1 and 250.", true);
          pageBudget.focus();
          return;
        }
        research.disabled = true;
        pageBudget.disabled = true;
        research.textContent = "Researching…";
        try {
          const csrf = await getCsrfToken();
          const response = await fetch("/api/admin/knowledge/sources/" + source.id + "/research?max_pages=" + budget, {
            method: "POST",
            headers: { "X-CSRF-Token": csrf, Accept: "application/json" },
          });
          const result = await response.json();
          if (!response.ok) throw new Error(result.detail || "Research failed.");
          showFeedback(
            feedback,
            "Indexed " + result.pages_stored + "/" + result.page_limit + " pages from " + source.label +
            " · " + result.pages_failed + " failed · " + result.pages_remaining + " queued · " +
            result.sitemaps_checked + " sitemaps checked."
          );
          await loadTrustedKnowledgeSources();
          await loadTrustedKnowledgePages(source.id, item);
        } catch (error) {
          showFeedback(feedback, error.message || "Research failed.", true);
        } finally {
          research.disabled = false;
          pageBudget.disabled = false;
          research.textContent = "Research now";
        }
      });
      actions.append(pageBudget, research, toggle, remove);
      item.append(copy, actions);
      list.append(item);
    }
  } catch (error) {
    showFeedback(feedback, error.message || "Could not load trusted sources.", true);
  }
}

async function loadTrustedKnowledgePages(sourceId, container) {
  const old = container.querySelector(".trusted-source-pages");
  if (old) old.remove();
  const response = await fetch("/api/admin/knowledge/sources/" + sourceId + "/pages", { headers: { Accept: "application/json" } });
  const result = await response.json();
  if (!response.ok) throw new Error(result.detail || "Could not load fetched pages.");
  const section = document.createElement("div");
  section.className = "trusted-source-pages";
  const heading = document.createElement("strong");
  heading.textContent = "Fetched reference pages";
  section.append(heading);
  for (const page of result.pages) {
    const link = document.createElement("a");
    link.href = page.url;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.textContent = page.title + " · " + page.fetched_at;
    section.append(link);
  }
  if (!result.pages.length) {
    const empty = document.createElement("span");
    empty.textContent = "No pages researched yet.";
    section.append(empty);
  }
  container.append(section);
}

async function updateTrustedKnowledgeSource(source, enabled) {
  const feedback = document.getElementById("trusted-source-feedback");
  try {
    const csrf = await getCsrfToken();
    const response = await fetch("/api/admin/knowledge/sources/" + source.id, {
      method: "PUT",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
      body: JSON.stringify({ label: source.label, category: source.category, priority: source.priority, enabled, product: source.product || null, version: source.version || null, source_type: source.source_type || "website", egg_id: source.egg_id || null, egg_name: source.egg_name || null, egg_author: source.egg_author || null }),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || "Could not update source.");
    await loadTrustedKnowledgeSources();
  } catch (error) {
    showFeedback(feedback, error.message || "Could not update source.", true);
  }
}

const trustedSourcesPanel = document.getElementById("trusted-sources-panel");
document.getElementById("open-trusted-sources").addEventListener("click", async () => {
  if (!currentUser || currentUser.role !== "admin") return;
  trustedSourcesPanel.hidden = false;
  trustedSourcesPanel.scrollIntoView({ behavior: "smooth", block: "start" });
  await loadTrustedKnowledgeSources();
});
document.getElementById("trusted-sources-refresh").addEventListener("click", loadTrustedKnowledgeSources);
document.getElementById("trusted-source-form").addEventListener("submit", async event => {
  event.preventDefault();
  if (!currentUser || currentUser.role !== "admin") return;
  const form = event.currentTarget;
  const button = document.getElementById("trusted-source-submit");
  const feedback = document.getElementById("trusted-source-feedback");
  button.disabled = true;
  feedback.hidden = true;
  try {
    const csrf = await getCsrfToken();
    const response = await fetch("/api/admin/knowledge/sources", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
      body: JSON.stringify({
        url: document.getElementById("trusted-source-url").value,
        label: document.getElementById("trusted-source-label").value,
        category: document.getElementById("trusted-source-category").value,
        priority: document.getElementById("trusted-source-priority").value,
        product: document.getElementById("trusted-source-product").value.trim() || null,
        version: document.getElementById("trusted-source-version").value.trim() || null,
        source_type: document.getElementById("trusted-source-type").value,
        egg_id: document.getElementById("trusted-source-egg-id").value.trim() || null,
        egg_name: document.getElementById("trusted-source-egg-name").value.trim() || null,
        egg_author: document.getElementById("trusted-source-egg-author").value.trim() || null,
      }),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || "Could not add trusted source.");
    form.reset();
    showFeedback(feedback, "Trusted source added. Use Research now to fetch its approved public documentation.");
    await loadTrustedKnowledgeSources();
  } catch (error) {
    showFeedback(feedback, error.message || "Could not add trusted source.", true);
  } finally {
    button.disabled = false;
  }
});

document.querySelector('[data-admin-action="shared-documents"]').addEventListener("click", () => {
  if (!currentUser || currentUser.role !== "admin") return;
  showDocumentsView();
  document.getElementById("shared-document-tools").scrollIntoView({ behavior: "smooth", block: "start" });
});
chatLink.addEventListener("click", event => {
  event.preventDefault();
  showChatView();
});
document.getElementById("documents-refresh").addEventListener("click", loadDocuments);
document.getElementById("private-document-form").addEventListener("submit", event => {
  event.preventDefault();
  uploadDocument("private-document-form", "private-document-file", "private-document-feedback", "/api/documents");
});
document.getElementById("shared-document-form").addEventListener("submit", event => {
  event.preventDefault();
  if (!currentUser || currentUser.role !== "admin") return;
  uploadDocument("shared-document-form", "shared-document-file", "shared-document-feedback", "/api/admin/shared-documents");
});

// Account settings, administrator account management and personal-memory controls.
function showFeedback(element, message, isError = false) {
  element.textContent = message;
  element.className = "settings-feedback" + (isError ? " error" : "");
  element.hidden = false;
}

async function loadAdminUsers() {
  const list = document.getElementById("admin-user-list");
  list.replaceChildren();
  try {
    const response = await fetch("/api/admin/users", { headers: { Accept: "application/json" } });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || "Could not load accounts.");

    for (const user of result.users) {
      const item = document.createElement("div");
      item.className = "admin-user";
      const copy = document.createElement("div");
      copy.className = "admin-user-copy";
      const name = document.createElement("strong");
      name.textContent = user.username + (currentUser && user.id === currentUser.id ? " (you)" : "");
      const detail = document.createElement("span");
      detail.textContent = user.role + " · " + (user.active ? "Active" : "Suspended");
      copy.append(name, detail);
      item.append(copy);

      if (!currentUser || user.id !== currentUser.id) {
        const action = document.createElement("button");
        action.type = "button";
        action.textContent = user.active ? "Suspend" : "Reactivate";
        if (user.active) action.classList.add("suspend");
        action.addEventListener("click", async () => {
          action.disabled = true;
          try {
            const csrf = await getCsrfToken();
            const update = await fetch("/api/admin/users/" + user.id, {
              method: "PATCH",
              headers: {
                "Content-Type": "application/json",
                "X-CSRF-Token": csrf,
              },
              body: JSON.stringify({ active: !user.active }),
            });
            const payload = await update.json();
            if (!update.ok) throw new Error(payload.detail || "Could not update account.");
            await loadAdminUsers();
          } catch (error) {
            window.alert(error.message || "Could not update account.");
            action.disabled = false;
          }
        });
        item.append(action);
      }
      list.append(item);
    }
  } catch (error) {
    const message = document.createElement("p");
    message.className = "settings-feedback error";
    message.textContent = error.message || "Could not load accounts.";
    list.append(message);
  }
}


async function loadPreferences() {
  const feedback = document.getElementById("preferences-feedback");
  try {
    const response = await fetch("/api/preferences", { headers: { Accept: "application/json" } });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || "Could not load response preferences.");
    document.getElementById("preference-voice").value = result.voice;
    document.getElementById("preference-tone").value = result.tone;
    document.getElementById("preference-detail").value = result.answer_detail;
    document.getElementById("preference-language").value = result.language || "auto";
    document.getElementById("preference-auto-save-memories").checked = result.auto_save_memories;
    feedback.hidden = true;
  } catch (error) {
    showFeedback(feedback, error.message || "Could not load response preferences.", true);
  }
}

async function loadAdminIdentity() {
  const feedback = document.getElementById("identity-feedback");
  const status = document.getElementById("identity-status");
  try {
    const response = await fetch("/api/admin/identity", { headers: { Accept: "application/json" } });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || "Could not load the identity profile.");
    const profile = result.pending || result.active;
    const fields = {
      name: "identity-name", creator: "identity-creator", organisation: "identity-organisation",
      purpose: "identity-purpose", background: "identity-background", introduction: "identity-introduction",
      project_url: "identity-url", core_personality: "identity-personality",
      response_length: "identity-response-length", language_policy: "identity-language-policy",
      advanced_guidance: "identity-advanced",
    };
    for (const [key, id] of Object.entries(fields)) document.getElementById(id).value = profile[key] || "";
    for (const key of ["humour_level", "warmth", "formality", "patience"]) {
      const input = document.getElementById("identity-" + key.replace("_level", ""));
      input.value = profile[key];
      document.getElementById("identity-" + key.replace("_level", "") + "-value").textContent = profile[key] + "%";
    }
    status.textContent = result.status === "pending_restart"
      ? "Pending version " + result.pending_version + " · active version " + result.active_version + " · restart required"
      : "Active version " + result.active_version + " · no pending changes";
    feedback.hidden = true;
  } catch (error) {
    showFeedback(feedback, error.message || "Could not load the identity profile.", true);
  }
}

async function loadAdminPersona() {
  const feedback = document.getElementById("persona-feedback");
  try {
    const response = await fetch("/api/admin/persona", { headers: { Accept: "application/json" } });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || "Could not load the core personality.");
    document.getElementById("core-persona").value = result.core_persona;
    document.getElementById("humour-level").value = result.humour_level;
    document.getElementById("humour-value").textContent = result.humour_level + "%";
    feedback.hidden = true;
  } catch (error) {
    showFeedback(feedback, error.message || "Could not load the core personality.", true);
  }
}

async function loadHostingStatus() {
  const status = document.getElementById("hosting-support-status");
  if (status) {
    status.textContent = "Cymru Hosting Game Panel accounts are linked privately in Discord. Open a DM with Orinoco and use /link. No customer API key is entered in this web interface.";
  }
  await loadCustomerServerSetupRequests();
}
async function loadHostingActionHistory() {
  const status = document.getElementById("hosting-action-history-status");
  const list = document.getElementById("hosting-action-history-list");
  const refresh = document.getElementById("hosting-action-history-refresh");
  if (!status || !list) return;
  if (refresh) refresh.disabled = true;
  status.textContent = "Loading your action history…";
  try {
    const response = await fetch("/api/hosting/actions?limit=50", {
      headers: { Accept: "application/json" },
      credentials: "same-origin",
    });
    const payload = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(payload.detail || "Could not load your action history.");
    list.replaceChildren();
    const latestByAction = new Map();
    for (const event of payload.events || []) {
      if (!latestByAction.has(event.action_ref)) latestByAction.set(event.action_ref, event);
    }
    const actions = Array.from(latestByAction.values());
    if (!actions.length) {
      list.textContent = "You haven't requested any server actions yet.";
    } else {
      for (const event of actions) {
        const item = document.createElement("div");
        item.className = "discord-channel-policy";
        const details = document.createElement("span");
        const parts = [
          event.action_ref,
          event.operation,
          event.status,
          event.server_identifier ? "Server " + event.server_identifier : "",
          event.created_at ? new Date(event.created_at).toLocaleString() : "",
          event.confirmation_state && event.confirmation_state !== "not_required"
            ? "Confirmation: " + event.confirmation_state : "",
          event.verification_status && event.verification_status !== "not_checked"
            ? "Verification: " + event.verification_status : "",
          event.result_summary || "",
        ].filter(Boolean);
        details.textContent = parts.join(" · ");
        item.appendChild(details);
        list.appendChild(item);
      }
    }
    status.textContent = "Showing " + actions.length + " of your most recent server actions.";
  } catch (error) {
    list.replaceChildren();
    status.textContent = error.message || "Could not load your action history.";
  } finally {
    if (refresh) refresh.disabled = false;
  }
}

const hostingActionHistoryRefresh = document.getElementById("hosting-action-history-refresh");
if (hostingActionHistoryRefresh) {
  hostingActionHistoryRefresh.addEventListener("click", loadHostingActionHistory);
}

async function loadHostingMonitoringOptOuts() {
  const container = document.getElementById("hosting-monitoring-optouts");
  container.replaceChildren();
  try {
    const response = await fetch("/api/hosting/monitoring", { headers: { Accept: "application/json" } });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || "Could not load monitoring preferences.");
    const active = (result.subscriptions || []).filter(subscription => subscription.enabled);
    container.hidden = active.length === 0;
    if (!active.length) return;
    const heading = document.createElement("p");
    heading.className = "settings-description";
    heading.textContent = "Existing monitoring consent";
    container.appendChild(heading);
    for (const subscription of active) {
      const row = document.createElement("div");
      row.className = "discord-channel-policy";
      const label = document.createElement("strong");
      label.textContent = (subscription.server_name || "Server") + " · " + subscription.server_identifier;
      row.appendChild(label);
      const note = document.createElement("p");
      note.className = "settings-description";
      note.textContent = "The operator has paused new monitoring checks. You can still withdraw consent.";
      row.appendChild(note);
      const button = document.createElement("button");
      button.type = "button";
      button.className = "dialog-cancel";
      button.textContent = "Withdraw monitoring consent";
      button.addEventListener("click", async () => {
        button.disabled = true;
        try {
          const csrf = await getCsrfToken();
          const revoke = await fetch("/api/hosting/monitoring/" + encodeURIComponent(subscription.server_identifier), {
            method: "DELETE",
            headers: { "X-CSRF-Token": csrf, Accept: "application/json" },
          });
          const revokeResult = await revoke.json();
          if (!revoke.ok) throw new Error(revokeResult.detail || "Could not withdraw monitoring consent.");
          showFeedback(document.getElementById("hosting-support-feedback"), "Monitoring consent withdrawn.");
          await loadHostingMonitoringOptOuts();
        } catch (error) {
          showFeedback(document.getElementById("hosting-support-feedback"), error.message || "Could not withdraw monitoring consent.", true);
        } finally {
          button.disabled = false;
        }
      });
      row.appendChild(button);
      container.appendChild(row);
    }
  } catch (error) {
    container.hidden = false;
    const message = document.createElement("p");
    message.className = "settings-feedback error";
    message.textContent = error.message || "Could not load monitoring preferences.";
    container.appendChild(message);
  }
}

async function loadHostingMonitoringNotifications() {
  const section = document.getElementById("hosting-monitoring-notifications");
  const list = document.getElementById("hosting-monitoring-notifications-list");
  if (!section || !list) return;
  list.replaceChildren();
  try {
    const response = await fetch("/api/hosting/monitoring/notifications?limit=30", {
      headers: { Accept: "application/json" },
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || "Could not load private hosting alerts.");
    const notifications = Array.isArray(result.notifications) ? result.notifications : [];
    section.hidden = notifications.length === 0;
    if (!notifications.length) return;
    const count = document.createElement("p");
    count.className = "settings-description";
    count.textContent = Number(result.unread_count || 0) + " unread hosting alert(s)";
    list.appendChild(count);
    for (const notification of notifications) {
      const item = document.createElement("article");
      item.className = "discord-channel-policy";
      const heading = document.createElement("strong");
      heading.textContent = notification.title || "Hosting alert";
      item.appendChild(heading);
      const body = document.createElement("p");
      body.textContent = notification.body || "";
      item.appendChild(body);
      const created = document.createElement("p");
      created.className = "settings-description";
      created.textContent = notification.created_at ? new Date(notification.created_at).toLocaleString() : "";
      item.appendChild(created);
      if (!notification.read_at) {
        const button = document.createElement("button");
        button.type = "button";
        button.className = "dialog-cancel";
        button.textContent = "Mark as read";
        button.addEventListener("click", async () => {
          button.disabled = true;
          try {
            const csrf = await getCsrfToken();
            const mark = await fetch(
              "/api/hosting/monitoring/notifications/" + encodeURIComponent(notification.notification_id) + "/read",
              { method: "POST", headers: { "X-CSRF-Token": csrf, Accept: "application/json" } }
            );
            const markResult = await mark.json();
            if (!mark.ok) throw new Error(markResult.detail || "Could not mark alert as read.");
            await loadHostingMonitoringNotifications();
          } catch (error) {
            showFeedback(document.getElementById("hosting-support-feedback"), error.message || "Could not mark alert as read.", true);
          } finally {
            button.disabled = false;
          }
        });
        item.appendChild(button);
      }
      list.appendChild(item);
    }
  } catch (error) {
    section.hidden = false;
    const message = document.createElement("p");
    message.className = "settings-feedback error";
    message.textContent = error.message || "Could not load private hosting alerts.";
    list.appendChild(message);
  }
}

async function loadHostingServers(gameStatusEnabled = false, monitoringEnabled = false, defaultMonitoringInterval = 900) {
  const list = document.getElementById("hosting-server-list");
  list.replaceChildren();
  try {
    const response = await fetch("/api/hosting/servers", { headers: { Accept: "application/json" } });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || "Could not load your Game Panel servers.");
    let monitoringSubscriptions = [];
    if (monitoringEnabled) {
      const monitoringResponse = await fetch("/api/hosting/monitoring", { headers: { Accept: "application/json" } });
      const monitoringResult = await monitoringResponse.json();
      if (!monitoringResponse.ok) throw new Error(monitoringResult.detail || "Could not load monitoring preferences.");
      monitoringSubscriptions = monitoringResult.subscriptions || [];
    }
    const subscriptionById = new Map(monitoringSubscriptions.map(subscription => [subscription.server_identifier, subscription]));
    if (!result.servers.length) {
      const empty = document.createElement("p");
      empty.className = "settings-description";
      empty.textContent = "No servers were returned for this Game Panel account.";
      list.appendChild(empty);
      return;
    }
    for (const server of result.servers) {
      const item = document.createElement("div");
      item.className = "discord-channel-policy";
      const label = document.createElement("strong");
      label.textContent = server.name + " · " + server.identifier;
      item.appendChild(label);
      if (monitoringEnabled) {
        const existingSubscription = subscriptionById.get(server.identifier);
        const intervalLabel = document.createElement("label");
        intervalLabel.textContent = "Monitoring interval";
        const intervalSelect = document.createElement("select");
        intervalSelect.setAttribute("aria-label", "Monitoring interval for " + server.name);
        for (const option of [
          { value: "600", label: "10 minutes" },
          { value: "900", label: "15 minutes" },
          { value: "1200", label: "20 minutes" },
          { value: "1800", label: "30 minutes" },
        ]) {
          const choice = document.createElement("option");
          choice.value = option.value;
          choice.textContent = option.label;
          intervalSelect.appendChild(choice);
        }
        intervalSelect.value = String(existingSubscription?.interval_seconds || defaultMonitoringInterval || 900);
        intervalLabel.appendChild(intervalSelect);
        item.appendChild(intervalLabel);
        const monitoringButton = document.createElement("button");
        monitoringButton.type = "button";
        monitoringButton.className = "dialog-cancel";
        monitoringButton.textContent = existingSubscription?.enabled ? "Opt out of monitoring" : "Opt in to monitoring";
        const monitoringNote = document.createElement("p");
        monitoringNote.className = "settings-description";
        if (existingSubscription?.enabled) {
          const checkedAt = existingSubscription.last_checked_at ? Date.parse(existingSubscription.last_checked_at) : NaN;
          const interval = Number(existingSubscription.effective_interval_seconds || existingSubscription.interval_seconds || 900);
          const stale = Number.isFinite(checkedAt)
            && (Date.now() - checkedAt > interval * 2000
              || Number(existingSubscription.scheduler_lag_seconds || 0) > 60);
          const lastChecked = Number.isFinite(checkedAt)
            ? new Date(checkedAt).toLocaleString()
            : "not checked yet";
          const nextDue = existingSubscription.next_due_at
            ? new Date(existingSubscription.next_due_at).toLocaleString()
            : "not scheduled";
          monitoringNote.textContent = "Read-only monitoring is enabled. Last check: " + lastChecked
            + " · state: " + (existingSubscription.last_state || "unknown")
            + " · next due: " + nextDue
            + (stale ? " · status is stale or delayed" : Number.isFinite(checkedAt) ? "" : " · first check is pending");
        } else {
          monitoringNote.textContent = "Monitoring is off unless you explicitly opt this server in. Checks are read-only and may be delayed when the Panel or Orinoco is busy.";
        }
        item.appendChild(monitoringButton);
        item.appendChild(monitoringNote);
        if (existingSubscription?.enabled) {
          const alertsLabel = document.createElement("label");
          const alertsCheckbox = document.createElement("input");
          alertsCheckbox.type = "checkbox";
          alertsCheckbox.checked = Boolean(existingSubscription.notifications_enabled);
          alertsCheckbox.addEventListener("change", async () => {
            alertsCheckbox.disabled = true;
            try {
              const csrf = await getCsrfToken();
              const response = await fetch(
                "/api/hosting/monitoring/" + encodeURIComponent(server.identifier) + "/notifications",
                {
                  method: "PUT",
                  headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf, Accept: "application/json" },
                  body: JSON.stringify({ enabled: alertsCheckbox.checked }),
                }
              );
              const result = await response.json();
              if (!response.ok) throw new Error(result.detail || "Could not update alert preferences.");
              existingSubscription.notifications_enabled = alertsCheckbox.checked;
              showFeedback(document.getElementById("hosting-support-feedback"), alertsCheckbox.checked
                ? "Private inbox alerts enabled for this server."
                : "Private inbox alerts disabled for this server.");
              await loadHostingMonitoringNotifications();
            } catch (error) {
              alertsCheckbox.checked = !alertsCheckbox.checked;
              showFeedback(document.getElementById("hosting-support-feedback"), error.message || "Could not update alert preferences.", true);
            } finally {
              alertsCheckbox.disabled = false;
            }
          });
          alertsLabel.appendChild(alertsCheckbox);
          alertsLabel.appendChild(document.createTextNode(" Send private Orinoco inbox alerts for incidents and recovery"));
          item.appendChild(alertsLabel);
        }
        monitoringButton.addEventListener("click", async () => {
          monitoringButton.disabled = true;
          try {
            const csrf = await getCsrfToken();
            const enabling = !existingSubscription?.enabled;
            const monitoringResponse = await fetch(
              "/api/hosting/monitoring/" + encodeURIComponent(server.identifier),
              {
                method: enabling ? "PUT" : "DELETE",
                headers: {
                  ...(enabling ? { "Content-Type": "application/json" } : {}),
                  "X-CSRF-Token": csrf,
                  Accept: "application/json",
                },
                ...(enabling ? { body: JSON.stringify({ interval_seconds: Number(intervalSelect.value) }) } : {}),
              }
            );
            const monitoringResult = await monitoringResponse.json();
            if (!monitoringResponse.ok) throw new Error(monitoringResult.detail || "Could not update monitoring consent.");
            showFeedback(
              document.getElementById("hosting-support-feedback"),
              enabling ? "You have opted this server in. Monitoring will start when the scheduler is available." : "Monitoring consent has been withdrawn."
            );
            await loadHostingServers(gameStatusEnabled, monitoringEnabled, defaultMonitoringInterval);
          } catch (error) {
            showFeedback(document.getElementById("hosting-support-feedback"), error.message || "Could not update monitoring consent.", true);
          } finally {
            monitoringButton.disabled = false;
          }
        });
      }
      const editionLabel = document.createElement("label");
      editionLabel.textContent = "Minecraft edition";
      const editionSelect = document.createElement("select");
      editionSelect.setAttribute("aria-label", "Minecraft edition for status checks");
      for (const option of [
        { value: "minecraft_java", label: "Java Edition (TCP)" },
        { value: "minecraft_bedrock", label: "Bedrock Edition (UDP)" },
      ]) {
        const choice = document.createElement("option");
        choice.value = option.value;
        choice.textContent = option.label;
        editionSelect.appendChild(choice);
      }
      editionLabel.appendChild(editionSelect);
      item.appendChild(editionLabel);
      const allocationButton = document.createElement("button");
      allocationButton.type = "button";
      allocationButton.className = "dialog-cancel";
      allocationButton.textContent = "Request ping approval";
      allocationButton.disabled = !gameStatusEnabled;
      allocationButton.title = gameStatusEnabled
        ? "Select the public allocation used by the selected Minecraft edition."
        : "Minecraft Java and Bedrock ping checks are disabled by the administrator.";
      item.appendChild(allocationButton);
      const allocationList = document.createElement("div");
      allocationList.className = "settings-actions";
      item.appendChild(allocationList);
      allocationButton.addEventListener("click", async () => {
        allocationButton.disabled = true;
        allocationList.replaceChildren();
        try {
          const allocationResponse = await fetch(
            "/api/hosting/servers/" + encodeURIComponent(server.identifier) + "/allocations",
            { headers: { Accept: "application/json" } }
          );
          const allocationResult = await allocationResponse.json();
          if (!allocationResponse.ok) throw new Error(allocationResult.detail || "Could not load server allocations.");
          if (!allocationResult.allocations.length) {
            const note = document.createElement("p");
            note.className = "settings-description";
            note.textContent = "No public IP allocation was returned. Private/container-only allocations cannot be pinged from Orinoco.";
            allocationList.appendChild(note);
            return;
          }
          for (const allocation of allocationResult.allocations) {
            const requestButton = document.createElement("button");
            requestButton.type = "button";
            requestButton.className = "dialog-cancel";
            requestButton.textContent = "Request approval · " + allocation.ip + ":" + allocation.port
              + (allocation.is_default ? " (default)" : "");
            requestButton.addEventListener("click", async () => {
              requestButton.disabled = true;
              try {
                const csrf = await getCsrfToken();
                const approvalResponse = await fetch(
                  "/api/hosting/servers/" + encodeURIComponent(server.identifier)
                    + (editionSelect.value === "minecraft_bedrock"
                      ? "/minecraft-bedrock-approval"
                      : "/minecraft-java-approval"),
                  {
                    method: "POST",
                    headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf, Accept: "application/json" },
                    body: JSON.stringify({ allocation_ip: allocation.ip, allocation_port: allocation.port }),
                  }
                );
                const approvalResult = await approvalResponse.json();
                if (!approvalResponse.ok) throw new Error(approvalResult.detail || "Could not request ping approval.");
                requestButton.textContent = "Approval requested (" + (editionSelect.value === "minecraft_bedrock" ? "Bedrock" : "Java") + ") · " + allocation.ip + ":" + allocation.port;
                const feedback = document.getElementById("hosting-support-feedback");
                showFeedback(feedback, "Your request has been sent to the Orinoco administrator. No ping will run until it is approved.");
              } catch (error) {
                requestButton.disabled = false;
                showFeedback(document.getElementById("hosting-support-feedback"), error.message || "Could not request ping approval.", true);
              }
            });
            allocationList.appendChild(requestButton);
          }
        } catch (error) {
          const note = document.createElement("p");
          note.className = "settings-feedback error";
          note.textContent = error.message || "Could not load server allocations.";
          allocationList.appendChild(note);
        } finally {
          allocationButton.disabled = !gameStatusEnabled;
        }
      });
      list.appendChild(item);
    }
  } catch (error) {
    const message = document.createElement("p");
    message.className = "settings-feedback error";
    message.textContent = error.message || "Could not load your Game Panel servers.";
    list.appendChild(message);
  }
}

document.getElementById("minecraft-approvals-refresh").addEventListener("click", loadGameServerApprovals);

async function loadGameServerApprovals() {
  const list = document.getElementById("minecraft-approval-list");
  const feedback = document.getElementById("minecraft-approval-feedback");
  list.replaceChildren();
  try {
    const response = await fetch("/api/admin/approvals/game-servers", { headers: { Accept: "application/json" } });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || "Could not load game-server endpoint approvals.");
    if (!result.approvals.length) {
      const empty = document.createElement("p");
      empty.className = "settings-description";
      empty.textContent = "There are no pending game-server endpoint requests.";
      list.appendChild(empty);
      feedback.hidden = true;
      return;
    }
    for (const approval of result.approvals) {
      const payload = approval.intent && approval.intent.payload ? approval.intent.payload : {};
      const item = document.createElement("div");
      item.className = "discord-channel-policy";
      const summary = document.createElement("p");
      const protocolLabel = payload.protocol === "raknet-unconnected-ping" && payload.transport === "udp" ? "Bedrock RakNet UDP" : (payload.protocol === "minecraft-java-status" && payload.transport === "tcp" ? "Minecraft Java TCP" : (payload.protocol === "valve-a2s-info" && payload.transport === "udp" ? "Rust / Valve A2S UDP" : "Unknown protocol"));
      summary.textContent = "Account " + approval.owner_user_id + " · server " + approval.intent.resource_id
        + " · " + protocolLabel + " · " + payload.hostname + ":" + payload.port
        + " · expires " + new Date(approval.expires_at).toLocaleString();
      item.appendChild(summary);
      for (const decision of [{ approve: true, label: "Approve status check" }, { approve: false, label: "Reject" }]) {
        const button = document.createElement("button");
        button.type = "button";
        button.className = decision.approve ? "login-submit" : "dialog-cancel";
        button.textContent = decision.label;
        button.addEventListener("click", async () => {
          button.disabled = true;
          try {
            const csrf = await getCsrfToken();
            const decisionResponse = await fetch(
              "/api/admin/approvals/game-servers/" + encodeURIComponent(approval.approval_id) + "/decision",
              {
                method: "POST",
                headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf, Accept: "application/json" },
                body: JSON.stringify({ owner_user_id: approval.owner_user_id, approve: decision.approve }),
              }
            );
            const decisionResult = await decisionResponse.json();
            if (!decisionResponse.ok) throw new Error(decisionResult.detail || "Could not update approval.");
            await loadGameServerApprovals();
          } catch (error) {
            button.disabled = false;
            showFeedback(feedback, error.message || "Could not update approval.", true);
          }
        });
        item.appendChild(button);
      }
      list.appendChild(item);
    }
    feedback.hidden = true;
  } catch (error) {
    showFeedback(feedback, error.message || "Could not load game-server endpoint approvals.", true);
  }
}

async function loadDiscordStatus() {
  const status = document.getElementById("discord-link-status");
  if (status) {
    status.textContent = "Customer linking is handled privately in Discord. Open a DM with Orinoco and use /link; no Orinoco web account or linking code is required.";
  }
}
async function loadDiscordChannelPolicies() {
  const list = document.getElementById("discord-channel-list");
  const feedback = document.getElementById("discord-channel-feedback");
  list.replaceChildren();
  try {
    const response = await fetch("/api/discord/admin/channels", { headers: { Accept: "application/json" } });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || "Could not load Discord channel policies.");
    if (!result.channels.length) {
      const empty = document.createElement("p");
      empty.className = "settings-description";
      empty.textContent = "No Discord channels are configured. The bot will not respond in any channel.";
      list.appendChild(empty);
      return;
    }
    for (const policy of result.channels) {
      const item = document.createElement("div");
      item.className = "discord-channel-policy";
      const description = document.createElement("span");
      description.textContent = "Guild " + policy.guild_id + " · Channel " + policy.channel_id +
        " · " + (policy.mode === "natural" ? "Natural" : "Mention-only") +
        " · " + (policy.enabled ? "Enabled" : "Disabled");
      const remove = document.createElement("button");
      remove.className = "dialog-cancel";
      remove.type = "button";
      remove.textContent = "Remove";
      remove.setAttribute("aria-label", "Remove Discord channel " + policy.channel_id);
      remove.addEventListener("click", async () => {
        remove.disabled = true;
        try {
          const csrf = await getCsrfToken();
          const deleted = await fetch(
            "/api/discord/admin/channels/" + encodeURIComponent(policy.guild_id) + "/" + encodeURIComponent(policy.channel_id),
            { method: "DELETE", headers: { "X-CSRF-Token": csrf } }
          );
          const result = await deleted.json();
          if (!deleted.ok) throw new Error(result.detail || "Could not remove channel policy.");
          showFeedback(feedback, "Channel policy removed. The channel is now default-deny.");
          await loadDiscordChannelPolicies();
        } catch (error) {
          showFeedback(feedback, error.message || "Could not remove channel policy.", true);
        } finally {
          remove.disabled = false;
        }
      });
      item.append(description, remove);
      list.appendChild(item);
    }
  } catch (error) {
    showFeedback(feedback, error.message || "Could not load Discord channel policies.", true);
  }
}

async function loadDiscordStaffGrants() {
  const list = document.getElementById("discord-staff-grant-list");
  const feedback = document.getElementById("discord-staff-feedback");
  if (!list) return;
  list.replaceChildren();
  try {
    const response = await fetch("/api/admin/discord/staff-grants", {
      headers: { Accept: "application/json" },
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || "Could not load Discord staff grants.");
    if (!result.grants.length) {
      const empty = document.createElement("p");
      empty.className = "settings-description";
      empty.textContent = "No Discord staff grants have been created. Privileged Discord access remains deny-by-default.";
      list.appendChild(empty);
      return;
    }
    for (const grant of result.grants) {
      const item = document.createElement("article");
      item.className = "discord-channel-policy";
      const summary = document.createElement("div");
      const heading = document.createElement("strong");
      heading.textContent = grant.role.toUpperCase() + " · Discord " + grant.discord_user_id;
      const detail = document.createElement("p");
      detail.className = "settings-description";
      const resources = grant.scope === "all" ? "All servers in verified customer account" : grant.resource_ids.join(", ");
      detail.textContent = "Verified Game Panel account " + grant.tenant_id + " · " + grant.scope +
        " · " + resources + " · " + grant.capabilities.join(", ") +
        " · " + (grant.revoked_at ? "Revoked" : (grant.expires_at ? "Expires " + new Date(grant.expires_at).toLocaleString() : "No expiry"));
      const reason = document.createElement("p");
      reason.className = "settings-description";
      reason.textContent = "Reason: " + grant.reason + " · Granted by admin account " + grant.granted_by_admin_user_id;
      summary.append(heading, detail, reason);

      const actions = document.createElement("div");
      actions.className = "settings-actions";
      const auditToggle = document.createElement("button");
      auditToggle.className = "dialog-cancel";
      auditToggle.type = "button";
      auditToggle.textContent = "View audit";
      const revoke = document.createElement("button");
      revoke.className = "dialog-cancel";
      revoke.type = "button";
      revoke.textContent = "Revoke";
      revoke.disabled = Boolean(grant.revoked_at);
      const audit = document.createElement("div");
      audit.className = "settings-description";
      audit.hidden = true;
      auditToggle.addEventListener("click", async () => {
        if (!audit.hidden) { audit.hidden = true; return; }
        auditToggle.disabled = true;
        try {
          const history = await fetch("/api/admin/discord/staff-grants/" + encodeURIComponent(grant.grant_id) + "/events", {
            headers: { Accept: "application/json" },
          });
          const data = await history.json();
          if (!history.ok) throw new Error(data.detail || "Could not load grant audit.");
          audit.replaceChildren();
          for (const event of data.events) {
            const line = document.createElement("p");
            line.textContent = event.event_type.toUpperCase() + " · Admin " +
              event.actor_admin_user_id + " · " + new Date(event.occurred_at).toLocaleString() +
              " · " + event.reason;
            audit.appendChild(line);
          }
          audit.hidden = false;
        } catch (error) {
          showFeedback(feedback, error.message || "Could not load grant audit.", true);
        } finally {
          auditToggle.disabled = false;
        }
      });
      revoke.addEventListener("click", async () => {
        if (!window.confirm("Revoke this Discord staff grant immediately?")) return;
        revoke.disabled = true;
        try {
          const csrf = await getCsrfToken();
          const deletion = await fetch("/api/admin/discord/staff-grants/" + encodeURIComponent(grant.grant_id), {
            method: "DELETE",
            headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
            body: JSON.stringify({ reason: "Revoked by an Orinoco administrator in the Admin Panel." }),
          });
          const data = await deletion.json();
          if (!deletion.ok) throw new Error(data.detail || "Could not revoke staff grant.");
          showFeedback(feedback, "Staff grant revoked and recorded in the audit history.");
          await loadDiscordStaffGrants();
        } catch (error) {
          showFeedback(feedback, error.message || "Could not revoke staff grant.", true);
          revoke.disabled = false;
        }
      });
      actions.append(auditToggle, revoke);
      item.append(summary, actions, audit);
      list.appendChild(item);
    }
  } catch (error) {
    showFeedback(feedback, error.message || "Could not load Discord staff grants.", true);
    const failed = document.createElement("p");
    failed.className = "settings-description";
    failed.textContent = "Staff grant list could not be loaded.";
    list.appendChild(failed);
  }
}

const discordStaffScope = document.getElementById("discord-staff-scope");
const discordStaffResources = document.getElementById("discord-staff-resources");
function updateDiscordStaffResourceState() {
  if (!discordStaffScope || !discordStaffResources) return;
  const all = discordStaffScope.value === "all";
  discordStaffResources.disabled = all;
  discordStaffResources.placeholder = all
    ? "Not used for all-server scope"
    : "Required for selected-server scope";
}
if (discordStaffScope && discordStaffResources) {
  discordStaffScope.addEventListener("change", updateDiscordStaffResourceState);
  updateDiscordStaffResourceState();
}

const discordStaffGrantForm = document.getElementById("discord-staff-grant-form");
if (discordStaffGrantForm) {
  discordStaffGrantForm.addEventListener("submit", async event => {
    event.preventDefault();
    const button = document.getElementById("discord-staff-grant-submit");
    const feedback = document.getElementById("discord-staff-feedback");
    button.disabled = true;
    try {
      const scope = document.getElementById("discord-staff-scope").value;
      const resources = scope === "all" ? [] : document.getElementById("discord-staff-resources").value
        .split(",").map(value => value.trim()).filter(Boolean);
      const capabilities = document.getElementById("discord-staff-capabilities").value
        .split(",").map(value => value.trim()).filter(Boolean);
      const expiryValue = document.getElementById("discord-staff-expiry").value;
      const expiresAt = expiryValue ? new Date(expiryValue) : null;
      if (expiryValue && Number.isNaN(expiresAt.getTime())) throw new Error("Choose a valid expiry date and time.");
      const csrf = await getCsrfToken();
      const response = await fetch("/api/admin/discord/staff-grants", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
        body: JSON.stringify({
          discord_user_id: document.getElementById("discord-staff-user-id").value.trim(),
          tenant_id: document.getElementById("discord-staff-tenant").value.trim(),
          role: document.getElementById("discord-staff-role").value,
          scope,
          resource_ids: resources,
          capabilities,
          reason: document.getElementById("discord-staff-reason").value.trim(),
          expires_at: expiresAt ? expiresAt.toISOString() : null,
        }),
      });
      const result = await response.json();
      if (!response.ok) throw new Error(result.detail || "Could not create Discord staff grant.");
      discordStaffGrantForm.reset();
      updateDiscordStaffResourceState();
      showFeedback(feedback, "Staff grant saved. It currently enables read-only server discovery only; live status and server administration remain unavailable.");
      await loadDiscordStaffGrants();
    } catch (error) {
      showFeedback(feedback, error.message || "Could not create Discord staff grant.", true);
    } finally {
      button.disabled = false;
    }
  });
}


// Host Worker CA status is read-only. The signer and offline root are provisioned
// separately by the operator; the Orinoco web process never creates CA keys.
let hostWorkerCAFingerprint = null;
const hostWorkerCAState = document.getElementById("host-worker-ca-state");
const hostWorkerCACopyButton = document.getElementById("host-worker-ca-copy");
const hostWorkerCACertificate = document.getElementById("host-worker-ca-certificate");
const hostWorkerCAFeedback = document.getElementById("host-worker-ca-feedback");

function setHostWorkerCAState(titleText, detailText, stateClass = "state-unknown") {
  if (!hostWorkerCAState) return;
  const indicator = hostWorkerCAState.querySelector(".admin-health-indicator");
  const title = hostWorkerCAState.querySelector("strong");
  const detail = hostWorkerCAState.querySelector("span:last-child");
  if (indicator) indicator.className = "admin-health-indicator " + stateClass;
  if (title) title.textContent = titleText;
  if (detail) detail.textContent = detailText;
}

async function loadHostWorkerCAStatus() {
  if (!hostWorkerCAState) return;
  setHostWorkerCAState("Checking isolated signer", "Checking the local signer socket and public root certificate.");
  try {
    const response = await fetch("/api/admin/host-worker/ca/status", {
      credentials: "same-origin",
      cache: "no-store",
      headers: { Accept: "application/json" },
    });
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.detail || "Host Worker signer state is unavailable.");
    if (payload.initialized === true && /^[a-f0-9]{64}$/.test(String(payload.fingerprint_sha256 || ""))) {
      hostWorkerCAFingerprint = String(payload.fingerprint_sha256);
      setHostWorkerCAState(
        "Isolated signer ready",
        "Pinned root SHA-256 fingerprint: " + hostWorkerCAFingerprint,
        "state-healthy"
      );
      if (hostWorkerCACopyButton) hostWorkerCACopyButton.hidden = false;
    } else {
      hostWorkerCAFingerprint = null;
      setHostWorkerCAState(
        "Isolated signer not ready",
        "Provision the separately versioned signer and offline-root chain using the operator runbook.",
        "state-unknown"
      );
      if (hostWorkerCACopyButton) hostWorkerCACopyButton.hidden = true;
    }
  } catch (error) {
    hostWorkerCAFingerprint = null;
    setHostWorkerCAState(
      "Isolated signer unavailable",
      error instanceof Error ? error.message : "Could not read signer state.",
      "state-warning"
    );
    if (hostWorkerCACopyButton) hostWorkerCACopyButton.hidden = true;
  }
}

if (hostWorkerCACopyButton && hostWorkerCACertificate) {
  hostWorkerCACopyButton.addEventListener("click", async () => {
    try {
      if (!hostWorkerCACertificate.value) {
        const response = await fetch("/api/admin/host-worker/ca/certificate", {
          credentials: "same-origin",
          cache: "no-store",
          headers: { Accept: "application/x-pem-file" },
        });
        if (!response.ok) {
          const payload = await response.json().catch(() => ({}));
          throw new Error(payload.detail || "Public root certificate is unavailable.");
        }
        hostWorkerCACertificate.value = await response.text();
        hostWorkerCACertificate.hidden = false;
      }
      await navigator.clipboard.writeText(hostWorkerCACertificate.value);
      if (hostWorkerCAFeedback) {
        hostWorkerCAFeedback.textContent = "Public offline-root certificate copied. It contains no private key.";
        hostWorkerCAFeedback.className = "settings-feedback";
        hostWorkerCAFeedback.hidden = false;
      }
    } catch (error) {
      hostWorkerCACertificate.focus();
      hostWorkerCACertificate.select();
      if (hostWorkerCAFeedback) {
        hostWorkerCAFeedback.textContent = error instanceof Error ? error.message : "Clipboard access unavailable; the public certificate is selected for copying.";
        hostWorkerCAFeedback.className = "settings-feedback error";
        hostWorkerCAFeedback.hidden = false;
      }
    }
  });
}
document.getElementById("discord-staff-refresh")?.addEventListener("click", loadDiscordStaffGrants);
document.getElementById("discord-staff-audit-refresh")?.addEventListener("click", loadDiscordStaffAccessEvents);


async function loadDiscordStaffAccessEvents() {
  const list = document.getElementById("discord-staff-access-audit");
  if (!list) return;
  list.replaceChildren();
  try {
    const response = await fetch("/api/admin/discord/staff-access-events?limit=100", {
      headers: { Accept: "application/json" }, cache: "no-store",
    });
    const result = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(result.detail || "Could not load staff access activity.");
    if (!result.events.length) {
      const empty = document.createElement("p");
      empty.className = "settings-description";
      empty.textContent = "No Discord staff command access has been recorded yet.";
      list.appendChild(empty);
      return;
    }
    for (const event of result.events) {
      const item = document.createElement("article");
      item.className = "discord-channel-policy";
      const heading = document.createElement("strong");
      heading.textContent = event.outcome.toUpperCase() + " · " + event.command_name +
        " · Discord " + event.discord_user_id;
      const detail = document.createElement("p");
      detail.className = "settings-description";
      const target = event.server_identifier
        ? "Server " + event.server_identifier
        : (event.tenant_id ? "Game Panel account " + event.tenant_id : "No tenant resolved");
      detail.textContent = "Guild " + (event.guild_id || "Direct message") + " · " +
        target + " · " + event.capability + " · " + event.reason_code;
      const time = document.createElement("p");
      time.className = "settings-description";
      time.textContent = new Date(event.occurred_at).toLocaleString();
      item.append(heading, detail, time);
      list.appendChild(item);
    }
  } catch (error) {
    const failed = document.createElement("p");
    failed.className = "settings-description";
    failed.textContent = error.message || "Could not load staff access activity.";
    list.appendChild(failed);
  }
}

async function loadDiscordBotCredentialStatus() {
  const status = document.getElementById("discord-credential-status");
  const remove = document.getElementById("discord-credential-remove");
  try {
    const response = await fetch("/api/discord/admin/credential", { headers: { Accept: "application/json" } });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || "Could not load Discord credential status.");
    status.textContent = result.configured
      ? "A Discord bot token is configured. The saved value is hidden."
      : "No Discord bot token is configured.";
    remove.disabled = !result.configured;
  } catch (error) {
    status.textContent = error.message || "Could not load Discord credential status.";
    remove.disabled = true;
  }
}

async function loadOperatorCredentialStatus() {
  const masterStatus = document.getElementById("integration-credentials-master-status");
  const saveButtons = document.querySelectorAll("[data-credential-save]");
  try {
    const response = await fetch("/api/admin/credentials", {
      headers: { Accept: "application/json" },
      credentials: "same-origin",
      signal: AbortSignal.timeout(15000),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || "Could not load integration credential status.");
    const masterReady = Boolean(result.master_encryption_key_configured);
    const masterPersistent = Boolean(result.master_encryption_key_persistent);
    const keyDiagnostics = result.master_encryption_key_diagnostics || {};
    const invalidKeyFile = keyDiagnostics.key_file_status === "invalid";
    const setupButton = document.getElementById("integration-credentials-encryption-setup");
    masterStatus.textContent = invalidKeyFile
      ? keyDiagnostics.environment_key_status === "valid"
        ? "The saved encryption key file is invalid. A valid environment key is present but is not active because the file takes precedence. Do not replace either key until existing credentials have been verified."
        : "The saved encryption key file is invalid or unreadable. Restore the original key file before changing credentials; do not generate a replacement key."
      : keyDiagnostics.file_and_environment_match === false
        ? "The persistent key file is active. The environment key differs and is ignored; keep the persistent key with the database."
        : masterPersistent
          ? "Secure credential storage is ready. Integration credentials are encrypted at rest."
          : masterReady
            ? "An existing deployment key was detected. You can move it into Orinoco-managed storage without changing it."
            : "Secure credential storage needs to be set up before integration credentials can be saved.";
    setupButton.hidden = masterPersistent || invalidKeyFile;
    for (const button of saveButtons) button.disabled = !masterReady;
    const groupStates = [
      ["credential-backup-status", result.backup_key_configured],
      ["credential-s3-status", result.s3_access_key_configured && result.s3_secret_key_configured],
      ["credential-pastebin-status", result.pastebin_api_key_configured],
      ["credential-whmcs-status", result.whmcs_api_identifier_configured && result.whmcs_api_secret_configured],
      ["credential-pterodactyl-application-status", result.pterodactyl_application_api_key_configured],
    ];
    for (const [id, configured] of groupStates) {
      const statusNode = document.getElementById(id);
      if (statusNode) statusNode.textContent = configured ? "Configured (value hidden)." : "Not fully configured.";
    }
    const removeStates = {
      backup_key: result.backup_key_configured,
      backup_s3_access_key_id: result.s3_access_key_configured,
      backup_s3_secret_access_key: result.s3_secret_key_configured,
      pastebin_api_key: result.pastebin_api_key_configured,
      whmcs_api_identifier: result.whmcs_api_identifier_configured,
      whmcs_api_secret: result.whmcs_api_secret_configured,
      pterodactyl_application_api_key: result.pterodactyl_application_api_key_configured,
    };
    for (const button of document.querySelectorAll("[data-remove-credential]")) {
      button.disabled = !removeStates[button.dataset.removeCredential];
    }
  } catch (error) {
    const message = error.name === "TimeoutError" || error.name === "AbortError"
      ? "Credential status check timed out. Check Orinoco's database and server logs, then refresh."
      : (error.message || "Could not load integration credential status.");
    masterStatus.textContent = message;
    for (const id of ["credential-backup-status", "credential-s3-status", "credential-pastebin-status", "credential-whmcs-status", "credential-pterodactyl-application-status"]) {
      const node = document.getElementById(id);
      if (node) node.textContent = message;
    }
    for (const button of saveButtons) button.disabled = true;
    for (const button of document.querySelectorAll("[data-remove-credential]")) button.disabled = true;
  }
}
document.getElementById("integration-credentials-encryption-setup").addEventListener("click", async event => {
  const button = event.currentTarget;
  button.disabled = true;
  try {
    const response = await fetch("/api/admin/credentials/encryption/setup", {
      method: "POST",
      headers: { "X-CSRF-Token": await getCsrfToken(), Accept: "application/json" },
      credentials: "same-origin",
    });
    const result = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(result.detail || "Could not set up secure credential storage.");
    showFeedback(document.getElementById("integration-credentials-master-status"), "Secure credential storage is ready. You can now save integration credentials.");
  } catch (error) {
    showFeedback(document.getElementById("integration-credentials-master-status"), error.message || "Could not set up secure credential storage.", true);
  } finally {
    await loadOperatorCredentialStatus();
  }
});
async function loadBusinessWebsiteStatus() {
  const resultNode = document.getElementById("business-website-sync-result");
  try {
    const response = await fetch("/api/admin/business/website/status", {
      headers: { Accept: "application/json" },
    });
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.detail || "Could not load website indexing status.");
    resultNode.hidden = false;
    if (!payload.configured) {
      resultNode.textContent = "Set the Business website URL in Admin settings to begin indexing.";
    } else if (!payload.indexed_pages) {
      resultNode.textContent = "No business website pages have been indexed yet.";
    } else {
      const when = payload.last_success_at
        ? new Date(payload.last_success_at).toLocaleString()
        : "no complete crawl recorded";
      resultNode.textContent = payload.indexed_pages + " pages currently indexed. Last complete crawl: " + when + "."
        + (payload.last_error_code ? " The latest indexing attempt failed; previously indexed pages were retained."
          : payload.complete === false ? " The most recent crawl was partial." : "");
    }
  } catch (error) {
    resultNode.hidden = false;
    resultNode.textContent = error.message || "Could not load website indexing status.";
  }
}

async function loadWhmcsCatalogueStatus() {
  const resultNode = document.getElementById("whmcs-catalogue-status");
  try {
    const response = await fetch("/api/admin/business/whmcs/status", {
      headers: { Accept: "application/json" },
    });
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.detail || "Could not load WHMCS catalogue status.");
    if (!payload.configured) {
      resultNode.textContent = "Set the WHMCS installation URL and save both API credentials to enable catalogue refresh.";
    } else if (!payload.fetched_at) {
      resultNode.textContent = "No WHMCS catalogue snapshot has been fetched yet.";
    } else {
      resultNode.textContent = "Cached " + payload.product_count + " products. Last refreshed: "
        + new Date(payload.fetched_at).toLocaleString()
        + ". Chat refreshes expired catalogue data before quoting prices.";
    }
  } catch (error) {
    resultNode.textContent = error.message || "Could not load WHMCS catalogue status.";
  }
}

document.getElementById("business-website-sync").addEventListener("click", async () => {
  const button = document.getElementById("business-website-sync");
  const resultNode = document.getElementById("business-website-sync-result");
  button.disabled = true;
  resultNode.hidden = false;
  resultNode.textContent = "Indexing public business website pages…";
  try {
    const csrf = await getCsrfToken();
    const response = await fetch("/api/admin/business/website/sync", {
      method: "POST",
      headers: { "X-CSRF-Token": csrf, Accept: "application/json" },
    });
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.detail || "Website indexing failed.");
    resultNode.textContent = payload.message
      + " Indexed " + payload.pages_indexed + " pages."
      + (payload.failed_pages ? " " + payload.failed_pages + " linked pages could not be read." : "");
    await loadBusinessWebsiteStatus();
  } catch (error) {
    resultNode.textContent = error.message || "Could not index the business website.";
  } finally {
    button.disabled = false;
  }
});

document.getElementById("whmcs-catalogue-test").addEventListener("click", async () => {
  const button = document.getElementById("whmcs-catalogue-test");
  const resultNode = document.getElementById("whmcs-catalogue-test-result");
  button.disabled = true;
  resultNode.hidden = false;
  resultNode.textContent = "Checking the read-only WHMCS product catalogue…";
  try {
    const csrf = await getCsrfToken();
    const response = await fetch("/api/admin/business/whmcs/test", {
      method: "POST",
      headers: { "X-CSRF-Token": csrf, Accept: "application/json" },
    });
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.detail || "WHMCS catalogue check failed.");
    const products = Array.isArray(payload.products) ? payload.products : [];
    const names = products.slice(0, 5).map((item) => item.name).filter((name) => typeof name === "string");
    resultNode.textContent = "Connected. WHMCS returned " + payload.product_count
      + " products using the read-only GetProducts action. The shared catalogue cache was refreshed."
      + (names.length ? " Examples: " + names.join(", ") + "." : "");
    await loadWhmcsCatalogueStatus();
  } catch (error) {
    resultNode.textContent = error.message || "Could not verify the WHMCS connection.";
  } finally {
    button.disabled = false;
  }
});

let applicationSettings = [];
let applicationSettingsOriginal = new Map();

const APPLICATION_SETTING_PRESENTATION = {
  "ai.model": {
    title: "Local AI model",
    description: "The language model Orinoco runs on this server. Larger models may answer better but need more memory and processing power.",
  },
  "ai.auto_download_model": {
    title: "Download the model when needed",
    description: "When enabled, Orinoco downloads the selected model after restart if it is not already installed. This uses disk space and network bandwidth.",
  },
  "ai.context": {
    title: "Conversation memory (context length)",
    description: "How much conversation and reference text the model can consider at once, measured in tokens. Higher values can improve long conversations but use more RAM. 2048 is the lower-memory choice; 4096 is a balanced starting point.",
  },
  "ai.threads": {
    title: "CPU threads for AI replies",
    description: "How many CPU threads local AI generation can use. Leave at 0 (automatic) unless you have measured spare CPU capacity; higher values can slow game servers sharing this VPS.",
  },
  "ai.cpu_mode": {
    title: "CPU usage mode",
    description: "Controls how aggressively Orinoco uses the processor. Automatic is the sensible starting point; conservative leaves more room for other services; performance may increase CPU pressure.",
    choices: {
      auto: "Automatic (recommended)",
      conservative: "Conservative (leave more CPU free)",
      performance: "Performance (uses more CPU)",
    },
  },
  "ai.keep_alive": {
    title: "Keep the AI model loaded",
    description: "How long the model stays in RAM after a reply. Longer keeps responses ready but reserves memory; shorter frees memory sooner but the next reply may take longer.",
  },
  "modules.web_research": { title: "Let Orinoco research the web", description: "Allows Orinoco to use the configured SearXNG search service. Requires a working search service and its URL in Research & knowledge." },
  "modules.business_knowledge": { title: "Use Cymru Hosting website knowledge", description: "Allows Orinoco to use information indexed from the public business website. Configure the website and run an index from Business website & WHMCS." },
  "modules.sales_assistant": { title: "Enable hosting sales assistance", description: "Allows Orinoco to recommend active products from the WHMCS catalogue. It does not place orders or create support tickets." },
  "modules.discord": { title: "Enable Discord text assistant", description: "Turns on Orinoco's Discord text responses. Bot credentials and channel permissions are configured separately." },
  "modules.hosting_support": { title: "Enable Game Panel customer support", description: "Allows customer-authorised hosting support using the configured Cymru Hosting Game Panel connection. The Game Panel address and integration credentials are managed separately." },
  "modules.hosting_monitoring": { title: "Enable customer server monitoring", description: "Allows read-only health checks for servers belonging to customers who explicitly opt in. This does not grant power-control permission." },
  "modules.game_server_status": { title: "Enable game server status checks", description: "Allows approved Minecraft Java and Bedrock status checks. It does not grant server administration access." },
  "hosting.panel_url": { title: "Cymru Hosting Game Panel address", description: "The HTTPS address of the Cymru Hosting Game Panel. This is not the API key; add the API credential in Integration credentials." },
  "hosting.customer_power_actions_enabled": { title: "Allow customer start, stop and restart requests", description: "A high-impact permission. Customers must be linked to the server, confirm the exact action, and pass Game Panel permission checks. Keep disabled unless you intentionally offer this feature." },
  "hosting.monitoring_interval_seconds": { title: "How often to check customer servers", description: "The normal interval between read-only checks for opted-in customers. Longer intervals reduce API and network load. The scheduler may delay checks further when busy or rate-limited.", choices: { "600": "Every 10 minutes", "900": "Every 15 minutes", "1200": "Every 20 minutes", "1800": "Every 30 minutes" } },
  "hosting.monitoring_max_concurrency": { title: "How many server checks can run together", description: "Maximum simultaneous monitoring checks across all customers. Higher values increase CPU, network and Panel API load; keep this low on a small VPS." },
  "backups.enabled": { title: "Run Orinoco's automatic encrypted backups", description: "Enables Orinoco's own daily backup scheduler. This is separate from Game Panel backups; check the destination and encryption credentials before enabling." },
  "backups.time": { title: "Daily backup time", description: "Local server time (24-hour clock). Confirm the server timezone under General." },
  "backups.retention_days": { title: "How long to keep local backups", description: "Completed local backups older than this number of days may be removed. Longer retention uses more disk space." },
  "backups.s3_endpoint": { title: "Off-site backup storage address", description: "Optional HTTPS endpoint for S3-compatible storage. Access keys are stored separately in Integration credentials." },
  "backups.s3_bucket": { title: "Off-site backup bucket", description: "Private S3-compatible bucket used for encrypted backup files. Create it with suitable access restrictions before configuring." },
  "backups.s3_region": { title: "Off-site storage region", description: "Region configured by your S3-compatible storage provider.", choices: { "us-east-1": "US East", "us-west-2": "US West", "eu-west-1": "Europe West (Ireland)", "eu-west-2": "Europe West (London)", "eu-central-1": "Europe Central (Frankfurt)", "ap-southeast-1": "Asia Pacific (Singapore)", "ap-northeast-1": "Asia Pacific (Tokyo)", auto: "Automatic / provider-specific" } },
  "backups.s3_prefix": { title: "Off-site backup folder prefix", description: "Optional folder-like prefix inside the bucket to keep Orinoco backups organised." },
  "documents.user_quota_bytes": { title: "Private document storage per customer", description: "Total space each customer can use for their own uploaded documents. Increasing this can grow disk usage quickly." },
  "documents.user_quota_files": { title: "Private documents per customer", description: "Maximum number of files each customer may keep in their private document area." },
  "documents.shared_quota_bytes": { title: "Shared document library storage", description: "Total space available to documents uploaded by administrators for shared use." },
  "documents.shared_quota_files": { title: "Files in the shared document library", description: "Maximum number of files in the administrator-managed shared library." },
  "limits.memories_per_user": { title: "Saved memories per customer", description: "Maximum personal memories retained for each account. Higher limits increase database storage." },
  "limits.chat_requests_per_minute": { title: "Chat requests allowed per customer", description: "Maximum web chat submissions from one account in a rolling minute. This is a rate limit, not a response-speed setting." },
  "limits.max_pending_generations": { title: "How many chat requests may wait", description: "Additional requests that can wait while the local model is busy. This does not make the model generate more replies at once; larger queues can mean longer waits." },
  "limits.request_body_bytes": { title: "Maximum upload/request size", description: "Maximum size of one incoming HTTP request. Keep this aligned with the reverse-proxy limit in front of Orinoco." },

  "system.timezone": {
    title: "Server time zone",
    description: "Controls the local time used for scheduled backups and other scheduled tasks. Choose the zone where the Orinoco server operates, not necessarily the administrator's current location.",
    choices: { "Europe/London": "United Kingdom (London)", "Europe/Dublin": "Ireland (Dublin)", "Europe/Paris": "Central Europe (Paris)", "Europe/Berlin": "Central Europe (Berlin)", UTC: "UTC (no daylight-saving change)", "America/New_York": "US Eastern", "America/Los_Angeles": "US Pacific", "Asia/Tokyo": "Japan (Tokyo)", "Australia/Sydney": "Australia (Sydney)" },
    searchTerms: "clock local time daylight saving timezone scheduled task backup time",
  },
  "research.searxng_url": {
    title: "Search service address",
    description: "Enter your own SearXNG service URL. You can add fallback URLs separated by commas or new lines. Orinoco needs a reachable search service before web research can work.",
    searchTerms: "web search internet research searxng provider search engine url endpoint",
  },
  "research.auto_search": {
    title: "Automatically look up current information",
    description: "Lets Orinoco search for up-to-date facts when a question involves releases, compatibility, security or troubleshooting. Requires the Web research module and a working search service.",
    searchTerms: "latest current version release look up internet search automatically research",
  },
  "research.cache_enabled": {
    title: "Reuse recent search results",
    description: "Caches public search evidence so repeated questions can reuse fresh results instead of making another search. Original user queries are not stored by this cache.",
    searchTerms: "cache speed faster reuse search results web research",
  },
  "research.answer_cache_enabled": {
    title: "Reuse eligible research answers",
    description: "Caches completed answers only when they use public research and contain no private conversation, memory, document or customer context.",
    searchTerms: "answer cache repeated question faster reuse public information",
  },
  "research.cache_ttl_minutes": {
    title: "How long search results stay fresh",
    description: "The number of minutes cached public search evidence may be reused before Orinoco must search again. Shorter periods refresh information more often; longer periods reduce repeat searches.",
    searchTerms: "cache expiry freshness lifetime minutes refresh old results",
  },
  "discord.dm_support_enabled": {
    title: "Allow private Discord support messages",
    description: "Allows customers to ask general questions in a private message to Orinoco. Customer-specific server information still requires a linked Orinoco account.",
    searchTerms: "discord direct message dm private support",
  },
  "discord.queue_size": {
    title: "How many Discord messages can wait",
    description: "Maximum incoming messages held for processing at once. A larger queue can absorb bursts but may create longer waits; keep it modest on smaller VPS plans.",
    searchTerms: "discord backlog queue waiting messages slow replies capacity",
  },
  "discord.user_rate_limit": {
    title: "Message limit per Discord user",
    description: "Maximum accepted messages from one linked Discord user in a rolling minute. This helps prevent one user from filling the queue.",
    searchTerms: "discord spam rate limit throttle per person user messages",
  },
  "discord.channel_rate_limit": {
    title: "Message limit per Discord channel",
    description: "Maximum accepted messages across one Discord channel in a rolling minute. This helps busy channels avoid overwhelming the queue.",
    searchTerms: "discord spam rate limit throttle busy channel messages",
  },
  "discord.ack_delay_seconds": {
    title: "Wait before showing a processing message",
    description: "How long Orinoco waits before posting an acknowledgement. Quick replies stay uncluttered, while longer requests still get a visible response.",
    searchTerms: "discord acknowledgement processing notice delay response reassurance",
  },
  "discord.ack_processing_message": {
    title: "Message shown while Orinoco is working",
    description: "Text posted when a request takes longer than the acknowledgement delay. Keep it short and reassuring.",
    searchTerms: "discord acknowledgement processing working reply message copy",
  },
  "discord.ack_queued_message": {
    title: "Message shown when a request is queued",
    description: "Text posted when Orinoco accepts a request but must wait for the current model task to finish.",
    searchTerms: "discord queued waiting backlog acknowledgement message",
  },
  "discord.ack_error_message": {
    title: "Message shown when a request fails",
    description: "Friendly text posted when a queued Discord request cannot be completed.",
    searchTerms: "discord error failed request message failure notice",
  },
  "discord.reassurance_enabled": {
    title: "Send one reassurance for long requests",
    description: "If a request is still running after the configured delay, Orinoco can send one follow-up reassurance. It is cancelled if the request completes or fails.",
    searchTerms: "discord long slow request still working reassurance follow up",
  },
  "discord.reassurance_delay_seconds": {
    title: "When to send the reassurance",
    description: "How long to wait after the first processing or queued notice before sending one follow-up. The allowed range is 5–600 seconds.",
    searchTerms: "discord slow reply waiting reassurance follow up delay seconds",
  },
  "discord.reassurance_message_en": {
    title: "Reassurance message (English)",
    description: "The English follow-up Orinoco sends at most once while a request is still processing.",
    searchTerms: "discord english reassurance message still working waiting",
  },
  "discord.reassurance_message_cy": {
    title: "Reassurance message (Welsh)",
    description: "The Welsh follow-up Orinoco sends at most once while a request is still processing.",
    searchTerms: "discord welsh cymraeg reassurance message dal yn gweithio aros",
  },
};
const APPLICATION_SETTING_GROUP_PRESENTATION = {
  "General": {
    title: "General",
    description: "Regional and core Orinoco behaviour.",
  },
  "AI & performance": {
    title: "AI & performance",
    description: "Model selection and local inference resource controls.",
  },
  "Modules": {
    title: "Modules",
    description: "Enable or disable supported Orinoco capabilities. A switch does not replace integration credentials or health checks.",
  },
  "Web research": {
    title: "Research & knowledge",
    description: "Search provider, automatic research and cache behaviour.",
  },
  "Hosting support": {
    title: "Cymru Hosting Game Panel",
    description: "Panel connection settings, customer power-action policy and monitoring capacity.",
  },
  "Business knowledge": {
    title: "Business website & WHMCS",
    description: "Public website indexing and WHMCS catalogue configuration.",
  },
  "Discord": {
    title: "Discord behaviour",
    description: "Queue limits, rate limits, acknowledgements and long-request reassurance. Bot credentials and channel permissions are managed separately.",
  },
  "Backups": {
    title: "Storage & backups",
    description: "Backup schedule, retention and off-site destination. Keep encryption keys in the dedicated credentials area.",
  },
  "Documents": {
    title: "Document storage",
    description: "Per-user and shared-library storage quotas.",
  },
  "Privacy & memory": {
    title: "Privacy & memory",
    description: "Memory-saving policy and related privacy controls.",
  },
  "Privacy & security": {
    title: "Privacy & security",
    description: "Secure session-cookie and trusted reverse-proxy settings.",
  },
  "Capacity & storage": {
    title: "Advanced capacity limits",
    description: "Less frequently changed request, memory and queue limits. Change these only when you understand the resource impact.",
  },
};

function applicationSettingUnitHint(setting, value) {
  const bytes = {
    "limits.request_body_bytes": "Maximum size of one incoming HTTP request.",
    "documents.user_quota_bytes": "Combined private document allowance per user.",
    "documents.shared_quota_bytes": "Combined allowance for the shared document library.",
  };
  if (Object.prototype.hasOwnProperty.call(bytes, setting.key)) {
    const amount = Number(value);
    if (Number.isFinite(amount) && amount >= 0) {
      const mib = amount / (1024 * 1024);
      const gib = amount / (1024 * 1024 * 1024);
      const readable = gib >= 1 ? `${gib.toLocaleString(undefined, { maximumFractionDigits: 2 })} GiB` : `${mib.toLocaleString(undefined, { maximumFractionDigits: 2 })} MiB`;
      return `${bytes[setting.key]} Enter the value in bytes. Current value: ${readable} (${amount.toLocaleString()} bytes).`;
    }
    return `${bytes[setting.key]} Enter the value in bytes (1024 bytes = 1 KiB; 1,048,576 bytes = 1 MiB).`;
  }
  const hints = {
    "ai.threads": "0 = automatic resource-aware thread selection. Higher values can increase CPU pressure; change cautiously.",
    "ai.context": "Measured in tokens. Larger context windows use more memory; 2048 is the lower-memory option.",
    "ai.keep_alive": "Ollama duration format, for example 15m or 30s. Longer values keep model memory occupied between requests.",
    "limits.max_pending_generations": "Waiting requests only; this does not increase the number of simultaneous model generations.",
    "discord.queue_size": "Maximum messages waiting for processing, not the number processed simultaneously.",
    "hosting.monitoring_max_concurrency": "Maximum simultaneous checks across all opted-in customers. Higher values increase API and network load.",
    "hosting.monitoring_interval_seconds": "Seconds between normal checks. The scheduler may extend this under load or provider rate limits.",
    "limits.request_body_bytes": "Enter the maximum HTTP body size in bytes.",
  };
  return hints[setting.key] || "";
}

function createApplicationSettingControl(setting) {
  const wrapper = document.createElement("div");
  wrapper.className = "application-setting";
  const presentation = APPLICATION_SETTING_PRESENTATION[setting.key] || {};
  wrapper.dataset.searchTerms = presentation.searchTerms || "";
  const label = document.createElement("label");
  const id = "application-setting-" + setting.key.replace(/[^a-z0-9-]/gi, "-");
  label.htmlFor = id;
  label.textContent = presentation.title || setting.title;
  const shownValue = setting.has_pending_change ? setting.pending_value : setting.current_value;
  const description = document.createElement("p");
  description.className = "settings-description";
  description.textContent = presentation.description || setting.description;
  const unitHintText = applicationSettingUnitHint(setting, shownValue);
  let control;
  if (setting.type === "boolean") {
    control = document.createElement("input");
    control.type = "checkbox";
    control.checked = Boolean(shownValue);
  } else if (Array.isArray(setting.choices) && setting.choices.length > 0 && setting.choices.includes(String(shownValue))) {
    control = document.createElement("select");
    for (const choice of setting.choices) {
      const option = document.createElement("option");
      option.value = choice;
      option.textContent = presentation.choices?.[choice] || choice;
      control.append(option);
    }
    control.value = String(shownValue);
  } else {
    const longTextSetting = setting.type === "string" && Number.isInteger(setting.max_length) && setting.max_length >= 500;
    control = document.createElement(longTextSetting ? "textarea" : "input");
    if (longTextSetting) {
      control.rows = 3;
      control.maxLength = setting.max_length;
      control.spellcheck = true;
    } else {
      control.type = setting.key === "backups.time" ? "time" : (setting.type === "integer" ? "number" : "text");
      if (setting.type === "integer") {
        if (Number.isInteger(setting.minimum)) control.min = String(setting.minimum);
        if (Number.isInteger(setting.maximum)) control.max = String(setting.maximum);
        control.step = "1";
      }
      if (setting.type === "string" && Number.isInteger(setting.max_length)) control.maxLength = setting.max_length;
    }
    control.value = String(shownValue ?? "");
  }
  const isEmpty = shownValue === "" || shownValue === null || shownValue === undefined;
  if (isEmpty && typeof setting.example === "string" && setting.example.trim()) control.placeholder = setting.example;
  control.id = id;
  control.dataset.settingKey = setting.key;
  control.dataset.settingType = setting.type;
  control.classList.add("application-setting-control");
  const status = document.createElement("small");
  status.className = "application-setting-status";
  status.textContent = setting.has_pending_change ? "Saved · restart required to apply" : "Active";
  wrapper.append(label, control, description);
  if (unitHintText) {
    const unitHint = document.createElement("small");
    unitHint.className = "application-setting-example";
    unitHint.textContent = unitHintText;
    wrapper.append(unitHint);
  }
  if (isEmpty && typeof setting.example === "string" && setting.example.trim()) {
    const example = document.createElement("small");
    example.className = "application-setting-example";
    example.textContent = "Example — not a saved value: " + setting.example;
    wrapper.append(example);
  }
  wrapper.append(status);
  return wrapper;
}

function readApplicationSettingValue(control) {
  if (control.dataset.settingType === "boolean") return control.checked;
  if (control.dataset.settingType === "integer") {
    if (control.value.trim() === "") throw new Error("Enter a whole number for " + (control.labels[0]?.textContent || "this setting") + ".");
    const value = Number(control.value);
    if (!Number.isSafeInteger(value)) throw new Error("Enter a valid whole number.");
    if (control.min !== "" && value < Number(control.min)) throw new Error("Value must be at least " + control.min + ".");
    if (control.max !== "" && value > Number(control.max)) throw new Error("Value must be no more than " + control.max + ".");
    return value;
  }
  return control.value;
}

function applicationSettingGroupHasChanges(group) {
  return Array.from(group.querySelectorAll(".application-setting-control")).some(control => {
    try { return readApplicationSettingValue(control) !== applicationSettingsOriginal.get(control.dataset.settingKey); }
    catch { return true; }
  });
}

function updateApplicationSettingGroupState(group) {
  const button = group.querySelector("[data-save-setting-group]");
  if (button) button.disabled = !applicationSettingGroupHasChanges(group);
  group.querySelectorAll(".application-setting-control").forEach(control => {
    const original = applicationSettingsOriginal.get(control.dataset.settingKey);
    const changed = (() => { try { return readApplicationSettingValue(control) !== original; } catch { return true; } })();
    const status = control.closest(".application-setting")?.querySelector(".application-setting-status");
    if (status && changed) status.textContent = "Unsaved changes";
    else if (status) {
      const setting = applicationSettings.find(item => item.key === control.dataset.settingKey);
      status.textContent = setting?.has_pending_change ? "Saved · restart required to apply" : "Active";
    }
  });
}

async function loadApplicationSettings() {
  const status = document.getElementById("application-settings-status");
  const groups = document.getElementById("application-settings-groups");
  status.textContent = "Loading settings…";
  groups.replaceChildren();
  try {
    const response = await fetch("/api/admin/settings", { headers: { Accept: "application/json" } });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || "Could not load application settings.");
    applicationSettings = Array.isArray(result.settings) ? result.settings : [];
    applicationSettingsOriginal = new Map(applicationSettings.map(item => [item.key, item.has_pending_change ? item.pending_value : item.current_value]));
    const grouped = new Map();
    for (const setting of applicationSettings) {
      if (!grouped.has(setting.group)) grouped.set(setting.group, []);
      grouped.get(setting.group).push(setting);
    }
    for (const [groupName, settings] of grouped) {
      const section = document.createElement("section");
      section.className = "application-settings-group";
      section.dataset.settingGroup = groupName;
      const heading = document.createElement("div");
      heading.className = "application-settings-group-heading";
      const presentation = APPLICATION_SETTING_GROUP_PRESENTATION[groupName] || {
        title: groupName,
        description: "Application settings in this category.",
      };
      const title = document.createElement("h4");
      title.textContent = presentation.title;
      const groupDescription = document.createElement("p");
      groupDescription.className = "settings-description application-settings-group-description";
      groupDescription.textContent = presentation.description;
      const save = document.createElement("button");
      save.type = "button";
      save.className = "dialog-cancel application-settings-group-save";
      save.dataset.saveSettingGroup = "true";
      save.textContent = "Save " + presentation.title;
      save.disabled = true;
      heading.append(title, save);
      section.append(heading, groupDescription);
      for (const setting of settings) section.append(createApplicationSettingControl(setting));
      const feedback = document.createElement("p");
      feedback.className = "settings-feedback application-settings-group-feedback";
      feedback.setAttribute("role", "status");
      feedback.setAttribute("aria-live", "polite");
      feedback.hidden = true;
      section.append(feedback);
      groups.append(section);
      section.addEventListener("input", () => updateApplicationSettingGroupState(section));
      section.addEventListener("change", () => updateApplicationSettingGroupState(section));
    }
    status.textContent = result.restart_required
      ? "Saved settings are waiting for an Orinoco restart. Unsaved edits are marked separately."
      : "Settings loaded. Each category can be saved independently; restart only when a saved setting requires it.";
    filterApplicationSettings();
  } catch (error) {
    status.textContent = error.message || "Could not load application settings.";
  }
}

function filterApplicationSettings() {
  const query = document.getElementById("application-settings-search").value.trim().toLocaleLowerCase();
  const resultSummary = document.getElementById("application-settings-search-results");
  let matchedSettings = 0;
  let totalSettings = 0;
  document.querySelectorAll(".application-settings-group").forEach(group => {
    const groupText = [
      group.querySelector(".application-settings-group-heading")?.textContent || "",
      group.querySelector(".application-settings-group-description")?.textContent || "",
      group.dataset.settingGroup || "",
    ].join(" ").toLocaleLowerCase();
    const groupMatches = Boolean(query) && groupText.includes(query);
    let visible = 0;
    group.querySelectorAll(".application-setting").forEach(item => {
      const searchableText = [item.textContent, item.dataset.searchTerms || ""].join(" ").toLocaleLowerCase();
      const match = !query || groupMatches || searchableText.includes(query);
      item.hidden = !match;
      totalSettings += 1;
      if (match) { visible += 1; matchedSettings += 1; }
    });
    group.hidden = visible === 0;
  });
  if (resultSummary) {
    resultSummary.textContent = !query
      ? `Showing all ${totalSettings} settings across their categories.`
      : matchedSettings
        ? `Found ${matchedSettings} of ${totalSettings} settings matching “${document.getElementById("application-settings-search").value.trim()}”.`
        : `No settings found for “${document.getElementById("application-settings-search").value.trim()}”. Try a simpler term such as “Discord”, “CPU”, “backup” or “waiting”.`;
  }
}

async function saveApplicationSettings(group) {
  const button = group.querySelector("[data-save-setting-group]");
  const feedback = group.querySelector(".application-settings-group-feedback");
  const values = {};
  try {
    for (const control of group.querySelectorAll(".application-setting-control")) {
      const value = readApplicationSettingValue(control);
      if (value !== applicationSettingsOriginal.get(control.dataset.settingKey)) values[control.dataset.settingKey] = value;
    }
  } catch (error) {
    showFeedback(feedback, error.message, true);
    return;
  }
  if (!Object.keys(values).length) {
    showFeedback(feedback, "There are no changes in this category.");
    updateApplicationSettingGroupState(group);
    return;
  }
  button.disabled = true;
  try {
    const csrf = await getCsrfToken();
    const response = await fetch("/api/admin/settings", {
      method: "PUT",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf, Accept: "application/json" },
      body: JSON.stringify({ settings: values }),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || "Could not save settings.");
    for (const [key, value] of Object.entries(values)) applicationSettingsOriginal.set(key, value);
    applicationSettings = applicationSettings.map(item => {
      if (!Object.prototype.hasOwnProperty.call(values, item.key)) return item;
      const hasPending = values[item.key] !== item.current_value;
      return { ...item, pending_value: values[item.key], has_pending_change: hasPending, activation: hasPending ? "restart_required" : "active" };
    });
    group.querySelectorAll(".application-setting-control").forEach(control => {
      const setting = applicationSettings.find(item => item.key === control.dataset.settingKey);
      const status = control.closest(".application-setting")?.querySelector(".application-setting-status");
      if (status && Object.prototype.hasOwnProperty.call(values, control.dataset.settingKey)) {
        status.textContent = setting?.has_pending_change ? "Saved · restart required to apply" : "Saved · active";
      }
    });
    showFeedback(feedback, result.message || "This category has been saved. Check the status above for restart requirements.");
  } catch (error) {
    showFeedback(feedback, error.message || "Could not save settings.", true);
  } finally {
    updateApplicationSettingGroupState(group);
  }
}

document.getElementById("application-settings-search").addEventListener("input", filterApplicationSettings);
document.getElementById("application-settings-groups").addEventListener("click", event => {
  const button = event.target.closest("[data-save-setting-group]");
  if (button) saveApplicationSettings(button.closest(".application-settings-group"));
});
document.getElementById("application-settings-refresh").addEventListener("click", loadApplicationSettings);

let settingsHubTrigger = null;

function showSettingsHub() {
  document.getElementById("settings-hub").hidden = false;
  document.querySelectorAll("[data-settings-panel]").forEach(panel => { panel.hidden = true; });
  document.getElementById("settings-back").hidden = true;
  document.getElementById("settings-title").textContent = "Account settings";
  document.getElementById("settings-hub-admin").hidden = !currentUser || currentUser.role !== "admin";
  const returnTarget = settingsHubTrigger && settingsHubTrigger.isConnected && !settingsHubTrigger.disabled
    ? settingsHubTrigger
    : document.querySelector("#settings-hub [data-settings-open]");
  settingsHubTrigger = null;
  returnTarget?.focus();
}

function showSettingsPanel(panelId) {
  const panel = document.querySelector('[data-settings-panel="' + panelId + '"]');
  if (!panel || !currentUser) return;
  if (panelId.startsWith("admin-") && currentUser.role !== "admin") return;
  document.getElementById("settings-hub").hidden = true;
  document.querySelectorAll("[data-settings-panel]").forEach(item => { item.hidden = item !== panel; });
  document.getElementById("settings-back").hidden = false;
  const heading = panel.querySelector("h3");
  document.getElementById("settings-title").textContent = heading ? heading.textContent : "Account settings";
  panel.scrollIntoView({ block: "start" });
  if (heading) {
    heading.setAttribute("tabindex", "-1");
    heading.focus({ preventScroll: true });
  }
}

document.querySelectorAll("[data-settings-open]").forEach(button => {
  button.addEventListener("click", async () => {
    const panelId = button.dataset.settingsOpen;
    settingsHubTrigger = button;
    showSettingsPanel(panelId);
    if (panelId === "preferences") await loadPreferences();
    if (panelId === "discord-settings") await loadDiscordStatus();
    if (panelId === "hosting-settings") await loadHostingStatus();
    if (panelId === "admin-tools") { await loadAdminUsers(); await loadGameServerApprovals(); }
    if (panelId === "admin-credentials") await loadOperatorCredentialStatus();
    if (panelId === "admin-business-knowledge") { await loadBusinessWebsiteStatus(); await loadWhmcsCatalogueStatus(); }
    if (panelId === "admin-discord-tools") { await loadDiscordBotCredentialStatus(); await loadDiscordChannelPolicies(); }
    if (panelId === "admin-app-settings") await loadApplicationSettings();
    if (panelId === "admin-identity-tools") await loadAdminIdentity();
    if (panelId === "admin-persona-tools") await loadAdminPersona();
  });
});
document.getElementById("settings-back").addEventListener("click", showSettingsHub);

settingsButton.addEventListener("click", () => {
  if (!currentUser) return;
  document.getElementById("password-feedback").hidden = true;
  document.getElementById("user-feedback").hidden = true;
  document.getElementById("preferences-feedback").hidden = true;
  document.getElementById("persona-feedback").hidden = true;
  document.getElementById("password-form").reset();
  document.getElementById("create-user-form").reset();
  settingsHubTrigger = null;
  settingsDialog.showModal();
  showSettingsHub();
});

document.getElementById("settings-close").addEventListener("click", () => settingsDialog.close());
document.getElementById("discord-credential-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = document.getElementById("discord-credential-save");
  const input = document.getElementById("discord-bot-token");
  const feedback = document.getElementById("discord-credential-feedback");
  button.disabled = true;
  try {
    const csrf = await getCsrfToken();
    const response = await fetch("/api/discord/admin/credential", {
      method: "PUT",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf, Accept: "application/json" },
      body: JSON.stringify({ bot_token: input.value }),
    });
    input.value = "";
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || "Could not save the Discord bot token.");
    showFeedback(feedback, "Bot token encrypted and saved. Restart Orinoco from the Game Panel to reconnect Discord.");
    await loadDiscordBotCredentialStatus();
  } catch (error) {
    input.value = "";
    showFeedback(feedback, error.message || "Could not save the Discord bot token.", true);
  } finally {
    input.value = "";
    button.disabled = false;
  }
});

document.getElementById("discord-credential-remove").addEventListener("click", async () => {
  const button = document.getElementById("discord-credential-remove");
  const feedback = document.getElementById("discord-credential-feedback");
  button.disabled = true;
  try {
    const csrf = await getCsrfToken();
    const response = await fetch("/api/discord/admin/credential", {
      method: "DELETE",
      headers: { "X-CSRF-Token": csrf, Accept: "application/json" },
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || "Could not remove the Discord bot token.");
    showFeedback(feedback, result.configured
      ? "Saved token removed. The legacy deployment token is still available; restart Orinoco to apply."
      : "Saved token removed. Discord will not connect until a bot token is configured; restart Orinoco.");
    await loadDiscordBotCredentialStatus();
  } catch (error) {
    showFeedback(feedback, error.message || "Could not remove the Discord bot token.", true);
  } finally {
    button.disabled = false;
  }
});

document.getElementById("discord-channel-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = document.getElementById("discord-channel-submit");
  const feedback = document.getElementById("discord-channel-feedback");
  button.disabled = true;
  try {
    const csrf = await getCsrfToken();
    const response = await fetch("/api/discord/admin/channels", {
      method: "PUT",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
      body: JSON.stringify({
        guild_id: document.getElementById("discord-guild-id").value.trim(),
        channel_id: document.getElementById("discord-channel-id").value.trim(),
        enabled: document.getElementById("discord-channel-enabled").checked,
        mode: document.getElementById("discord-channel-mode").value,
      }),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || "Could not save Discord channel policy.");
    showFeedback(feedback, "Channel policy saved. Discord access remains limited to configured channels.");
    document.getElementById("discord-guild-id").value = "";
    document.getElementById("discord-channel-id").value = "";
    await loadDiscordChannelPolicies();
  } catch (error) {
    showFeedback(feedback, error.message || "Could not save Discord channel policy.", true);
  } finally {
    button.disabled = false;
  }
});

document.getElementById("preferences-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const feedback = document.getElementById("preferences-feedback");
  const button = document.getElementById("preferences-submit");
  button.disabled = true;
  try {
    const csrf = await getCsrfToken();
    const response = await fetch("/api/preferences", {
      method: "PUT",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
      body: JSON.stringify({
        voice: document.getElementById("preference-voice").value,
        tone: document.getElementById("preference-tone").value,
        answer_detail: document.getElementById("preference-detail").value,
        language: document.getElementById("preference-language").value,
        auto_save_memories: document.getElementById("preference-auto-save-memories").checked,
      }),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || "Could not save response preferences.");
    showFeedback(feedback, "Your response preferences have been saved.");
  } catch (error) {
    showFeedback(feedback, error.message || "Could not save response preferences.", true);
  } finally {
    button.disabled = false;
  }
});

document.getElementById("identity-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const feedback = document.getElementById("identity-feedback");
  const button = document.getElementById("identity-submit");
  button.disabled = true;
  const value = id => document.getElementById(id).value;
  try {
    const csrf = await getCsrfToken();
    const response = await fetch("/api/admin/identity", {
      method: "PUT",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
      body: JSON.stringify({
        name: value("identity-name"), creator: value("identity-creator"),
        organisation: value("identity-organisation"), purpose: value("identity-purpose"),
        background: value("identity-background"), introduction: value("identity-introduction"),
        project_url: value("identity-url"), core_personality: value("identity-personality"),
        humour_level: Number(value("identity-humour")), warmth: Number(value("identity-warmth")),
        formality: Number(value("identity-formality")), patience: Number(value("identity-patience")),
        response_length: value("identity-response-length"), language_policy: value("identity-language-policy"),
        advanced_guidance: value("identity-advanced"),
      }),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || "Could not save the identity profile.");
    document.getElementById("identity-status").textContent =
      "Pending version " + result.pending_version + " · active version " + result.active_version + " · restart required";
    showFeedback(feedback, "Identity saved. It will become active after Orinoco restarts.");
  } catch (error) {
    showFeedback(feedback, error.message || "Could not save the identity profile.", true);
  } finally {
    button.disabled = false;
  }
});

for (const key of ["humour", "warmth", "formality", "patience"]) {
  document.getElementById("identity-" + key).addEventListener("input", event => {
    document.getElementById("identity-" + key + "-value").textContent = event.target.value + "%";
  });
}

document.getElementById("humour-level").addEventListener("input", (event) => {
  document.getElementById("humour-value").textContent = event.target.value + "%";
});

document.getElementById("persona-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const feedback = document.getElementById("persona-feedback");
  const button = document.getElementById("persona-submit");
  button.disabled = true;
  try {
    const csrf = await getCsrfToken();
    const response = await fetch("/api/admin/persona", {
      method: "PUT",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
      body: JSON.stringify({
        core_persona: document.getElementById("core-persona").value,
        humour_level: Number(document.getElementById("humour-level").value),
      }),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || "Could not save the core personality.");
    document.getElementById("core-persona").value = result.core_persona;
    document.getElementById("humour-level").value = result.humour_level;
    document.getElementById("humour-value").textContent = result.humour_level + "%";
    showFeedback(feedback, "The shared Orinoco personality has been saved.");
  } catch (error) {
    showFeedback(feedback, error.message || "Could not save the core personality.", true);
  } finally {
    button.disabled = false;
  }
});

document.getElementById("password-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const feedback = document.getElementById("password-feedback");
  const currentPassword = document.getElementById("current-password").value;
  const newPassword = document.getElementById("new-password").value;
  const confirmation = document.getElementById("confirm-password").value;
  if (newPassword !== confirmation) {
    showFeedback(feedback, "The new passwords do not match.", true);
    return;
  }

  const button = document.getElementById("password-submit");
  button.disabled = true;
  try {
    const csrf = await getCsrfToken();
    const response = await fetch("/api/auth/password", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
      body: JSON.stringify({ current_password: currentPassword, new_password: newPassword }),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || "Could not update password.");
    document.getElementById("password-form").reset();
    showFeedback(feedback, "Your password has been updated.");
  } catch (error) {
    showFeedback(feedback, error.message || "Could not update password.", true);
  } finally {
    button.disabled = false;
  }
});

document.getElementById("create-user-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const feedback = document.getElementById("user-feedback");
  const button = document.getElementById("create-user-submit");
  button.disabled = true;
  try {
    const csrf = await getCsrfToken();
    const response = await fetch("/api/admin/users", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
      body: JSON.stringify({
        username: document.getElementById("new-username").value,
        password: document.getElementById("new-user-password").value,
      }),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || "Could not create account.");
    document.getElementById("create-user-form").reset();
    showFeedback(feedback, "Account created. Share the temporary password securely.");
    await loadAdminUsers();
  } catch (error) {
    showFeedback(feedback, error.message || "Could not create account.", true);
  } finally {
    button.disabled = false;
  }
});


let cachedMemories = [];

function renderMemories() {
  const list = document.getElementById("memory-list");
  const query = document.getElementById("memory-search").value.trim().toLocaleLowerCase();
  const sourceFilter = document.getElementById("memory-source-filter").value;
  const sortOrder = document.getElementById("memory-sort").value;
  const count = document.getElementById("memory-count");
  list.replaceChildren();

  let visible = cachedMemories.filter((memory) => {
    const matchesQuery = !query || memory.content.toLocaleLowerCase().includes(query);
    const matchesSource = sourceFilter === "all" || memory.source === sourceFilter;
    return matchesQuery && matchesSource;
  });
  visible.sort((a, b) => {
    if (sortOrder === "az") return a.content.localeCompare(b.content, undefined, { sensitivity: "base" });
    const aTime = Date.parse(a.updated_at || a.created_at || "") || 0;
    const bTime = Date.parse(b.updated_at || b.created_at || "") || 0;
    return sortOrder === "oldest" ? aTime - bTime : bTime - aTime;
  });

  count.textContent = visible.length + " of " + cachedMemories.length + " memories";
  if (!cachedMemories.length) {
    const empty = document.createElement("p");
    empty.className = "conversation-empty";
    empty.textContent = "No memories saved yet.";
    list.append(empty);
    return;
  }
  if (!visible.length) {
    const empty = document.createElement("p");
    empty.className = "conversation-empty";
    empty.textContent = "No memories match those filters. Try another search or choose All memories.";
    list.append(empty);
    return;
  }

  for (const memory of visible) {
    const item = document.createElement("div");
    item.className = "admin-user memory-item";
    const copy = document.createElement("div");
    copy.className = "admin-user-copy";
    const body = document.createElement("span");
    body.textContent = memory.content;
    const source = document.createElement("span");
    source.className = "memory-source";
    source.textContent = memory.source === "automatic" ? "Saved by Orinoco" : "Added by you";
    copy.append(body, source);

    const edit = document.createElement("button");
    edit.type = "button";
    edit.textContent = "Edit";
    edit.addEventListener("click", async () => {
      const revised = window.prompt("Edit this memory", memory.content);
      if (revised === null || !revised.trim() || revised.trim() === memory.content) return;
      try {
        const csrf = await getCsrfToken();
        const update = await fetch("/api/memories/" + memory.id, {
          method: "PATCH",
          headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
          body: JSON.stringify({ content: revised }),
        });
        const payload = await update.json();
        if (!update.ok) throw new Error(payload.detail || "Could not update memory.");
        await loadMemories();
      } catch (error) {
        window.alert(error.message || "Could not update memory.");
      }
    });

    const remove = document.createElement("button");
    remove.type = "button";
    remove.textContent = "Delete";
    remove.className = "suspend";
    remove.addEventListener("click", async () => {
      if (!window.confirm("Delete this memory? Encrypted backups may retain previous copies until their retention expires.")) return;
      try {
        const csrf = await getCsrfToken();
        const deletion = await fetch("/api/memories/" + memory.id, {
          method: "DELETE",
          headers: { "X-CSRF-Token": csrf },
        });
        const payload = await deletion.json();
        if (!deletion.ok) throw new Error(payload.detail || "Could not delete memory.");
        await loadMemories();
      } catch (error) {
        window.alert(error.message || "Could not delete memory.");
      }
    });

    item.append(copy, edit, remove);
    list.append(item);
  }
}

async function loadMemories() {
  const list = document.getElementById("memory-list");
  list.replaceChildren();
  try {
    const response = await fetch("/api/memories", { headers: { Accept: "application/json" } });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || "Could not load memories.");
    cachedMemories = Array.isArray(result.memories) ? result.memories : [];
    renderMemories();
  } catch (error) {
    cachedMemories = [];
    const message = document.createElement("p");
    message.className = "settings-feedback error";
    message.textContent = error.message || "Could not load memories.";
    list.append(message);
  }
}

document.getElementById("memory-search").addEventListener("input", renderMemories);
document.getElementById("memory-source-filter").addEventListener("change", renderMemories);
document.getElementById("memory-sort").addEventListener("change", renderMemories);

memoriesLink.addEventListener("click", event => {
  event.preventDefault();
  if (!currentUser) {
    loginDialog.showModal();
    document.getElementById("login-username").focus();
    return;
  }
  showMemoriesView();
});

document.getElementById("memory-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const feedback = document.getElementById("memory-feedback");
  const button = document.getElementById("memory-submit");
  button.disabled = true;
  try {
    const csrf = await getCsrfToken();
    const response = await fetch("/api/memories", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
      body: JSON.stringify({ content: document.getElementById("memory-content").value }),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || "Could not save memory.");
    document.getElementById("memory-form").reset();
    showFeedback(feedback, "Memory saved to your private account.");
    await loadMemories();
  } catch (error) {
    showFeedback(feedback, error.message || "Could not save memory.", true);
  } finally {
    button.disabled = false;
  }
});



document.getElementById("research-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!currentUser) {
    loginDialog.showModal();
    return;
  }
  const query = document.getElementById("research-query").value.trim();
  const feedback = document.getElementById("research-feedback");
  const results = document.getElementById("research-results");
  const button = document.getElementById("research-submit");
  if (query.length < 3) return;
  button.disabled = true;
  button.textContent = "Searching…";
  feedback.hidden = true;
  results.replaceChildren();
  try {
    const response = await fetch("/api/research/search?q=" + encodeURIComponent(query), {
      headers: { Accept: "application/json" },
    });
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.detail || "Web search is unavailable.");
    if (!payload.results.length) {
      showFeedback(feedback, "No results were returned for that search.", true);
      return;
    }
    let displayedResults = 0;
    for (const result of payload.results) {
      const safeUrl = safeExternalUrl(result.url);
      if (!safeUrl) continue;
      const card = document.createElement("article");
      card.className = "research-result";
      const heading = document.createElement("h2");
      const link = document.createElement("a");
      link.href = safeUrl;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      link.textContent = result.title;
      heading.append(link);
      const summary = document.createElement("p");
      summary.textContent = result.content || "No summary was provided by the search service.";
      const url = document.createElement("div");
      url.className = "result-url";
      url.textContent = safeUrl;
      card.append(heading, summary, url);
      results.append(card);
      displayedResults += 1;
    }
    if (!displayedResults) {
      showFeedback(feedback, "The search service returned no safe HTTP(S) links.", true);
    }
  } catch (error) {
    showFeedback(feedback, error.message || "Web search is unavailable.", true);
  } finally {
    button.disabled = false;
    button.textContent = "Search";
  }
});


document.getElementById("summary-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!currentUser) {
    loginDialog.showModal();
    return;
  }
  const url = document.getElementById("summary-url").value.trim();
  const button = document.getElementById("summary-submit");
  const feedback = document.getElementById("summary-feedback");
  const resultCard = document.getElementById("summary-result");
  button.disabled = true;
  button.textContent = "Fetching…";
  feedback.hidden = true;
  resultCard.hidden = true;

  try {
    const csrf = await getCsrfToken();
    const response = await fetch("/api/research/summarise", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-CSRF-Token": csrf,
      },
      body: JSON.stringify({ url }),
    });
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.detail || "Could not summarise that webpage.");
    document.getElementById("summary-title").textContent = payload.title;
    const source = document.getElementById("summary-source");
    const safeSourceUrl = safeExternalUrl(payload.url);
    source.hidden = !safeSourceUrl;
    if (safeSourceUrl) source.href = safeSourceUrl;
    else source.removeAttribute("href");
    document.getElementById("summary-text").textContent = payload.summary;
    resultCard.hidden = false;
  } catch (error) {
    showFeedback(feedback, error.message || "Could not summarise that webpage.", true);
  } finally {
    button.disabled = false;
    button.textContent = "Summarise";
  }
});


async function loadAdminActionHistory() {
  const list = document.getElementById("action-history-list");
  const feedback = document.getElementById("action-history-feedback");
  const refresh = document.getElementById("action-history-refresh");
  if (!list || !feedback || !refresh) return;
  refresh.disabled = true;
  feedback.textContent = "Loading action history…";
  try {
    const params = new URLSearchParams({ limit: "100" });
    const status = document.getElementById("action-history-status")?.value || "";
    const source = document.getElementById("action-history-source")?.value || "";
    const customer = document.getElementById("action-history-customer")?.value.trim() || "";
    const server = document.getElementById("action-history-server")?.value.trim() || "";
    const operation = document.getElementById("action-history-operation")?.value.trim() || "";
    const createdFrom = document.getElementById("action-history-from")?.value || "";
    const createdTo = document.getElementById("action-history-to")?.value || "";
    if (status) params.set("status", status);
    if (source) params.set("source", source);
    if (customer) params.set("actor_user_id", customer);
    if (server) params.set("server_identifier", server);
    if (operation) params.set("operation", operation);
    if (createdFrom) params.set("created_from", createdFrom);
    if (createdTo) params.set("created_to", createdTo);
    const response = await fetch("/api/admin/actions?" + params.toString(), {
      headers: { Accept: "application/json" },
      credentials: "same-origin",
    });
    const payload = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(payload.detail || "Could not load action history.");
    list.replaceChildren();
    if (!payload.events?.length) {
      list.textContent = "No customer-requested actions have been recorded yet.";
    } else {
      for (const event of payload.events) {
        const item = document.createElement("div");
        item.className = "discord-channel-policy";
        const details = document.createElement("span");
        const parts = [
          event.action_ref,
          event.operation,
          event.status,
          "Customer " + (event.actor_username || event.actor_user_id || "unknown"),
          event.server_identifier ? "Server " + event.server_identifier : "",
          event.source,
          event.created_at ? new Date(event.created_at).toLocaleString() : "",
          event.verification_status ? "Verification: " + event.verification_status : "",
          event.result_summary || "",
          event.error_code ? "Error: " + event.error_code : "",
        ].filter(Boolean);
        details.textContent = parts.join(" · ");
        item.appendChild(details);
        list.appendChild(item);
      }
    }
    feedback.textContent = "Showing " + payload.events.length + " most recent audit events.";
  } catch (error) {
    list.replaceChildren();
    feedback.textContent = error.message || "Could not load action history.";
  } finally {
    refresh.disabled = false;
  }
}

async function loadAdminCapabilityRegistry() {
  const list = document.getElementById("capability-registry-list");
  if (!list) return;
  try {
    const response = await fetch("/api/admin/capabilities", {
      headers: { Accept: "application/json" },
      credentials: "same-origin",
    });
    const payload = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(payload.detail || "Could not load capability registry.");
    list.replaceChildren();
    for (const capability of payload.capabilities || []) {
      const item = document.createElement("div");
      item.className = "discord-channel-policy";
      const details = document.createElement("span");
      details.textContent = capability.label + " · " + capability.status.toUpperCase()
        + " · " + capability.mode
        + " · Linked account required: " + (capability.requires_linked_account ? "yes" : "no")
        + " · Confirmation required: " + (capability.confirmation_required ? "yes" : "no")
        + " · " + capability.description
        + (capability.limitations?.length ? " · " + capability.limitations.join(" ") : "");
      item.appendChild(details);
      list.appendChild(item);
    }
  } catch (error) {
    list.textContent = error.message || "Could not load capability registry.";
  }
}

const actionHistoryRefresh = document.getElementById("action-history-refresh");
if (actionHistoryRefresh) {
  actionHistoryRefresh.addEventListener("click", async () => {
    await loadAdminActionHistory();
    await loadAdminCapabilityRegistry();
  });
}

const credentialFormConfigs = [
  {
    formId: "credential-backup-form",
    buttonId: "credential-backup-save",
    feedbackId: "credential-backup-feedback",
    fields: { backup_key: "credential-backup-key" },
  },
  {
    formId: "credential-s3-form",
    buttonId: "credential-s3-save",
    feedbackId: "credential-s3-feedback",
    fields: {
      backup_s3_access_key_id: "credential-s3-access",
      backup_s3_secret_access_key: "credential-s3-secret",
    },
  },
  {
    formId: "credential-pastebin-form",
    buttonId: "credential-pastebin-save",
    feedbackId: "credential-pastebin-feedback",
    fields: { pastebin_api_key: "credential-pastebin" },
  },
  {
    formId: "credential-pterodactyl-application-form",
    buttonId: "credential-pterodactyl-application-save",
    feedbackId: "credential-pterodactyl-application-feedback",
    fields: { pterodactyl_application_api_key: "credential-pterodactyl-application" },
  },
  {
    formId: "credential-whmcs-form",
    buttonId: "credential-whmcs-save",
    feedbackId: "credential-whmcs-feedback",
    fields: {
      whmcs_api_identifier: "credential-whmcs-identifier",
      whmcs_api_secret: "credential-whmcs-secret",
    },
  },
];

for (const config of credentialFormConfigs) {
  const form = document.getElementById(config.formId);
  if (!form) continue;
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const button = document.getElementById(config.buttonId);
    const feedback = document.getElementById(config.feedbackId);
    const payload = {};
    for (const [name, id] of Object.entries(config.fields)) {
      const value = document.getElementById(id).value.trim();
      if (value) payload[name] = value;
    }
    if (!Object.keys(payload).length) {
      showFeedback(feedback, "Enter a value in this section before saving.", true);
      return;
    }
    button.disabled = true;
    try {
      const csrf = await getCsrfToken();
      const response = await fetch("/api/admin/credentials", {
        method: "PUT",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf, Accept: "application/json" },
        credentials: "same-origin",
        body: JSON.stringify(payload),
      });
      const result = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(result.detail || "Could not save this integration.");
      showFeedback(feedback, "Saved securely. Restart Orinoco from the Game Panel to apply the change.");
      for (const id of Object.values(config.fields)) document.getElementById(id).value = "";
    } catch (error) {
      showFeedback(feedback, error.message || "Could not save this integration.", true);
      // Clear secret inputs after either outcome; credentials are never retained in the page.
      for (const id of Object.values(config.fields)) document.getElementById(id).value = "";
    } finally {
      await loadOperatorCredentialStatus();
    }
  });
}

for (const button of document.querySelectorAll("[data-remove-credential]")) {
  button.addEventListener("click", async () => {
    const name = button.dataset.removeCredential;
    if (!window.confirm("Remove this saved credential? Any legacy Game Panel credential fallback remains available.")) return;
    button.disabled = true;
    const feedback = button.closest(".settings-section")?.querySelector(".settings-feedback")
      || document.getElementById("integration-credentials-master-status");
    try {
      const csrf = await getCsrfToken();
      const response = await fetch("/api/admin/credentials/" + encodeURIComponent(name), {
        method: "DELETE",
        headers: { "X-CSRF-Token": csrf, Accept: "application/json" },
        credentials: "same-origin",
      });
      const result = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(result.detail || "Could not remove the credential.");
      showFeedback(feedback, result.configured
        ? "Saved value removed; a legacy hidden Game Panel credential fallback remains. Restart Orinoco to apply."
        : "Saved credential removed. Restart Orinoco to apply the change.");
    } catch (error) {
      showFeedback(feedback, error.message || "Could not remove the credential.", true);
    } finally {
      await loadOperatorCredentialStatus();
    }
  });
}

// Backup keys are generated only in the administrator's browser. Never send
// this value to the API, persist it in browser storage, or write it to logs.
document.getElementById("backup-key-generate").addEventListener("click", () => {
  const warning = document.getElementById("backup-key-warning");
  const result = document.getElementById("backup-key-result");
  const value = document.getElementById("backup-key-value");
  const feedback = document.getElementById("backup-key-feedback");
  warning.hidden = true;
  feedback.textContent = "";

  if (!window.crypto?.getRandomValues || typeof window.btoa !== "function") {
    warning.textContent = "This browser does not provide the secure random-number generator required for backup keys. Try a modern browser.";
    warning.hidden = false;
    return;
  }

  const randomBytes = new Uint8Array(32);
  window.crypto.getRandomValues(randomBytes);
  const binary = Array.from(randomBytes, (byte) => String.fromCharCode(byte)).join("");
  // Keep the base64 padding: Python's urlsafe_b64decode expects the same format.
  const key = window.btoa(binary).replace(/\+/g, "-").replace(/\//g, "_");
  value.value = key;
  result.hidden = false;
  feedback.textContent = "Generated in this browser only. Copy it into Integration credentials → Encrypted backup key, save it, and store an off-server copy.";
});

document.getElementById("backup-key-copy").addEventListener("click", async () => {
  const value = document.getElementById("backup-key-value");
  const feedback = document.getElementById("backup-key-feedback");
  try {
    await navigator.clipboard.writeText(value.value);
    feedback.textContent = "Copied. Save it in a password manager and paste it into the hidden ORINOCO_BACKUP_KEY Panel variable.";
  } catch {
    value.focus();
    value.select();
    feedback.textContent = "Automatic clipboard access was blocked. The key is selected; copy it manually, then store it outside the VPS.";
  }
});

document.getElementById("backup-key-clear").addEventListener("click", () => {
  document.getElementById("backup-key-value").value = "";
  document.getElementById("backup-key-result").hidden = true;
  document.getElementById("backup-key-feedback").textContent = "";
});

// Clear temporary secrets when their dialogs close (including Escape dismissal).
adminRecoveryDialog.addEventListener("close", () => {
  adminRecoveryForm.reset();
  adminRecoveryError.hidden = true;
});

settingsDialog.addEventListener("close", () => {
  document.getElementById("backup-key-value").value = "";
  document.getElementById("backup-key-result").hidden = true;
  document.getElementById("backup-key-feedback").textContent = "";
  document.getElementById("backup-key-warning").hidden = true;
  document.getElementById("discord-bot-token").value = "";
  for (const id of ["credential-backup-key", "credential-s3-access", "credential-s3-secret", "credential-pastebin", "credential-pterodactyl-application", "credential-whmcs-identifier", "credential-whmcs-secret"]) {
    document.getElementById(id).value = "";
  }
});




// Administrator-only component registry. Render all server-provided fields as text.
async function loadComponentRegistry() {
  const list = document.getElementById("component-registry-list");
  const feedback = document.getElementById("component-registry-feedback");
  if (!list || !feedback) return;
  feedback.textContent = "Loading component information…";
  list.replaceChildren();
  try {
    const response = await fetch("/api/admin/components", {
      headers: { Accept: "application/json" },
      credentials: "same-origin",
    });
    if (!response.ok) throw new Error(response.status === 403 ? "Administrator access is required." : "Component information could not be loaded.");
    const payload = await response.json();
    if (payload.schema_version !== 1 || !Array.isArray(payload.components)) throw new Error("The component registry response was invalid.");
    for (const component of payload.components) {
      if (!component || typeof component.id !== "string" || typeof component.name !== "string") continue;
      const card = document.createElement("article");
      card.className = "diagnostic-result";
      const heading = document.createElement("strong");
      heading.textContent = component.name;
      const purpose = document.createElement("p");
      purpose.textContent = typeof component.purpose === "string" ? component.purpose : "No description available.";
      const details = document.createElement("p");
      details.textContent =
        "ID: " + component.id +
        " · Type: " + String(component.type || "unknown") +
        " · Configuration: " + String(component.configuration_state || "unknown") +
        " · Health: " + String(component.health_state || "unknown") +
        " · Last checked: " + String(component.last_checked_at || "not available") +
        " · Installation: " + (component.installation_separate === true ? "separate component" : "part of Orinoco");
      const checks = document.createElement("p");
      checks.textContent = "Declared checks: " +
        (Array.isArray(component.health_checks) ? component.health_checks.join(", ") : "none");
      const observations = document.createElement("p");
      const reported = Array.isArray(component.health_observations) ? component.health_observations : [];
      observations.textContent = reported.length
        ? "Observed: " + reported.map(item => String(item.name || "check") + " — " + String(item.status || "unknown")).join("; ")
        : "No trusted live health observation is available.";
      card.append(heading, purpose, details, checks, observations);
      list.append(card);
    }
    feedback.textContent = "Registry loaded. Health is not checked by this metadata-only view.";
  } catch (error) {
    feedback.textContent = error instanceof Error ? error.message : "Component information could not be loaded.";
    feedback.className = "settings-feedback error";
  }
}

const componentRegistryRefresh = document.getElementById("component-registry-refresh");
if (componentRegistryRefresh) componentRegistryRefresh.addEventListener("click", loadComponentRegistry);

// Administrator diagnostics use a read-only endpoint and render server text as textContent.
const diagnosticsRunButton = document.getElementById("diagnostics-run");
if (diagnosticsRunButton) {
  diagnosticsRunButton.addEventListener("click", async () => {
    const summary = document.getElementById("diagnostics-summary");
    const results = document.getElementById("diagnostics-results");
    diagnosticsRunButton.disabled = true;
    diagnosticsRunButton.textContent = "Checking…";
    summary.textContent = "Running local checks. This may take a few seconds.";
    summary.className = "settings-feedback";
    results.replaceChildren();
    try {
      const response = await fetch("/api/admin/diagnostics", {
        headers: { Accept: "application/json" },
        credentials: "same-origin",
      });
      if (!response.ok) throw new Error(response.status === 403 ? "Administrator access is required." : "Diagnostics could not be completed.");
      const report = await response.json();
      const overall = String(report.status || "unknown").toUpperCase();
      summary.textContent = "Overall status: " + overall + " · Orinoco " + String(report.version || "unknown");
      summary.className = "settings-feedback diagnostics-status " + String(report.status || "unknown");
      const resourceSummary = document.getElementById("resource-summary");
      const resourceMeters = document.getElementById("resource-meters");
      if (resourceSummary && resourceMeters) {
        const resources = report.resources || {};
        resourceMeters.replaceChildren();
        const memoryLimit = Number(resources.memory_limit_bytes);
        const memoryUsed = Number(resources.memory_current_bytes);
        const memoryPercent = Number.isFinite(memoryLimit) && memoryLimit > 0 && Number.isFinite(memoryUsed)
          ? Math.max(0, Math.min(100, (memoryUsed / memoryLimit) * 100)) : null;
        const cpuLoad = typeof resources.cpu_load_percent === "number"
          ? Math.max(0, Math.min(100, resources.cpu_load_percent)) : null;
        const formatBytes = (bytes) => {
          if (!Number.isFinite(bytes) || bytes < 0) return "Not reported";
          const units = ["B", "KiB", "MiB", "GiB", "TiB"];
          let value = bytes;
          let unit = 0;
          while (value >= 1024 && unit < units.length - 1) { value /= 1024; unit += 1; }
          return value.toFixed(unit === 0 ? 0 : 1) + " " + units[unit];
        };
        const appendMeter = (label, percent, detail, kind) => {
          const card = document.createElement("article");
          card.className = "resource-meter";
          const header = document.createElement("div");
          header.className = "resource-meter-header";
          const name = document.createElement("strong");
          name.textContent = label;
          const value = document.createElement("span");
          value.textContent = percent === null ? "—" : Math.round(percent) + "%";
          header.append(name, value);
          const track = document.createElement("div");
          track.className = "resource-meter-track";
          track.setAttribute("role", "img");
          track.setAttribute("aria-label", label + ": " + (percent === null ? "not reported" : Math.round(percent) + " percent"));
          const fill = document.createElement("span");
          fill.className = "resource-meter-fill " + (percent === null ? "unknown" : percent >= 90 ? "critical" : percent >= 75 ? "warning" : "healthy");
          fill.style.width = percent === null ? "0%" : percent + "%";
          track.append(fill);
          const caption = document.createElement("small");
          caption.textContent = detail;
          card.append(header, track, caption);
          resourceMeters.append(card);
        };
        appendMeter("Memory", memoryPercent,
          memoryPercent === null ? "Usage unavailable" : formatBytes(memoryUsed) + " of " + formatBytes(memoryLimit), "memory");
        appendMeter("CPU load · 1 min", cpuLoad,
          cpuLoad === null ? "Load unavailable" : "Relative to " + String(resources.cpu_count || "—") + " allocated CPU core(s)", "cpu");
        resourceSummary.textContent = "Live container readings · sampled when diagnostics run";
      }
      const performance = report.performance || {};
      const performanceSummary = document.getElementById("performance-summary");
      const performanceHistory = document.getElementById("performance-history");
      performanceHistory.replaceChildren();
      if (!performance.sample_count) {
        performanceSummary.textContent = "No measured replies yet. Send Orinoco a message, then run diagnostics again.";
      } else {
        const speed = performance.average_tokens_per_second;
        const reply = performance.average_reply_ms;
        performanceSummary.textContent =
          "Last " + performance.sample_count + " replies · Average generation " +
          (typeof speed === "number" ? speed.toFixed(1) + " tokens/sec" : "not reported") +
          " · Average model call " +
          (typeof reply === "number" ? (reply / 1000).toFixed(2) + " sec" : "not reported");
        for (const sample of (performance.recent || []).slice().reverse()) {
          const row = document.createElement("article");
          row.className = "performance-row";
          const time = document.createElement("span");
          time.textContent = sample.timestamp ? new Date(sample.timestamp).toLocaleTimeString() : "Recent";
          const detail = document.createElement("span");
          const promptTokens = Number.isInteger(sample.prompt_tokens) ? sample.prompt_tokens + " prompt" : "prompt n/a";
          const replyTokens = Number.isInteger(sample.reply_tokens) ? sample.reply_tokens + " reply" : "reply n/a";
          const rate = typeof sample.tokens_per_second === "number" ? sample.tokens_per_second.toFixed(1) + " tok/sec" : "speed unavailable";
          const duration = typeof sample.wall_time_ms === "number" ? (sample.wall_time_ms / 1000).toFixed(2) + " sec" : "time unavailable";
          detail.textContent = promptTokens + " → " + replyTokens + " tokens · " + rate + " · " + duration;
          row.append(time, detail);
          performanceHistory.append(row);
        }
      }
      for (const check of report.checks || []) {
        const item = document.createElement("article");
        item.className = "diagnostic-result";
        const heading = document.createElement("strong");
        heading.textContent = String(check.name || "Check").replaceAll("_", " ");
        const state = document.createElement("span");
        state.className = "diagnostic-state " + String(check.status || "unknown");
        state.textContent = String(check.status || "unknown").toUpperCase();
        const detail = document.createElement("p");
        detail.textContent = String(check.summary || "No details available.");
        item.append(heading, state, detail);
        results.append(item);
      }
    } catch (error) {
      summary.textContent = error.message || "Diagnostics could not be completed.";
      summary.className = "settings-feedback error";
    } finally {
      diagnosticsRunButton.disabled = false;
      diagnosticsRunButton.textContent = "Run diagnostics again";
    }
  });
}


// Error logs are downloaded only after an explicit administrator action.
const diagnosticsErrorLogButton = document.getElementById("diagnostics-error-log");
if (diagnosticsErrorLogButton) {
  diagnosticsErrorLogButton.addEventListener("click", async () => {
    const feedback = document.getElementById("diagnostics-download-feedback");
    diagnosticsErrorLogButton.disabled = true;
    feedback.hidden = false;
    feedback.className = "settings-feedback";
    feedback.textContent = "Preparing the redacted error log…";
    try {
      const response = await fetch("/api/admin/diagnostics/error-log", {
        method: "GET",
        headers: { Accept: "text/plain" },
        credentials: "same-origin",
      });
      if (!response.ok) throw new Error(response.status === 403 ? "Administrator access is required." : "The error log could not be downloaded.");
      const blob = await response.blob();
      const objectUrl = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = objectUrl;
      link.download = "orinoco-error-log.txt";
      document.body.append(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(objectUrl);
      feedback.textContent = "Error log downloaded. Review it carefully before sharing.";
    } catch (error) {
      feedback.textContent = error.message || "The error log could not be downloaded.";
      feedback.className = "settings-feedback error";
    } finally {
      diagnosticsErrorLogButton.disabled = false;
    }
  });
}


// Support bundles are downloaded only after an explicit administrator action.
const diagnosticsDownloadButton = document.getElementById("diagnostics-download");
if (diagnosticsDownloadButton) {
  diagnosticsDownloadButton.addEventListener("click", async () => {
    const feedback = document.getElementById("diagnostics-download-feedback");
    diagnosticsDownloadButton.disabled = true;
    feedback.hidden = false;
    feedback.className = "settings-feedback";
    feedback.textContent = "Preparing a privacy-filtered support bundle with the selected console snapshot…";
    try {
      const csrf = await getCsrfToken();
      const snapshotSize = document.getElementById("diagnostics-snapshot-size")?.value === "2000" ? 2000 : 500;
      const response = await fetch(`/api/admin/diagnostics/support-bundle?snapshot_lines=${snapshotSize}`, {
        method: "POST",
        headers: { Accept: "application/zip", "X-CSRF-Token": csrf },
        credentials: "same-origin",
      });
      if (!response.ok) throw new Error(response.status === 403 ? "Administrator access is required." : "The support bundle could not be generated.");
      const blob = await response.blob();
      const objectUrl = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = objectUrl;
      link.download = "orinoco-support-bundle.zip";
      document.body.append(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(objectUrl);
      feedback.textContent = "Support bundle prepared. Review its contents before sharing.";
    } catch (error) {
      feedback.textContent = error.message || "The support bundle could not be generated.";
      feedback.className = "settings-feedback error";
    } finally {
      diagnosticsDownloadButton.disabled = false;
    }
  });
}


// Pastebin sharing is a two-step, explicit administrator action: preview first,
// then confirm publishing the same server-reconstructed redacted report.
const pastebinPreviewButton = document.getElementById("diagnostics-pastebin-preview");
const pastebinPublishButton = document.getElementById("diagnostics-pastebin-publish");
const pastebinCopyButton = document.getElementById("diagnostics-pastebin-copy");
const pastebinContent = document.getElementById("diagnostics-pastebin-content");
const pastebinFeedback = document.getElementById("diagnostics-pastebin-feedback");
const pastebinLink = document.getElementById("diagnostics-pastebin-link");
let pastebinPublishedUrl = "";
let pastebinPreviewToken = "";
let pastebinPreviewSnapshotSize = 500;

function setPastebinFeedback(message, isError = false) {
  if (!pastebinFeedback) return;
  pastebinFeedback.hidden = false;
  pastebinFeedback.className = isError ? "settings-feedback error" : "settings-feedback";
  pastebinFeedback.textContent = message;
}

if (pastebinPreviewButton && pastebinPublishButton && pastebinContent) {
  pastebinPreviewButton.addEventListener("click", async () => {
    pastebinPreviewButton.disabled = true;
    pastebinPublishButton.hidden = true;
    pastebinPublishButton.disabled = true;
    if (pastebinCopyButton) pastebinCopyButton.hidden = true;
    if (pastebinLink) pastebinLink.hidden = true;
    pastebinPublishedUrl = "";
    pastebinPreviewToken = "";
    pastebinContent.value = "";
    setPastebinFeedback("Preparing the redacted report for review…");
    try {
      const csrf = await getCsrfToken();
      const snapshotSize = document.getElementById("diagnostics-snapshot-size")?.value === "2000" ? 2000 : 500;
      pastebinPreviewSnapshotSize = snapshotSize;
      const response = await fetch(`/api/admin/diagnostics/pastebin/preview?snapshot_lines=${snapshotSize}`, {
        method: "POST",
        headers: { Accept: "application/json", "X-CSRF-Token": csrf },
        credentials: "same-origin",
      });
      const result = await response.json().catch(() => ({}));
      if (!response.ok || typeof result.content !== "string" || typeof result.preview_token !== "string") {
        throw new Error(result.detail || "The Pastebin preview could not be generated.");
      }
      pastebinContent.value = result.content;
      pastebinPreviewToken = result.preview_token;
      pastebinPublishButton.hidden = false;
      pastebinPublishButton.disabled = false;
      setPastebinFeedback("Preview ready. Review and publish within 10 minutes.");
    } catch (error) {
      setPastebinFeedback(error.message || "The Pastebin preview could not be generated.", true);
    } finally {
      pastebinPreviewButton.disabled = false;
    }
  });

  pastebinPublishButton.addEventListener("click", async () => {
    if (!pastebinContent.value || !pastebinPreviewToken || !window.confirm("Publish this redacted report as an unlisted Pastebin link? Anyone with the link can view it. It will expire after 24 hours.")) return;
    pastebinPublishButton.disabled = true;
    pastebinPreviewButton.disabled = true;
    setPastebinFeedback("Publishing the reviewed report…");
    try {
      const csrf = await getCsrfToken();
      const snapshotSize = pastebinPreviewSnapshotSize;
      const response = await fetch("/api/admin/diagnostics/pastebin/publish", {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json", "X-CSRF-Token": csrf },
        credentials: "same-origin",
        body: JSON.stringify({ content: pastebinContent.value, snapshot_lines: snapshotSize, preview_token: pastebinPreviewToken }),
      });
      const result = await response.json().catch(() => ({}));
      if (!response.ok || typeof result.url !== "string") {
        throw new Error(result.detail || "The report could not be published.");
      }
      pastebinPublishedUrl = result.url;
      pastebinPreviewToken = "";
      pastebinPublishButton.hidden = true;
      if (pastebinLink) {
        pastebinLink.replaceChildren();
        const anchor = document.createElement("a");
        anchor.href = result.url;
        anchor.target = "_blank";
        anchor.rel = "noopener noreferrer";
        anchor.textContent = result.url;
        pastebinLink.append("Published unlisted report: ", anchor);
        pastebinLink.hidden = false;
      }
      if (pastebinCopyButton) pastebinCopyButton.hidden = false;
      setPastebinFeedback("Published successfully. The link expires after 24 hours.");
    } catch (error) {
      setPastebinFeedback(error.message || "The report could not be published.", true);
    } finally {
      pastebinPublishButton.disabled = false;
      pastebinPreviewButton.disabled = false;
    }
  });
}

if (pastebinCopyButton) {
  pastebinCopyButton.addEventListener("click", async () => {
    if (!pastebinPublishedUrl) return;
    try {
      await navigator.clipboard.writeText(pastebinPublishedUrl);
      setPastebinFeedback("Pastebin link copied.");
    } catch {
      setPastebinFeedback("Copy was blocked by the browser. Select the link above to copy it manually.", true);
    }
  });
}


// Customer-facing requests for additional game server setups.
const setupRequestStatuses = {
  submitted: "Request received",
  more_information_needed: "We need a little more information",
  under_review: "Under review",
  being_prepared: "Being prepared",
  available: "Available",
  closed: "Closed",
  cancelled: "Cancelled",
};

async function loadCustomerServerSetupRequests() {
  const list = document.getElementById("customer-server-setup-list");
  if (!list) return;
  list.replaceChildren();
  try {
    const response = await fetch("/api/hosting/server-setup-requests", {
      headers: { Accept: "application/json" },
      credentials: "same-origin",
    });
    const result = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(result.detail || "Could not load your game server setup requests.");
    const requests = result.requests || [];
    if (!requests.length) {
      const empty = document.createElement("p");
      empty.className = "conversation-empty";
      empty.textContent = "You have not requested any additional game server setups yet.";
      list.append(empty);
      return;
    }
    for (const item of requests) {
      const card = document.createElement("article");
      card.className = "egg-version-item";
      const title = document.createElement("strong");
      title.textContent = [item.game, item.edition, item.version].filter(Boolean).join(" · ");
      const status = document.createElement("p");
      status.className = "settings-description";
      status.textContent = setupRequestStatuses[item.status] || "Under review";
      card.append(title, status);
      const details = [item.runtime && "Runtime: " + item.runtime, item.mod_loader && "Mod/plugin loader: " + item.mod_loader, item.details].filter(Boolean);
      if (details.length) {
        const description = document.createElement("p");
        description.textContent = details.join(" · ");
        card.append(description);
      }
      for (const message of item.messages || []) {
        const line = document.createElement("p");
        line.className = "settings-description";
        line.textContent = (message.sender_role === "admin" ? "Cymru Hosting: " : "You: ") + message.body;
        card.append(line);
      }
      if (!["available", "closed", "cancelled"].includes(item.status)) {
        const form = document.createElement("form");
        form.className = "settings-actions";
        const input = document.createElement("input");
        input.type = "text";
        input.maxLength = 2000;
        input.placeholder = "Add a clarification";
        input.setAttribute("aria-label", "Add a clarification to this request");
        const send = document.createElement("button");
        send.type = "submit";
        send.className = "document-refresh";
        send.textContent = "Send";
        form.append(input, send);
        form.addEventListener("submit", async event => {
          event.preventDefault();
          const body = input.value.trim();
          if (!body) return;
          send.disabled = true;
          try {
            const csrf = await getCsrfToken();
            const reply = await fetch("/api/hosting/server-setup-requests/" + encodeURIComponent(item.request_id) + "/messages", {
              method: "POST",
              headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf, Accept: "application/json" },
              body: JSON.stringify({ body }),
            });
            const payload = await reply.json().catch(() => ({}));
            if (!reply.ok) throw new Error(payload.detail || "Could not send your clarification.");
            await loadCustomerServerSetupRequests();
          } catch (error) {
            input.setCustomValidity(error.message || "Could not send your clarification.");
            input.reportValidity();
            input.setCustomValidity("");
          } finally {
            send.disabled = false;
          }
        });
        card.append(form);
      }
      list.append(card);
    }
  } catch (error) {
    const failure = document.createElement("p");
    failure.className = "settings-feedback error";
    failure.textContent = error.message || "Could not load your requests.";
    list.append(failure);
  }
}

const customerSetupRequestForm = document.getElementById("customer-server-setup-form");
if (customerSetupRequestForm) {
  customerSetupRequestForm.addEventListener("submit", async event => {
    event.preventDefault();
    const submit = document.getElementById("setup-request-submit");
    const feedback = document.getElementById("customer-server-setup-feedback");
    const formData = new FormData(customerSetupRequestForm);
    const payload = Object.fromEntries(formData.entries());
    submit.disabled = true;
    feedback.hidden = true;
    try {
      const csrf = await getCsrfToken();
      const response = await fetch("/api/hosting/server-setup-requests", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf, Accept: "application/json" },
        body: JSON.stringify(payload),
      });
      const result = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(result.detail || "Could not submit your request.");
      customerSetupRequestForm.reset();
      feedback.textContent = result.duplicate
        ? "You already have an open request for this game and version. You can add a clarification below."
        : "Your request has been sent to the Cymru Hosting team.";
      feedback.className = "settings-feedback";
      feedback.hidden = false;
      await loadCustomerServerSetupRequests();
    } catch (error) {
      feedback.textContent = error.message || "Could not submit your request.";
      feedback.className = "settings-feedback error";
      feedback.hidden = false;
    } finally {
      submit.disabled = false;
    }
  });
}

// Administrator-only request queue. Private notes are submitted separately from customer replies.
const adminSetupRequestStatuses = [
  ["submitted", "Submitted"],
  ["needs_information", "Needs information"],
  ["candidate_review", "Candidate review"],
  ["awaiting_admin_approval", "Awaiting administrator approval"],
  ["ready_for_game_panel", "Ready for Game Panel"],
  ["pending_verification", "Pending verification"],
  ["blocked", "Blocked"],
  ["available", "Available"],
  ["declined", "Declined"],
  ["cancelled", "Cancelled"],
];

async function loadServerSetupAdminQueue() {
  const list = document.getElementById("server-setup-queue-list");
  const feedback = document.getElementById("server-setup-queue-feedback");
  if (!list || !currentUser || currentUser.role !== "admin") return;
  list.replaceChildren();
  feedback.hidden = true;
  try {
    const response = await fetch("/api/admin/server-setup-requests", {
      headers: { Accept: "application/json" },
      credentials: "same-origin",
    });
    const result = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(result.detail || "Could not load the request queue.");
    const requests = result.requests || [];
    if (!requests.length) {
      const empty = document.createElement("p");
      empty.className = "conversation-empty";
      empty.textContent = "There are no game server setup requests yet.";
      list.append(empty);
      return;
    }
    for (const item of requests) {
      const card = document.createElement("article");
      card.className = "egg-version-item";
      const title = document.createElement("strong");
      title.textContent = [item.game, item.edition, item.version].filter(Boolean).join(" · ") + " — account #" + item.owner_user_id;
      const details = document.createElement("p");
      details.textContent = [item.runtime && "Runtime: " + item.runtime, item.mod_loader && "Loader: " + item.mod_loader, item.details].filter(Boolean).join(" · ");
      card.append(title, details);
      const findSetup = document.createElement("button");
      findSetup.type = "button";
      findSetup.className = "document-refresh";
      findSetup.textContent = "Find setup in trusted catalogue";
      findSetup.addEventListener("click", () => openEggManagerForSetupRequest(item.game, item.request_id));
      card.append(findSetup);
      for (const message of item.messages || []) {
        const line = document.createElement("p");
        line.className = "settings-description";
        line.textContent = (message.sender_role === "admin" ? "Sent to customer: " : "Customer: ") + message.body;
        card.append(line);
      }
      const statusLabel = document.createElement("label");
      statusLabel.textContent = "Request status";
      const status = document.createElement("select");
      statusLabel.append(status);
      for (const [value, label] of adminSetupRequestStatuses) {
        const option = document.createElement("option");
        option.value = value;
        option.textContent = label;
        status.append(option);
      }
      status.value = item.internal_status;
      const notesLabel = document.createElement("label");
      notesLabel.textContent = "Private administrator notes";
      const notes = document.createElement("textarea");
      notes.maxLength = 2000;
      notes.rows = 2;
      notes.value = item.admin_notes || "";
      notesLabel.append(notes);
      const verificationLabel = document.createElement("label");
      verificationLabel.textContent = "Game Panel verification evidence (required before marking available)";
      const verification = document.createElement("textarea");
      verification.maxLength = 2000;
      verification.rows = 2;
      verification.value = item.verification_note || "";
      verification.placeholder = "Record the fresh Game Panel check confirming the exact setup is present.";
      verificationLabel.append(verification);
      const replyLabel = document.createElement("label");
      replyLabel.textContent = "Reply to customer (optional)";
      const reply = document.createElement("textarea");
      reply.maxLength = 2000;
      reply.rows = 2;
      reply.placeholder = "This message will be visible to the customer.";
      replyLabel.append(reply);
      status.addEventListener("change", () => {
        verification.required = status.value === "available";
      });
      const save = document.createElement("button");
      save.type = "button";
      save.className = "document-refresh";
      save.textContent = "Save request";
      save.addEventListener("click", async () => {
        save.disabled = true;
        try {
          const csrf = await getCsrfToken();
          const update = await fetch("/api/admin/server-setup-requests/" + encodeURIComponent(item.request_id), {
            method: "PATCH",
            headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf, Accept: "application/json" },
            body: JSON.stringify({ status: status.value, admin_notes: notes.value, customer_message: reply.value, verification_note: verification.value }),
          });
          const payload = await update.json().catch(() => ({}));
          if (!update.ok) throw new Error(payload.detail || "Could not update this request.");
          await loadServerSetupAdminQueue();
        } catch (error) {
          feedback.textContent = error.message || "Could not update this request.";
          feedback.className = "settings-feedback error";
          feedback.hidden = false;
        } finally {
          save.disabled = false;
        }
      });
      card.append(statusLabel, notesLabel, verificationLabel, replyLabel, save);
      list.append(card);
    }
  } catch (error) {
    feedback.textContent = error.message || "Could not load the request queue.";
    feedback.className = "settings-feedback error";
    feedback.hidden = false;
  }
}

const openSetupQueueButton = document.getElementById("open-server-setup-queue");
if (openSetupQueueButton) {
  openSetupQueueButton.addEventListener("click", async () => {
    if (!currentUser || currentUser.role !== "admin") return;
    const panel = document.getElementById("server-setup-queue-panel");
    panel.hidden = false;
    panel.scrollIntoView({ behavior: "smooth", block: "start" });
    await loadServerSetupAdminQueue();
  });
}
const setupQueueRefresh = document.getElementById("server-setup-queue-refresh");
if (setupQueueRefresh) setupQueueRefresh.addEventListener("click", loadServerSetupAdminQueue);


// Host Worker installation is driven by a trusted release manifest. The browser
// only displays/copies generated text; the administrator runs it on the target host.
const hostWorkerGenerateButton = document.getElementById("host-worker-generate-install");
const hostWorkerCopyButton = document.getElementById("host-worker-copy-install");
const hostWorkerInstallScript = document.getElementById("host-worker-install-script");
const hostWorkerReleaseState = document.getElementById("host-worker-release-state");
const hostWorkerInstallFeedback = document.getElementById("host-worker-install-feedback");

async function loadHostWorkerReleaseManifest() {
  if (!hostWorkerGenerateButton || !hostWorkerReleaseState) return;
  try {
    const response = await fetch("/api/admin/host-worker/release", {
      headers: { Accept: "application/json" },
      credentials: "same-origin",
    });
    if (!response.ok) throw new Error("Host Worker release information is unavailable.");
    const manifest = await response.json();
    const valid = manifest.component_id === "host-worker"
      && typeof manifest.version === "string"
      && typeof manifest.archive_url === "string"
      && manifest.archive_url.startsWith("https://github.com/lcswolf/orinoco-ai/releases/download/")
      && typeof manifest.sha256 === "string"
      && /^[a-f0-9]{64}$/.test(manifest.sha256)
      && manifest.available === true;
    const title = hostWorkerReleaseState.querySelector("strong");
    const detail = hostWorkerReleaseState.querySelector("span:last-child");
    if (!valid) {
      hostWorkerGenerateButton.disabled = true;
      if (title) title.textContent = "Installer release not yet verified";
      if (detail) detail.textContent = "No trusted SHA-256 release manifest is configured. Installation remains disabled.";
      return;
    }
    hostWorkerGenerateButton.disabled = false;
    if (title) title.textContent = "Verified Host Worker release v" + manifest.version;
    if (detail) detail.textContent = "Ubuntu 24.04 x86_64 · SHA-256 " + manifest.sha256;
  } catch (error) {
    hostWorkerGenerateButton.disabled = true;
    const title = hostWorkerReleaseState.querySelector("strong");
    const detail = hostWorkerReleaseState.querySelector("span:last-child");
    if (title) title.textContent = "Release information unavailable";
    if (detail) detail.textContent = error instanceof Error ? error.message : "Could not check the release manifest.";
  }
}

if (hostWorkerGenerateButton) {
  hostWorkerGenerateButton.addEventListener("click", async () => {
    hostWorkerGenerateButton.disabled = true;
    hostWorkerGenerateButton.textContent = "Generating…";
    if (hostWorkerInstallFeedback) hostWorkerInstallFeedback.textContent = "Preparing a version-pinned script. Nothing will run on this Orinoco server.";
    try {
      const response = await fetch("/api/admin/host-worker/install-script", {
        headers: { Accept: "application/json" },
        credentials: "same-origin",
      });
      const payload = await response.json();
      if (!response.ok || typeof payload.script !== "string" || payload.execution_boundary !== "copy-and-run-explicitly-on-target-host") {
        throw new Error(typeof payload.detail === "string" ? payload.detail : "A verified installer could not be generated.");
      }
      hostWorkerInstallScript.value = payload.script;
      hostWorkerInstallScript.hidden = false;
      if (hostWorkerCopyButton) hostWorkerCopyButton.hidden = false;
      if (hostWorkerInstallFeedback) hostWorkerInstallFeedback.textContent = "Generated for Host Worker v" + payload.version + ". Review the script and run it yourself on the intended host. Orinoco does not execute it or receive root credentials.";
    } catch (error) {
      if (hostWorkerInstallFeedback) hostWorkerInstallFeedback.textContent = error instanceof Error ? error.message : "A verified installer could not be generated.";
    } finally {
      hostWorkerGenerateButton.disabled = false;
      hostWorkerGenerateButton.textContent = "Generate verified install script";
    }
  });
}

if (hostWorkerCopyButton && hostWorkerInstallScript) {
  hostWorkerCopyButton.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(hostWorkerInstallScript.value);
      if (hostWorkerInstallFeedback) hostWorkerInstallFeedback.textContent = "Installer script copied. Review it before running it on the target host.";
    } catch {
      hostWorkerInstallScript.focus();
      hostWorkerInstallScript.select();
      if (hostWorkerInstallFeedback) hostWorkerInstallFeedback.textContent = "Clipboard access was unavailable. The script is selected so you can copy it manually.";
    }
  });
}
