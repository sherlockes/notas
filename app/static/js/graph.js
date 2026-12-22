// Graph Network Visualizer for Org-roam Notes

let network = null;
let allNodes = [];
let allEdges = [];

document.addEventListener("DOMContentLoaded", () => {
  initGraph();
});

async function initGraph() {
  const container = document.getElementById("network-graph");
  if (!container) return;

  try {
    const res = await fetch("/api/graph-data");
    const data = await res.json();

    allNodes = data.nodes || [];
    allEdges = data.edges || [];

    if (allNodes.length === 0) {
      container.innerHTML = '<div style="display:flex;height:100%;align-items:center;justify-content:center;color:var(--text-muted);">No hay notas disponibles para graficar.</div>';
      return;
    }

    const nodesDataSet = new vis.DataSet(allNodes.map(n => {
      // Create DOM element for Vis.js tooltip so HTML is properly rendered
      let tooltip = n.title;
      if (typeof n.title === "string" && (n.title.includes("<") || n.title.includes(">"))) {
        const div = document.createElement("div");
        div.className = "vis-tooltip-inner";
        div.innerHTML = n.title;
        tooltip = div;
      }

      return {
        id: n.id,
        label: n.label,
        title: tooltip,
        value: n.value,
        group: n.group,
        font: { color: "#ffffff", size: 14, face: "sans-serif" },
        shape: "dot",
        scaling: { min: 12, max: 35 }
      };
    }));

    const edgesDataSet = new vis.DataSet(allEdges.map(e => ({
      from: e.from,
      to: e.to,
      arrows: { to: { enabled: true, scaleFactor: 0.7 } },
      color: { color: "#6366f1", highlight: "#a855f7", opacity: 0.6 },
      width: 1.5,
      smooth: { type: "continuous" }
    })));

    const options = {
      nodes: {
        borderWidth: 2,
        color: {
          border: "#38bdf8",
          background: "#1e293b",
          highlight: { border: "#f472b6", background: "#3b82f6" }
        }
      },
      physics: {
        stabilization: true,
        solver: "forceAtlas2Based",
        forceAtlas2Based: {
          gravitationalConstant: -50,
          centralGravity: 0.01,
          springLength: 100,
          springConstant: 0.08
        }
      },
      interaction: {
        hover: true,
        tooltipDelay: 80,
        zoomView: true,
        dragView: true
      }
    };

    network = new vis.Network(container, { nodes: nodesDataSet, edges: edgesDataSet }, options);

    // Double click to open note directly
    network.on("doubleClick", (params) => {
      if (params.nodes && params.nodes.length > 0) {
        const nodeId = params.nodes[0];
        window.location.href = `/notes/${nodeId}`;
      }
    });

  } catch (err) {
    console.error("Error loading graph:", err);
    container.innerHTML = `<div style="padding:2rem;color:var(--danger);">Error al cargar grafo: ${err.message}</div>`;
  }
}
