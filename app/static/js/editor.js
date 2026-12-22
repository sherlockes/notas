// Note Editor Functionality

let availableNotes = [];

document.addEventListener("DOMContentLoaded", () => {
  loadAvailableNotes();
  initEditTools();
});

async function loadAvailableNotes() {
  try {
    const res = await fetch("/api/notes-search");
    if (res.ok) {
      availableNotes = await res.json();
    }
  } catch (e) {
    console.error("Could not load notes for link picker", e);
  }
}

function getTextarea() {
  return document.getElementById("note-editor-content");
}

function insertAtCursor(before, after = "") {
  const ta = getTextarea();
  if (!ta) return;
  const start = ta.selectionStart;
  const end = ta.selectionEnd;
  const text = ta.value;
  const sel = text.substring(start, end);
  const rep = before + sel + after;
  ta.value = text.substring(0, start) + rep + text.substring(end);
  ta.focus();
  ta.selectionStart = start + before.length;
  ta.selectionEnd = start + before.length + sel.length;
}

function insertHeading(level) {
  const ta = getTextarea();
  if (!ta) return;
  const prefix = "*".repeat(level) + " ";
  insertAtCursor("\n" + prefix, "");
}

function insertFormat(char) {
  insertAtCursor(char, char);
}

function insertCodeBlock() {
  const block = "\n#+BEGIN_SRC bash\n\n#+END_SRC\n";
  insertAtCursor(block, "");
}

function insertTask() {
  insertAtCursor("\n- [ ] ", "");
}

function insertToc() {
  const ta = getTextarea();
  if (!ta) return;

  const text = ta.value;
  if (/^\s*#\+toc:/im.test(text)) {
    if (typeof showToast === "function") {
      showToast("La nota ya contiene una directiva #+TOC:", "info");
    }
    ta.focus();
    return;
  }

  const tocLine = "#+TOC: headlines 2";
  const lines = text.split("\n");
  let headerEndLine = 0;
  let inProperties = false;

  for (let i = 0; i < lines.length; i++) {
    const trimmed = lines[i].trim();
    if (i === 0 && /^:properties:/i.test(trimmed)) {
      inProperties = true;
      headerEndLine = i + 1;
      continue;
    }
    if (inProperties) {
      headerEndLine = i + 1;
      if (/^:end:/i.test(trimmed)) {
        inProperties = false;
      }
      continue;
    }
    if (/^#\+(title|date|filetags|tags|startup):/i.test(trimmed)) {
      headerEndLine = i + 1;
      continue;
    }
    break;
  }

  const headerPrefix = lines.slice(0, headerEndLine).join("\n");
  const headerEndOffset = headerEndLine > 0 ? headerPrefix.length : 0;

  // Si el cursor está al principio o dentro de la cabecera (:PROPERTIES:/#+title),
  // insertar #+TOC: justo debajo de la cabecera para no romper Org-roam.
  if (ta.selectionStart <= headerEndOffset) {
    const rest = lines.slice(headerEndLine).join("\n").replace(/^\n+/, "");
    const before = headerEndLine > 0 ? headerPrefix + "\n" : "";
    const after = rest ? "\n\n" + rest : "\n";
    ta.value = before + tocLine + after;
    const cursorPos = before.length + tocLine.length;
    ta.focus();
    ta.selectionStart = cursorPos;
    ta.selectionEnd = cursorPos;
  } else {
    insertAtCursor("\n" + tocLine + "\n", "");
  }
}

function openLinkModal() {
  const modal = document.getElementById("link-picker-modal");
  if (modal) {
    modal.classList.add("active");
    renderNotesList(availableNotes);
    const search = document.getElementById("link-search-input");
    if (search) {
      search.value = "";
      search.focus();
    }
  }
}

function closeLinkModal() {
  const modal = document.getElementById("link-picker-modal");
  if (modal) modal.classList.remove("active");
}

function filterLinkNotes() {
  const search = document.getElementById("link-search-input");
  const query = (search ? search.value : "").toLowerCase();
  const filtered = availableNotes.filter(n => 
    n.title.toLowerCase().includes(query) || 
    (n.note_id && n.note_id.toLowerCase().includes(query)) ||
    (n.tags && n.tags.some(t => t.toLowerCase().includes(query)))
  );
  renderNotesList(filtered);
}

function renderNotesList(notes) {
  const container = document.getElementById("link-notes-list");
  if (!container) return;

  if (notes.length === 0) {
    container.innerHTML = '<div style="padding: 1rem; color: var(--text-muted); text-align: center;">No se encontraron notas.</div>';
    return;
  }

  container.innerHTML = notes.map(n => `
    <div class="card" style="padding: 0.6rem 0.8rem; margin-bottom: 0.4rem; cursor: pointer; display: flex; justify-content: space-between; align-items: center;"
         onclick="chooseNoteLink('${n.note_id || ""}', '${encodeURIComponent(n.title)}')">
      <div>
        <div style="font-weight: 600; color: #fff;">${n.title}</div>
        <div style="font-size: 0.75rem; color: var(--text-muted); font-family: var(--font-mono);">${n.file_path}</div>
      </div>
      <button class="btn btn-sm btn-secondary">Insertar</button>
    </div>
  `).join("");
}

function chooseNoteLink(noteId, encodedTitle) {
  const title = decodeURIComponent(encodedTitle);
  if (noteId) {
    insertAtCursor(`[[id:${noteId}][${title}]]`, "");
  } else {
    insertAtCursor(`[[${title}]]`, "");
  }
  closeLinkModal();
}

// Web Link Modal (Flujo en 2 pasos: 1. URL -> 2. Texto -> Insertar)
let webLinkState = {
  step: 1,
  url: "",
  text: "",
  selStart: 0,
  selEnd: 0
};

function openWebLinkModal() {
  const modal = document.getElementById("web-link-modal");
  if (!modal) return;

  const ta = getTextarea();
  let prefillUrl = "";
  let prefillText = "";

  if (ta) {
    webLinkState.selStart = ta.selectionStart;
    webLinkState.selEnd = ta.selectionEnd;
    const selectedText = ta.value.substring(ta.selectionStart, ta.selectionEnd).trim();
    if (selectedText) {
      if (/^[a-zA-Z]+:\/\//i.test(selectedText) || selectedText.startsWith("www.")) {
        prefillUrl = selectedText;
      } else {
        prefillText = selectedText;
      }
    }
  }

  webLinkState.url = prefillUrl;
  webLinkState.text = prefillText;

  const urlInput = document.getElementById("web-link-url-input");
  const textInput = document.getElementById("web-link-text-input");
  const urlError = document.getElementById("web-link-url-error");

  if (urlInput) urlInput.value = prefillUrl;
  if (textInput) textInput.value = prefillText;
  if (urlError) urlError.style.display = "none";

  goToWebLinkStep(1);
  modal.classList.add("active");

  setTimeout(() => {
    if (urlInput) {
      urlInput.focus();
      if (prefillUrl) urlInput.select();
    }
  }, 60);
}

function closeWebLinkModal() {
  const modal = document.getElementById("web-link-modal");
  if (modal) modal.classList.remove("active");
  const ta = getTextarea();
  if (ta) ta.focus();
}

function handleWebLinkModalOverlayClick(e) {
  if (e.target && e.target.id === "web-link-modal") {
    closeWebLinkModal();
  }
}

function formatUrlString(raw) {
  let url = raw.trim();
  if (!url) return "";
  if (!/^[a-zA-Z]+:\/\//.test(url) && !url.startsWith("mailto:") && !url.startsWith("/") && !url.startsWith("#")) {
    url = "https://" + url;
  }
  return url;
}

function goToWebLinkStep(stepNumber) {
  webLinkState.step = stepNumber;
  const step1 = document.getElementById("web-link-step-1");
  const step2 = document.getElementById("web-link-step-2");
  const footer1 = document.getElementById("web-link-footer-step-1");
  const footer2 = document.getElementById("web-link-footer-step-2");
  const badge1 = document.getElementById("badge-step-1");
  const badge2 = document.getElementById("badge-step-2");
  const headerText = document.getElementById("web-link-header-text");

  if (stepNumber === 1) {
    if (step1) step1.style.display = "block";
    if (step2) step2.style.display = "none";
    if (footer1) footer1.style.display = "flex";
    if (footer2) footer2.style.display = "none";
    if (badge1) badge1.className = "step-badge active";
    if (badge2) badge2.className = "step-badge";
    if (headerText) headerText.textContent = "Insertar Enlace Web (Paso 1: URL)";

    const urlInput = document.getElementById("web-link-url-input");
    if (urlInput) {
      setTimeout(() => {
        urlInput.focus();
      }, 50);
    }
  } else if (stepNumber === 2) {
    if (step1) step1.style.display = "none";
    if (step2) step2.style.display = "block";
    if (footer1) footer1.style.display = "none";
    if (footer2) footer2.style.display = "flex";
    if (badge1) badge1.className = "step-badge completed";
    if (badge2) badge2.className = "step-badge active";
    if (headerText) headerText.textContent = "Insertar Enlace Web (Paso 2: Texto)";

    const previewUrl = document.getElementById("preview-url-text");
    if (previewUrl) previewUrl.textContent = webLinkState.url;

    updateWebLinkOrgPreview();

    const textInput = document.getElementById("web-link-text-input");
    if (textInput) {
      setTimeout(() => {
        textInput.focus();
        if (textInput.value) textInput.select();
      }, 50);
    }
  }
}

function submitWebLinkStep1() {
  const urlInput = document.getElementById("web-link-url-input");
  const urlError = document.getElementById("web-link-url-error");
  if (!urlInput) return;

  const rawUrl = urlInput.value.trim();
  if (!rawUrl) {
    if (urlError) {
      urlError.textContent = "Por favor, introduce la dirección URL.";
      urlError.style.display = "block";
    }
    urlInput.focus();
    return;
  }

  if (urlError) urlError.style.display = "none";
  webLinkState.url = formatUrlString(rawUrl);
  goToWebLinkStep(2);
}

function updateWebLinkOrgPreview() {
  const textInput = document.getElementById("web-link-text-input");
  const preview = document.getElementById("web-link-org-preview");
  if (!preview) return;

  const text = textInput ? textInput.value.trim() : "";
  const url = webLinkState.url || "https://ejemplo.com";
  if (text) {
    preview.textContent = `[[${url}][${text}]]`;
  } else {
    preview.textContent = `[[${url}]]`;
  }
}

function submitWebLinkFinal() {
  const textInput = document.getElementById("web-link-text-input");
  const text = textInput ? textInput.value.trim() : "";
  const url = webLinkState.url;

  if (!url) {
    goToWebLinkStep(1);
    return;
  }

  const ta = getTextarea();
  if (!ta) {
    closeWebLinkModal();
    return;
  }

  const markup = text ? `[[${url}][${text}]]` : `[[${url}]]`;
  const val = ta.value;
  const start = webLinkState.selStart;
  const end = webLinkState.selEnd;

  ta.value = val.substring(0, start) + markup + val.substring(end);
  const newPos = start + markup.length;
  ta.selectionStart = newPos;
  ta.selectionEnd = newPos;

  closeWebLinkModal();
  ta.focus();

  if (typeof showToast === "function") {
    showToast("Enlace web insertado", "success");
  }
}

// Escape key listener for active modals
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") {
    const webModal = document.getElementById("web-link-modal");
    if (webModal && webModal.classList.contains("active")) {
      e.preventDefault();
      closeWebLinkModal();
      return;
    }
    const linkModal = document.getElementById("link-picker-modal");
    if (linkModal && linkModal.classList.contains("active")) {
      e.preventDefault();
      closeLinkModal();
      return;
    }
  }
});

window.openWebLinkModal = openWebLinkModal;
window.closeWebLinkModal = closeWebLinkModal;
window.handleWebLinkModalOverlayClick = handleWebLinkModalOverlayClick;
window.goToWebLinkStep = goToWebLinkStep;
window.submitWebLinkStep1 = submitWebLinkStep1;
window.updateWebLinkOrgPreview = updateWebLinkOrgPreview;
window.submitWebLinkFinal = submitWebLinkFinal;

async function saveNoteToGithub(filePath) {
  const ta = getTextarea();
  if (!ta) return;
  const content = ta.value;
  const commitMsgInput = document.getElementById("commit-message");
  const commitMessage = commitMsgInput ? commitMsgInput.value : "";
  const baseShaInput = document.getElementById("note-base-sha");
  const baseSha = baseShaInput ? baseShaInput.value : "";

  const saveBtn = document.getElementById("save-note-btn");
  if (saveBtn) {
    if (saveBtn.disabled) return;
    saveBtn.disabled = true;
    saveBtn.innerHTML = '<span class="spin">🔄</span>';
  }

  try {
    const formData = new FormData();
    formData.append("content", content);
    if (commitMessage) {
      formData.append("commit_message", commitMessage);
    }
    if (baseSha) {
      formData.append("base_sha", baseSha);
    }

    const res = await fetch(`/edit/${filePath}`, {
      method: "POST",
      body: formData
    });

    const data = await res.json();
    if (data.success) {
      showToast(data.message, "success");
      setTimeout(() => {
        window.location.href = `/notes/${filePath}`;
      }, 1000);
    } else {
      showToast(`Error al guardar: ${data.error}`, "error");
      if (saveBtn) {
        saveBtn.disabled = false;
        saveBtn.innerHTML = '💾';
      }
    }
  } catch (err) {
    showToast(`Error de red: ${err.message}`, "error");
    if (saveBtn) {
      saveBtn.disabled = false;
      saveBtn.innerHTML = '💾';
    }
  }
}

// Control de la barra de herramientas de edición desplegable
function toggleEditTools(openState) {
  const bar = document.getElementById("note-edit-bar");
  const arrow = document.getElementById("toggle-btn-arrow");
  const toggleBtn = document.getElementById("drawer-toggle-btn");
  if (!bar) return;

  const isCurrentlyOpen = bar.classList.contains("open");
  const shouldOpen = typeof openState === "boolean" ? openState : !isCurrentlyOpen;

  if (shouldOpen) {
    bar.classList.add("open");
    if (arrow) arrow.textContent = "▴";
    if (toggleBtn) toggleBtn.classList.add("active");
    try {
      localStorage.setItem("note_edit_tools_open", "true");
    } catch (e) {}
  } else {
    bar.classList.remove("open");
    if (arrow) arrow.textContent = "▾";
    if (toggleBtn) toggleBtn.classList.remove("active");
    try {
      localStorage.setItem("note_edit_tools_open", "false");
    } catch (e) {}
  }
}

function initEditTools() {
  const bar = document.getElementById("note-edit-bar");
  if (!bar) return;

  let stored = null;
  try {
    stored = localStorage.getItem("note_edit_tools_open");
  } catch (e) {}

  if (stored !== null) {
    toggleEditTools(stored === "true");
  } else {
    // Móvil (<= 768px): plegado por defecto para dar máximo espacio de escritura
    // Escritorio (> 768px): abierto por defecto
    const isMobile = window.innerWidth <= 768;
    toggleEditTools(!isMobile);
  }
}

// Alias de retrocompatibilidad
window.toggleEditDrawer = toggleEditTools;
window.initEditDrawer = initEditTools;


