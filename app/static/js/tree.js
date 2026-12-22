// Tree View: Desktop Vertical View + Mobile Split 50/50 View

let treeChain = []; // Array of { file_path, title, outgoing, selectedChildPath }
let orphanNotes = []; // Array of { file_path, note_id, title, date, tags_list, outgoing, outgoing_count }
let selectedOrphanPath = null;
let isFetchingNode = false;

document.addEventListener("DOMContentLoaded", () => {
  const canvas = document.getElementById("tree-vertical-canvas");
  const orphansScript = document.getElementById("tree-orphans-data");
  if (orphansScript) {
    try {
      orphanNotes = JSON.parse(orphansScript.textContent || "[]");
    } catch (e) {
      console.error("Error parsing orphans", e);
      orphanNotes = [];
    }
  }

  if (canvas) {
    const initialNote = canvas.getAttribute("data-initial-note") || "";
    if (initialNote) {
      loadRootNote(initialNote);
    }
    // Always fetch fresh orphans from API to guarantee sync with database
    fetch(`/api/tree-orphans?exclude=${encodeURIComponent(initialNote)}`)
      .then(r => r.json())
      .then(d => {
        if (d.success && d.orphans) {
          orphanNotes = d.orphans;
          renderTree();
        }
      })
      .catch((err) => console.error("Error fetching orphans:", err));
  }
});

async function loadRootNote(filePath) {
  try {
    const res = await fetch(`/api/tree-node?identifier=${encodeURIComponent(filePath)}`);
    const data = await res.json();
    if (!data.success) {
      showToast(data.error || "Error al cargar la nota inicial", "error");
      return;
    }

    selectedOrphanPath = null;
    treeChain = [{
      file_path: data.note.file_path,
      title: data.note.title,
      outgoing: data.outgoing || [],
      selectedChildPath: null
    }];

    renderTree();
  } catch (err) {
    showToast(`Error de red: ${err.message}`, "error");
  }
}

// Mobile: Tapping a link on the right column selects it, puts it under index on the left, and loads its links on the right
async function selectMobileChild(childFilePath) {
  if (isFetchingNode) return;
  isFetchingNode = true;
  selectedOrphanPath = null;

  const lastIndex = treeChain.length - 1;
  if (lastIndex >= 0) {
    treeChain[lastIndex].selectedChildPath = childFilePath;
  }

  try {
    const res = await fetch(`/api/tree-node?identifier=${encodeURIComponent(childFilePath)}`);
    const data = await res.json();
    if (data.success) {
      treeChain.push({
        file_path: data.note.file_path,
        title: data.note.title,
        outgoing: data.outgoing || [],
        selectedChildPath: null
      });

      renderTree();

      // Auto scroll left column to show newly added note
      setTimeout(() => {
        const chainContainer = document.querySelector(".tree-mobile-chain");
        if (chainContainer) {
          chainContainer.scrollTop = chainContainer.scrollHeight;
        }
      }, 50);
    } else {
      showToast(data.error || "No se pudo cargar la nota", "error");
    }
  } catch (err) {
    showToast(`Error: ${err.message}`, "error");
  } finally {
    isFetchingNode = false;
  }
}

// Mobile: Backtrack to an earlier note in the chain
function backtrackTo(index) {
  selectedOrphanPath = null;
  if (index >= 0 && index < treeChain.length) {
    if (index < treeChain.length - 1) {
      treeChain[index].selectedChildPath = null;
      treeChain = treeChain.slice(0, index + 1);
    }
    renderTree();
  }
}

// Mobile: Select chain node from left column
function selectChainNode(index) {
  selectedOrphanPath = null;
  backtrackTo(index);
}

// Select an orphan note from the bottom section
function selectOrphanNode(filePath) {
  if (selectedOrphanPath === filePath) {
    selectedOrphanPath = null;
  } else {
    selectedOrphanPath = filePath;
  }
  renderTree();
}

// Desktop: Select child link in level
async function selectChild(levelIndex, childFilePath) {
  if (treeChain[levelIndex].selectedChildPath === childFilePath) {
    return;
  }

  selectedOrphanPath = null;
  treeChain[levelIndex].selectedChildPath = childFilePath;
  treeChain = treeChain.slice(0, levelIndex + 1);
  renderTree();

  try {
    const res = await fetch(`/api/tree-node?identifier=${encodeURIComponent(childFilePath)}`);
    const data = await res.json();
    if (data.success) {
      treeChain.push({
        file_path: data.note.file_path,
        title: data.note.title,
        outgoing: data.outgoing || [],
        selectedChildPath: null
      });

      renderTree();

      setTimeout(() => {
        const newLevelEl = document.getElementById(`tree-level-${treeChain.length - 1}`);
        if (newLevelEl) {
          newLevelEl.scrollIntoView({ behavior: "smooth", block: "nearest" });
        }
      }, 60);
    } else {
      showToast(data.error || "No se pudo cargar la nota enlazada", "error");
    }
  } catch (err) {
    showToast(`Error: ${err.message}`, "error");
  }
}

function renderDesktopHtml() {
  let html = '<div class="tree-desktop-view">';
  treeChain.forEach((node, index) => {
    if (index > 0) {
      html += `<div class="tree-vertical-connector"></div>`;
    }

    let linksHtml = "";
    if (node.outgoing && node.outgoing.length > 0) {
      linksHtml = node.outgoing.map(link => {
        const isSelected = node.selectedChildPath === link.file_path;
        return `
          <button type="button" 
                  class="tree-link-pill ${isSelected ? 'active' : ''}" 
                  onclick="selectChild(${index}, '${escapeAttr(link.file_path)}')">
            ${escapeHtml(link.title)}
          </button>
        `;
      }).join("");
    } else {
      linksHtml = `<span class="tree-no-links">(Sin enlaces salientes)</span>`;
    }

    const isRoot = index === 0;

    html += `
      <div class="tree-level" id="tree-level-${index}">
        <div class="tree-row">
          <!-- Cuadro: Título sin iconos de ver/editar, al pinchar abre en modo ver -->
          <a href="/notes/${escapeAttr(node.file_path)}" class="tree-node-box ${isRoot ? 'root-box' : ''}" title="Ver nota">
            <span class="tree-node-title">${escapeHtml(node.title)}</span>
          </a>

          <!-- Flecha conectora a la derecha -->
          <span class="tree-arrow-right">→</span>

          <!-- Enlaces salientes en una sola línea (solo el título) -->
          <div class="tree-links-row">
            ${linksHtml}
          </div>
        </div>
      </div>
    `;
  });

  // Sección inferior: Notas huérfanas
  if (orphanNotes && orphanNotes.length > 0) {
    html += `
      <div class="tree-desktop-orphans-section">
        <div class="tree-orphans-header">
          <span class="tree-orphans-title">🔗 Huérfanas</span>
          <span class="tree-orphans-desc">(a las que no podemos llegar mediante navegación entre notas)</span>
        </div>
        <div class="tree-desktop-orphans-list">
          ${orphanNotes.map(orphan => {
            const hasLinks = orphan.outgoing && orphan.outgoing.length > 0;
            let linksHtml = "";
            if (hasLinks) {
              linksHtml = orphan.outgoing.map(link => `
                <a href="/notes/${escapeAttr(link.file_path)}" class="tree-link-pill" title="Ver nota enlazada">
                  ${escapeHtml(link.title)}
                </a>
              `).join("");
            } else {
              linksHtml = '<span class="tree-no-links">(Sin enlaces)</span>';
            }

            return `
              <div class="tree-level tree-orphan-level">
                <div class="tree-row">
                  <a href="/notes/${escapeAttr(orphan.file_path)}" class="tree-node-box tree-orphan-box" title="Ver nota">
                    <span class="tree-node-title">${escapeHtml(orphan.title)}</span>
                  </a>
                  <span class="tree-arrow-right">→</span>
                  <div class="tree-links-row">
                    ${linksHtml}
                  </div>
                </div>
              </div>
            `;
          }).join("")}
        </div>
      </div>
    `;
  }

  html += '</div>';
  return html;
}

function renderMobileHtml() {
  const activeIndex = treeChain.length - 1;
  const activeNode = treeChain[activeIndex];

  // Columna izquierda: Cadena de notas seleccionadas empezando por index
  let leftChainHtml = "";
  treeChain.forEach((node, index) => {
    const isCurrent = !selectedOrphanPath && index === activeIndex;
    leftChainHtml += `
      <div class="tree-mobile-card ${isCurrent ? 'active' : ''}" 
           id="tree-mobile-node-${index}" 
           onclick="selectChainNode(${index})">
        <a href="/notes/${escapeAttr(node.file_path)}" 
           class="tree-mobile-card-link" 
           title="Ver nota"
           onclick="event.stopPropagation()">
          <span class="tree-mobile-card-title">${escapeHtml(node.title)}</span>
        </a>
        ${index < activeIndex || selectedOrphanPath ? `
          <button type="button" 
                  class="tree-mobile-back-btn" 
                  onclick="event.stopPropagation(); selectChainNode(${index})" 
                  title="Ver enlaces de esta nota">
            ↩
          </button>
        ` : ''}
      </div>
    `;

    if (index < treeChain.length - 1) {
      leftChainHtml += `<div class="tree-mobile-down-arrow">↓</div>`;
    }
  });

  // Columna izquierda abajo: Notas huérfanas
  let orphansHtml = "";
  if (orphanNotes && orphanNotes.length > 0) {
    orphansHtml = `
      <div class="tree-mobile-orphans">
        <div class="tree-orphans-header">
          <span>Huérfanas</span>
        </div>
        <div class="tree-mobile-orphans-list">
          ${orphanNotes.map((orphan, i) => {
            const isSelected = selectedOrphanPath === orphan.file_path;
            return `
              <div class="tree-mobile-card tree-orphan-card ${isSelected ? 'active' : ''}" 
                   id="tree-orphan-node-${i}"
                   onclick="selectOrphanNode('${escapeAttr(orphan.file_path)}')">
                <a href="/notes/${escapeAttr(orphan.file_path)}" 
                   class="tree-mobile-card-link" 
                   title="Ver nota"
                   onclick="event.stopPropagation()">
                  <span class="tree-mobile-card-title">${escapeHtml(orphan.title)}</span>
                </a>
                ${orphan.outgoing_count > 0 ? `
                  <span class="tree-orphan-badge" title="${orphan.outgoing_count} enlaces salientes">
                    ${orphan.outgoing_count} →
                  </span>
                ` : ''}
              </div>
            `;
          }).join("")}
        </div>
      </div>
    `;
  }

  // Columna derecha: Enlaces de la nota activa (sea de la cadena o una nota huérfana seleccionada)
  let rightLinksHtml = "";
  if (selectedOrphanPath) {
    const orphan = orphanNotes.find(o => o.file_path === selectedOrphanPath);
    if (orphan && orphan.outgoing && orphan.outgoing.length > 0) {
      rightLinksHtml = orphan.outgoing.map(link => {
        return `
          <a href="/notes/${escapeAttr(link.file_path)}" class="tree-mobile-link-item" title="Ver nota">
            <span class="tree-mobile-link-title">${escapeHtml(link.title)}</span>
            <span class="tree-mobile-link-arrow">→</span>
          </a>
        `;
      }).join("");
    } else {
      rightLinksHtml = `
        <div class="tree-no-links-box">
          <span>(Sin enlaces salientes)</span>
        </div>
      `;
    }
  } else if (activeNode && activeNode.outgoing && activeNode.outgoing.length > 0) {
    rightLinksHtml = activeNode.outgoing.map(link => {
      return `
        <button type="button" class="tree-mobile-link-item" onclick="selectMobileChild('${escapeAttr(link.file_path)}')">
          <span class="tree-mobile-link-title">${escapeHtml(link.title)}</span>
          <span class="tree-mobile-link-arrow">→</span>
        </button>
      `;
    }).join("");
  } else {
    rightLinksHtml = `
      <div class="tree-no-links-box">
        <span>(Sin enlaces salientes)</span>
      </div>
    `;
  }

  return `
    <div class="tree-mobile-view">
      <!-- Mitad izquierda: Notas seleccionadas arriba + Notas huérfanas empezando por abajo -->
      <div class="tree-mobile-col-left">
        <div class="tree-mobile-chain">
          ${leftChainHtml}
          ${orphansHtml}
        </div>
      </div>

      <!-- Línea vertical divisoria en el centro -->
      <div class="tree-mobile-divider"></div>

      <!-- Mitad derecha: Enlaces de la nota activa -->
      <div class="tree-mobile-col-right">
        <div class="tree-mobile-links">
          ${rightLinksHtml}
        </div>
      </div>
    </div>
  `;
}

function renderTree() {
  const container = document.getElementById("tree-vertical-canvas");
  if (!container) return;

  if (treeChain.length === 0) {
    container.innerHTML = '<div style="color:var(--text-muted);padding:2rem;">Cargando notas...</div>';
    return;
  }

  container.innerHTML = renderDesktopHtml() + renderMobileHtml();
}

function escapeHtml(str) {
  if (!str) return "";
  return String(str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#039;");
}

function escapeAttr(str) {
  if (!str) return "";
  return String(str)
    .replace(/'/g, "\\'")
    .replace(/"/g, "&quot;");
}
