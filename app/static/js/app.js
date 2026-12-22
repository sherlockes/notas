// Global App Utilities

function showToast(message, type = "info") {
  let container = document.getElementById("toast-container");
  if (!container) {
    container = document.createElement("div");
    container.id = "toast-container";
    document.body.appendChild(container);
  }

  const toast = document.createElement("div");
  toast.className = `toast toast-${type}`;
  toast.innerText = message;
  container.appendChild(toast);

  setTimeout(() => {
    toast.style.opacity = "0";
    toast.style.transition = "opacity 0.3s ease";
    setTimeout(() => toast.remove(), 300);
  }, 4000);
}

// Mobile Menu Toggle
function toggleMobileMenu() {
  const menu = document.getElementById("nav-links");
  const toggle = document.getElementById("nav-toggle");
  const icon = toggle ? toggle.querySelector(".hamburger-icon") : null;
  if (!menu) return;

  const isOpen = menu.classList.toggle("active");
  if (toggle) toggle.setAttribute("aria-expanded", isOpen ? "true" : "false");
  if (icon) icon.textContent = isOpen ? "✕" : "☰";
}

// Close mobile menu when clicking outside
document.addEventListener("click", (e) => {
  const menu = document.getElementById("nav-links");
  const toggle = document.getElementById("nav-toggle");
  if (menu && menu.classList.contains("active")) {
    if (!menu.contains(e.target) && !toggle.contains(e.target)) {
      menu.classList.remove("active");
      if (toggle) {
        toggle.setAttribute("aria-expanded", "false");
        const icon = toggle.querySelector(".hamburger-icon");
        if (icon) icon.textContent = "☰";
      }
    }
  }
});

// Sincronización con GitHub al pulsar sobre el usuario
async function syncWithGitHub() {
  const badge = document.getElementById("user-badge");
  const icon = badge ? badge.querySelector(".user-icon") : null;

  if (badge) {
    if (badge.classList.contains("syncing")) return; // Prevenir múltiples clics simultáneos
    badge.classList.add("syncing");
    if (icon) {
      icon.textContent = "🔄";
      icon.classList.add("spin");
    }
  }

  showToast("Sincronizando notas con GitHub...", "info");

  try {
    const res = await fetch("/sync", { method: "POST" });
    const data = await res.json();
    if (data.success) {
      showToast(`Sincronización completa: ${data.total} notas (${data.downloaded} actualizadas, ${data.cached} en caché)`, "success");
      setTimeout(() => {
        window.location.reload();
      }, 1200);
    } else {
      showToast(`Error de sincronización: ${data.error}`, "error");
    }
  } catch (err) {
    showToast(`Error de conexión al sincronizar: ${err.message}`, "error");
  } finally {
    if (badge) {
      badge.classList.remove("syncing");
      if (icon) {
        icon.textContent = "👤";
        icon.classList.remove("spin");
      }
    }
  }
}

// Notificación de captura rápida (Share Target) o errores pasados por URL
document.addEventListener("DOMContentLoaded", () => {
  const urlParams = new URLSearchParams(window.location.search);
  if (urlParams.get("shared") === "1") {
    showToast("✅ Contenido añadido a Borrador y guardado en GitHub", "success");
    const cleanUrl = window.location.pathname;
    window.history.replaceState({}, document.title, cleanUrl);
  } else if (urlParams.has("error")) {
    showToast(`⚠️ Error: ${urlParams.get("error")}`, "error");
    const cleanUrl = window.location.pathname;
    window.history.replaceState({}, document.title, cleanUrl);
  }
});
