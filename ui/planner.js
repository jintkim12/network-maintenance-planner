"use strict";

const data = JSON.parse(document.getElementById("evidence").textContent);
const byId = id => document.getElementById(id);
const nodes = new Map(data.topology.nodes.map(node => [node.id, node]));
const changes = new Map(data.changes.map(change => [change.id, change]));
const slots = new Map(data.windows.map(slot => [slot.id, slot]));
const number = new Intl.NumberFormat("en", {maximumFractionDigits: 2});
const fmt = value => number.format(value);
const gbps = value => `${fmt(value)} Gbps`;
const state = {plan: "proposed", windowId: null, sample: null, component: null};

function selectCheck(check) {
  state.sample = check.sample;
  state.component = check.component;
}

function windowResult() {
  return data[state.plan].windows.find(window => window.id === state.windowId);
}

function selectedCheck() {
  return windowResult().checks.find(check => check.sample === state.sample && check.component === state.component);
}

function setOptions(select, pairs, current) {
  select.replaceChildren(...pairs.map(([value, label]) => new Option(label, value)));
  select.value = current;
}

function renderWindowButtons() {
  for (const window of data[state.plan].windows) {
    const button = byId(`select-${window.id}`);
    button.setAttribute("aria-pressed", String(window.id === state.windowId));
    const status = button.querySelector(".window-status");
    status.classList.toggle("fail", !window.safe);
    status.textContent = window.safe ? "Passed" : `${window.failed_checks} failed`;
  }
}

function linkState(link, check) {
  if (check.offline.includes(link.id)) return "Offline";
  if (check.cut.includes(link.id)) return "Limiting cut";
  return check.flows[link.id] ? "Carrying traffic" : "Available";
}

function renderEvidence(check, window) {
  byId("served").textContent = fmt(check.served);
  byId("demand").textContent = `of ${gbps(check.demand)}`;
  const lost = check.shortfall > 0;
  const servedRatio = check.demand > 0 ? check.served / check.demand : 1;
  byId("servedBar").style.width = `${100 * servedRatio}%`;
  byId("servedBar").parentElement.classList.toggle("has-loss", lost);
  const status = byId("mapStatus");
  status.textContent = lost ? "Capacity shortfall" : "Demand met";
  status.classList.toggle("loss", lost);
  const verdict = byId("verdict");
  verdict.classList.toggle("loss", lost);
  verdict.textContent = lost ? `${gbps(check.shortfall)} of demand cannot be routed.` : "All workload demand can be routed.";
  const worstButton = byId("worst");
  worstButton.disabled = state.component === window.worst.component && state.sample === window.worst.sample;
  worstButton.textContent = worstButton.disabled ? "Viewing worst case" : "Inspect worst case ↗";
  byId("changes").textContent = window.changes.map(id => changes.get(id).label).join(" · ") || "No scheduled work";
  byId("known").textContent = (window.known_offline || slots.get(window.id).known_offline || []).join(", ") || "None";
  byId("fails").textContent = `${fmt(window.failed_checks)} of ${fmt(window.total_checks)}`;
  const podNames = check.cut_pods.map(id => nodes.get(id).label).join(", ");
  byId("cutProof").textContent = `${podNames || "No workload pods"} ${check.cut_pods.length === 1 ? "sits" : "sit"} behind the tightest capacity boundary. Usable links across it provide ${gbps(check.cut_capacity)} for ${gbps(check.cut_demand)} of demand.`;
  const unserved = Object.entries(check.unserved).filter(([, value]) => value > 0).map(([id, value]) => `${nodes.get(id).label} (${gbps(value)})`);
  byId("podImpact").textContent = unserved.length ? `This flow allocation leaves unmet demand at ${unserved.join(" and ")}.` : "";
  const rows = data.topology.links.map(link => {
    const row = document.createElement("tr");
    for (const text of [link.id, `${fmt(check.flows[link.id] || 0)} / ${gbps(link.capacity)}`, linkState(link, check)]) {
      const cell = document.createElement("td");
      cell.textContent = text;
      row.append(cell);
    }
    return row;
  });
  byId("flowTable").replaceChildren(...rows);
}

function render() {
  const plan = data[state.plan];
  const window = windowResult();
  const check = selectedCheck();
  for (const button of document.querySelectorAll("[data-plan]")) {
    button.setAttribute("aria-pressed", String(button.dataset.plan === state.plan));
  }
  const failed = plan.windows.reduce((sum, value) => sum + value.failed_checks, 0);
  const total = plan.windows.reduce((sum, value) => sum + value.total_checks, 0);
  const failedWindows = plan.windows.filter(value => !value.safe).length;
  byId("planSummary").textContent = failed
    ? `${fmt(failed)} of ${fmt(total)} checks fail across ${failedWindows} ${failedWindows === 1 ? "window" : "windows"}.`
    : `All ${fmt(total)} checks pass across ${plan.windows.length} windows.`;
  renderWindowButtons();
  const sampleLabels = [...new Set(window.checks.map(item => item.sample))];
  setOptions(byId("sample"), sampleLabels.map(label => [label, label]), state.sample);
  setOptions(byId("component"), window.checks.filter(item => item.sample === state.sample).map(item => [item.component, item.component_label]), state.component);
  renderEvidence(check, window);
  drawTopology();
}

const colors = {
  "Offline": "#f8ac94", "Limiting cut": "#ffcd78",
  "Carrying traffic": "#b9ec85", "Available": "#789b8c"
};

function drawTopology() {
  const canvas = byId("topology");
  const width = canvas.clientWidth, height = canvas.clientHeight;
  if (!width || !height) return;
  const ratio = Math.min(window.devicePixelRatio || 1, 3);
  canvas.width = Math.round(width * ratio);
  canvas.height = Math.round(height * ratio);
  const ctx = canvas.getContext("2d");
  ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
  const check = selectedCheck();
  const compact = width < 540;
  const sample = slots.get(state.windowId).samples.find(row => row.label === check.sample);
  const layout = new Map();
  for (const node of nodes.values()) {
    const rawLabel = node.label;
    const label = compact && node.kind === "pod" ? rawLabel.split(" ")[0] : rawLabel;
    const boxWidth = compact ? (node.kind === "pod" && label === "Operations" ? 75 : 69) : node.kind === "pod" ? 122 : 105;
    const boxHeight = compact ? 32 : 38;
    const x = Math.max(boxWidth / 2 + 5, Math.min(width - boxWidth / 2 - 5, width * node.x / 100));
    const y = Math.max(boxHeight / 2 + 5, Math.min(height - boxHeight / 2 - 5, height * node.y / 100));
    layout.set(node.id, {x, y, w: boxWidth, h: boxHeight, label});
  }
  const ports = new Map();
  for (const id of nodes.keys()) {
    for (const side of ["from", "to"]) {
      const opposite = side === "from" ? "to" : "from";
      const links = data.topology.links.filter(link => link[side] === id).sort((a, b) =>
        layout.get(a[opposite]).y - layout.get(b[opposite]).y || a.id.localeCompare(b.id));
      links.forEach((link, i) => {
        const box = layout.get(id);
        const offset = ((i + 1) / (links.length + 1) - .5) * (box.h - 4);
        ports.set(`${link.id}/${side}`, {x: box.x + (side === "from" ? 1 : -1) * box.w / 2, y: box.y + offset});
      });
    }
  }
  const order = ["Available", "Carrying traffic", "Offline", "Limiting cut"];
  const sorted = [...data.topology.links].sort((a, b) => order.indexOf(linkState(a, check)) - order.indexOf(linkState(b, check)));
  for (const link of sorted) {
    const a = ports.get(`${link.id}/from`), b = ports.get(`${link.id}/to`);
    const state = linkState(link, check);
    const bend = Math.max(12, (b.x - a.x) * .42);
    ctx.beginPath();ctx.moveTo(a.x, a.y);
    ctx.bezierCurveTo(a.x + bend, a.y, b.x - bend, b.y, b.x, b.y);
    ctx.strokeStyle = colors[state];
    ctx.setLineDash(state === "Offline" ? [4, 4] : []);
    ctx.lineWidth = state === "Limiting cut" ? 3 : state === "Available" ? 1.1 : 1.7;
    ctx.stroke();
  }
  ctx.setLineDash([]);
  for (const node of nodes.values()) {
    const box = layout.get(node.id);
    const sp = node.kind === "spine";
    const disabled = data.topology.links.filter(link => link.from === node.id || link.to === node.id).every(link => check.offline.includes(link.id));
    ctx.beginPath();ctx.roundRect(box.x - box.w / 2, box.y - box.h / 2, box.w, box.h, 4);
    ctx.fillStyle = sp ? (disabled ? "#d5c7b9" : "#dce8d5") : "#204940";ctx.fill();
    ctx.strokeStyle = disabled ? "#ffb79b" : "#88ab93";ctx.lineWidth = 1;ctx.stroke();
    ctx.textAlign = "center";ctx.textBaseline = "middle";
    ctx.font = `600 ${compact ? 10 : 12}px 'Segoe UI', Arial, sans-serif`;
    ctx.fillStyle = sp ? "#173b31" : "#f4f5e5";
    ctx.fillText(box.label, box.x, box.y - (compact ? 5 : 6), box.w - 4);
    let value;
    if (node.kind === "pod") value = `${gbps(sample.demand[node.id])} demand`;
    else if (node.kind === "gateway") value = `${gbps(check.served)} delivered`;
    else {
      const egress = data.topology.links.filter(link => link.from === node.id).reduce((sum, link) => sum + (check.flows[link.id] || 0), 0);
      value = disabled ? "Offline" : `${gbps(egress)} transit`;
    }
    ctx.fillStyle = sp ? "#375246" : "#c3ddc8";
    ctx.font = `${compact ? 8 : 10}px 'Segoe UI', Arial, sans-serif`;
    ctx.fillText(value, box.x, box.y + (compact ? 7 : 8), box.w - 4);
  }
  canvas.setAttribute("aria-label", `Topology for ${windowResult().label}, ${check.sample}, ${check.component_label}. ${gbps(check.served)} delivered out of ${gbps(check.demand)}. The link table lists all circuits.`);
}

function init() {
  const initial = [...data.proposed.windows].sort((a, b) => b.worst.shortfall - a.worst.shortfall)[0];
  state.windowId = initial.id;
  selectCheck(initial.worst);
  byId("linkCount").textContent = data.topology.links.length;
  byId("faultCount").textContent = new Set(data.baseline.windows.flatMap(window => window.checks.map(check => check.component)).filter(id => id !== "normal")).size;
  byId("methodcopy").textContent = `The search considered ${fmt(data.search.candidate_batches)} candidate batches under crew, sequence and capacity constraints. Completing all ${data.changes.length} changes safely requires at least ${data.search.minimum_occupied_windows} occupied windows. The recommended schedule meets that minimum.`;
  for (const change of data.changes) {
    const row = document.createElement("tr");
    const assignment = plan => data[plan].windows.find(slot => slot.changes.includes(change.id))?.label || "Unscheduled";
    for (const value of [change.label, assignment("proposed"), assignment("recommended")]) {
      const cell = document.createElement("td");
      cell.textContent = value;
      row.append(cell);
    }
    byId("assignments").append(row);
  }
  for (const slot of data.windows) {
    const button = document.createElement("button");
    button.type = "button";
    button.id = `select-${slot.id}`;
    button.className = "window";
    const label = document.createElement("span");
    label.className = "window-label";
    label.textContent = slot.label;
    const status = document.createElement("span");
    status.className = "window-status";
    button.append(label, status);
    button.addEventListener("click", () => {
      state.windowId = slot.id;
      selectCheck(windowResult().worst);
      render();
    });
    byId("windows").append(button);
  }
  for (const button of document.querySelectorAll("[data-plan]")) {
    button.addEventListener("click", () => {
      state.plan = button.dataset.plan;
      if (!selectedCheck()) selectCheck(windowResult().worst);
      render();
    });
  }
  byId("sample").addEventListener("change", event => {
    state.sample = event.target.value;
    if (!selectedCheck()) selectCheck(windowResult().checks.find(check => check.sample === state.sample));
    render();
  });
  byId("component").addEventListener("change", event => {
    state.component = event.target.value;
    render();
  });
  byId("worst").addEventListener("click", () => {selectCheck(windowResult().worst);render();});
  render();
  new ResizeObserver(drawTopology).observe(byId("topology").parentElement);
}

init();
