function resolveApiBase() {
  const explicitApiBase =
    window.SMARTFARM_API_BASE ||
    document.querySelector('meta[name="api-base"]')?.content ||
    "";
  if (explicitApiBase) {
    return explicitApiBase.replace(/\/$/, "");
  }

  const { origin, protocol, port } = window.location;
  if (!origin || origin === "null" || protocol === "file:") {
    return "http://127.0.0.1:8000";
  }

  // Local dev usually serves HTML on 5500/3000/etc while the API stays on 8000.
  if (port && !["80", "443", "8000"].includes(port)) {
    return "http://127.0.0.1:8000";
  }

  return origin.replace(/\/$/, "");
}

const API_BASE = resolveApiBase();
const LOCATION_STORAGE_KEY = "smartfarm_location";
const CONTEXT_STORAGE_KEY = "smartfarm_context";
const WEATHER_STORAGE_KEY = "smartfarm_weather_cache";
const PAGE_KEY = document.body.dataset.page || "overview";

const ROUTES = {
  overview: { href: "index.html", title: "Overview", description: "Portfolio and farm-level summary." },
  farms: { href: "farms.html", title: "Farms", description: "Accessible farms, modules, and scopes." },
  monitoring: { href: "monitoring.html", title: "Live Monitoring", description: "Weather, soil, and live context." },
  insights: { href: "insights.html", title: "Predictive Insights", description: "Forecast-driven actions and risk view." },
  tasks: { href: "tasks.html", title: "Tasks", description: "Operational work queue in the current scope." },
  devices: { href: "devices.html", title: "Devices", description: "Equipment health and coverage by farm." },
  alerts: { href: "alerts.html", title: "Alerts", description: "Severity summary and active incidents." },
  settings: { href: "settings.html", title: "Settings", description: "Role, permissions, and active context." },
  performance: { href: "performance.html", title: "Performance Analytics", description: "Yield, water, and cost benchmarks." },
  users: { href: "users.html", title: "Users & Permissions", description: "Current role access and permission model." },
  fields: { href: "fields.html", title: "Assigned Fields", description: "Plots and zones available in this account scope." },
  story: { href: "story.html", title: "Farm Story", description: "Narrative presentation of the current farm." },
  sustainability: { href: "sustainability.html", title: "Sustainability Metrics", description: "Resource usage and resilience indicators." },
  gallery: { href: "gallery.html", title: "Crop Gallery", description: "Visual placeholders for plots, devices, and growth zones." }
};

const LABEL_TO_ROUTE = {
  "Overview": "overview",
  "Public Overview": "overview",
  "Farms": "farms",
  "Live Monitoring": "monitoring",
  "Predictive Insights": "insights",
  "Tasks": "tasks",
  "My Tasks": "tasks",
  "Devices": "devices",
  "Alerts": "alerts",
  "Settings": "settings",
  "Performance Analytics": "performance",
  "Users & Permissions": "users",
  "Assigned Fields": "fields",
  "Farm Story": "story",
  "Sustainability Metrics": "sustainability",
  "Crop Gallery": "gallery"
};

const state = {
  token: localStorage.getItem("token"),
  user: null,
  portfolio: null,
  farms: [],
  farmsById: {},
  currentFarmId: null,
  currentPlotId: "all",
  timeRange: "24h",
  farmDetail: null,
  weather: null,
  selectedCommandDeviceId: null,
  commandBusy: false
};

const PREFERENCE_LABELS = {
  theme_palette: {
    meadow: "Meadow",
    coast: "Coast",
    harvest: "Harvest",
  },
  background_style: {
    mist: "Soft Mist",
    grid: "Field Grid",
    orchard: "Orchard",
  },
  avatar_style: {
    initials: "Initials",
    leaf: "Leaf",
    sun: "Sun",
    water: "Water",
    barn: "Barn",
  },
  dashboard_density: {
    comfortable: "Comfortable",
    compact: "Compact",
  },
  default_time_range: {
    "24h": "Last 24h",
    "7d": "Last 7d",
    "30d": "Last 30d",
  },
};

const LANDING_OPTIONS = [
  { key: "overview", label: "Overview" },
  { key: "monitoring", label: "Live Monitoring" },
  { key: "insights", label: "Predictive Insights" },
  { key: "tasks", label: "Tasks" },
  { key: "alerts", label: "Alerts" },
  { key: "settings", label: "Settings" },
  { key: "farms", label: "Farms" },
];

function element(id) {
  return document.getElementById(id);
}

function setText(id, value) {
  const node = element(id);
  if (node) {
    node.textContent = value;
  }
}

function formatNumber(value, digits) {
  const numberValue = Number(value);
  if (!Number.isFinite(numberValue)) {
    return "--";
  }
  return numberValue.toFixed(digits);
}

function createAvatar(name) {
  const source = String(name || "").trim();
  if (!source) {
    return "??";
  }
  const tokens = source.split(/[\s._-]+/).filter(Boolean);
  if (tokens.length > 1) {
    return `${tokens[0][0]}${tokens[1][0]}`.toUpperCase();
  }
  return source.slice(0, 2).toUpperCase();
}

function avatarToken() {
  const avatarStyle = state.user && state.user.preferences ? state.user.preferences.avatar_style : "initials";
  const tokens = {
    initials: createAvatar(state.user ? state.user.display_name : ""),
    leaf: "LF",
    sun: "SN",
    water: "WT",
    barn: "BR",
  };
  return tokens[avatarStyle] || tokens.initials;
}

function applyPreferences() {
  const preferences = state.user && state.user.preferences ? state.user.preferences : {};
  document.body.dataset.theme = preferences.theme_palette || "meadow";
  document.body.dataset.background = preferences.background_style || "mist";
  document.body.dataset.density = preferences.dashboard_density || "comfortable";
}

function escapeHtml(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/\"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function ensureAuth() {
  if (!state.token) {
    window.location = "login.html";
    return false;
  }
  return true;
}

function authHeaders(includeJson) {
  const headers = { Authorization: `Bearer ${state.token}` };
  if (includeJson) {
    headers["Content-Type"] = "application/json";
  }
  return headers;
}

async function fetchJson(url, options) {
  const response = await fetch(url, options || {});
  const raw = await response.text();
  let data = null;
  try {
    data = raw ? JSON.parse(raw) : null;
  } catch (_) {
    data = null;
  }
  if (!response.ok) {
    const error = new Error(data && data.detail ? data.detail : raw || `HTTP ${response.status}`);
    error.status = response.status;
    throw error;
  }
  return data;
}

function loadStoredContext() {
  try {
    const raw = localStorage.getItem(CONTEXT_STORAGE_KEY);
    return raw ? JSON.parse(raw) : {};
  } catch (_) {
    return {};
  }
}

function saveStoredContext() {
  const payload = {
    farmId: state.currentFarmId,
    plotId: state.currentPlotId,
    timeRange: state.timeRange
  };
  localStorage.setItem(CONTEXT_STORAGE_KEY, JSON.stringify(payload));
}

function loadStoredCoords() {
  try {
    const raw = localStorage.getItem(LOCATION_STORAGE_KEY);
    return raw ? JSON.parse(raw) : null;
  } catch (_) {
    return null;
  }
}

function loadStoredWeather() {
  try {
    const raw = localStorage.getItem(WEATHER_STORAGE_KEY);
    return raw ? JSON.parse(raw) : null;
  } catch (_) {
    return null;
  }
}

function saveStoredWeather(payload) {
  const weatherCache = {
    farmId: state.currentFarmId,
    plotId: state.currentPlotId,
    timestamp: Date.now(),
    payload: payload
  };
  localStorage.setItem(WEATHER_STORAGE_KEY, JSON.stringify(weatherCache));
}

function routeForLabel(label) {
  const key = LABEL_TO_ROUTE[label] || "overview";
  return {
    key: key,
    href: ROUTES[key].href
  };
}

function currentFarm() {
  return state.farmsById[state.currentFarmId] || null;
}

function currentPlot() {
  const farm = currentFarm();
  if (!farm || state.currentPlotId === "all") {
    return null;
  }
  const plots = Array.isArray(farm.plots) ? farm.plots : [];
  return plots.find((plot) => plot.id === state.currentPlotId) || null;
}

function formatDateTime(value) {
  if (!value) {
    return "--";
  }
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) {
    return String(value);
  }
  return parsed.toLocaleString();
}

function commandStatusClass(status) {
  const value = String(status || "").toLowerCase();
  if (["completed", "received"].includes(value)) {
    return "ok";
  }
  if (["failed", "cancelled"].includes(value)) {
    return "danger";
  }
  if (["running", "dispatched", "queued"].includes(value)) {
    return "warn";
  }
  return "";
}

function planStatusClass(status) {
  const value = String(status || "").toLowerCase();
  if (value === "ready") {
    return "ok";
  }
  if (value === "waiting_for_device") {
    return "warn";
  }
  return "";
}

function buildReasonList(items) {
  const source = Array.isArray(items) ? items.filter(Boolean) : [];
  if (!source.length) {
    return `<div class="muted">No explanation available yet.</div>`;
  }
  return `
    <div class="reason-list">
      ${source.map((item) => `<div class="reason-item">${escapeHtml(item)}</div>`).join("")}
    </div>
  `;
}

function commandSummary(command) {
  if (command && command.summary) {
    return String(command.summary);
  }
  const target = command && typeof command.target === "object" ? command.target : {};
  const params = command && typeof command.params === "object" ? command.params : {};
  const parts = [];
  if (Number.isFinite(Number(target.litersPerM2))) {
    parts.push(`${formatNumber(target.litersPerM2, 1)} L/m2`);
  }
  if (Number.isFinite(Number(target.durationMin))) {
    parts.push(`${Math.round(Number(target.durationMin))} min`);
  }
  if (Number.isFinite(Number(target.openPercent))) {
    parts.push(`${Math.round(Number(target.openPercent))}% open`);
  }
  if (params.state) {
    parts.push(String(params.state).toUpperCase());
  }
  return parts.length ? parts.join(" | ") : "No parameters";
}

function deviceSelectLabel(device) {
  if (!device) {
    return "Unknown device";
  }
  const role = device.control_role || device.type || "Device";
  const status = device.status || "Unknown";
  return `${device.name} | ${role} | ${status}`;
}

function controllableDevices() {
  const devices = Array.isArray(state.farmDetail && state.farmDetail.devices) ? state.farmDetail.devices : [];
  return devices.filter((device) => device && device.source === "live" && device.supports_commands !== false);
}

function currentAutomationPlan() {
  return state.weather && state.weather.automation_plan ? state.weather.automation_plan : null;
}

function resolveSelectedCommandDeviceId() {
  const devices = controllableDevices();
  const availableIds = new Set(devices.map((device) => device.device_id));
  if (state.selectedCommandDeviceId && availableIds.has(state.selectedCommandDeviceId)) {
    return state.selectedCommandDeviceId;
  }
  const plan = currentAutomationPlan();
  if (plan && plan.device_id && availableIds.has(plan.device_id)) {
    state.selectedCommandDeviceId = plan.device_id;
    return state.selectedCommandDeviceId;
  }
  state.selectedCommandDeviceId = devices.length ? devices[0].device_id : null;
  return state.selectedCommandDeviceId;
}

function buildCommandPayload(plan, deviceId) {
  if (!plan || !deviceId || !state.currentFarmId) {
    return null;
  }
  const devices = controllableDevices();
  const selectedDevice = devices.find((device) => device.device_id === deviceId) || null;
  const plotId = selectedDevice && selectedDevice.plot_id
    ? selectedDevice.plot_id
    : (plan.plot_id || (state.currentPlotId !== "all" ? state.currentPlotId : ""));
  if (!plotId) {
    return null;
  }
  return {
    device_id: deviceId,
    farm_id: state.currentFarmId,
    plot_id: plotId,
    cmd: plan.recommended_action || "IRRIGATE",
    reason: plan.reason || "",
    source: "prediction_ui",
    target: plan.target || {},
    params: plan.params || {},
    window: plan.window || {},
    safety: plan.safety || {}
  };
}

function buildCommandPreview(plan, deviceId) {
  const payload = buildCommandPayload(plan, deviceId);
  if (!payload) {
    return "Refresh the forecast to generate a dispatch payload.";
  }
  return JSON.stringify({
    deviceId: payload.device_id,
    cmd: payload.cmd,
    target: payload.target,
    window: payload.window,
    safety: payload.safety
  }, null, 2);
}

function getSelectedCoords() {
  const plot = currentPlot();
  if (plot) {
    return { latitude: plot.latitude, longitude: plot.longitude };
  }
  const farm = currentFarm();
  if (!farm) {
    return null;
  }
  return { latitude: farm.latitude, longitude: farm.longitude };
}

function syncWeatherForContext() {
  const cached = loadStoredWeather();
  if (cached && cached.farmId === state.currentFarmId && cached.plotId === state.currentPlotId && cached.payload) {
    state.weather = cached.payload;
    state.selectedCommandDeviceId = cached.payload && cached.payload.automation_plan
      ? (cached.payload.automation_plan.device_id || null)
      : null;
    return;
  }
  state.weather = null;
  state.selectedCommandDeviceId = null;
}

function setStatus(message) {
  setText("pageStatus", message);
}

function updateClock() {
  const now = new Date();
  setText("clockChip", `${String(now.getHours()).padStart(2, "0")}:${String(now.getMinutes()).padStart(2, "0")}`);
}

function logout() {
  localStorage.removeItem("token");
  window.location = "login.html?reason=logout";
}

function renderProfile() {
  setText("profileName", state.user ? state.user.display_name : "--");
  setText("profileRole", state.user ? state.user.role_label : "--");
  setText("profileAvatar", avatarToken());
  setText("accountChip", `Account: ${state.user ? state.user.display_name : "--"}`);
  setText("roleChip", `Role: ${state.user ? state.user.role_label : "--"}`);
}

function renderNavigation() {
  const nav = element("navMenu");
  if (!nav) {
    return;
  }
  nav.innerHTML = "";
  const items = state.user && Array.isArray(state.user.navigation) ? state.user.navigation : [];
  items.forEach((label) => {
    const route = routeForLabel(label);
    const link = document.createElement("a");
    link.className = `nav-item${route.key === PAGE_KEY ? " active" : ""}`;
    link.href = route.href;
    link.textContent = label;
    nav.appendChild(link);
  });
}

function renderSelectors() {
  const farmSelector = element("farmSelector");
  const plotSelector = element("plotSelector");
  const timeRange = element("timeRange");

  if (!farmSelector || !plotSelector || !timeRange) {
    return;
  }

  farmSelector.innerHTML = "";
  state.farms.forEach((farm) => {
    const option = document.createElement("option");
    option.value = farm.id;
    option.textContent = `${farm.name} (${farm.type})`;
    farmSelector.appendChild(option);
  });
  farmSelector.value = state.currentFarmId || "";

  const farm = currentFarm();
  plotSelector.innerHTML = `<option value="all">All Plots</option>`;
  const plots = farm && Array.isArray(farm.plots) ? farm.plots : [];
  plots.forEach((plot) => {
    const option = document.createElement("option");
    option.value = plot.id;
    option.textContent = plot.name;
    plotSelector.appendChild(option);
  });
  plotSelector.value = state.currentPlotId || "all";
  timeRange.value = state.timeRange;
}

function renderChrome() {
  const farm = currentFarm();
  const plot = currentPlot();
  const pageMeta = ROUTES[PAGE_KEY] || ROUTES.overview;
  const plotLabel = plot ? plot.name : "All Plots";
  const subtitle = farm
    ? `${pageMeta.title} | ${state.user.role_label} | ${farm.name} | ${plotLabel}`
    : `${pageMeta.title} | ${state.user.role_label}`;
  setText("contextTitle", pageMeta.title);
  setText("contextSubtitle", subtitle);
  const alertCount = state.farmDetail && Array.isArray(state.farmDetail.alerts) ? state.farmDetail.alerts.length : 0;
  setText("alertChip", `Alerts: ${alertCount}`);
  if (state.weather) {
    setText("weatherChip", `Weather: ${formatNumber(state.weather.temp, 1)}C / ${formatNumber(state.weather.rain, 1)}mm`);
  } else {
    setText("weatherChip", "Weather: --");
  }
}

function tagList(values) {
  const items = Array.isArray(values) ? values : [];
  if (!items.length) {
    return `<span class="muted">No data</span>`;
  }
  return items.map((value) => `<span class="tag">${escapeHtml(value)}</span>`).join("");
}

function emptyState(title, description) {
  return `
    <article class="card empty-state">
      <h3>${escapeHtml(title)}</h3>
      <p class="muted">${escapeHtml(description)}</p>
    </article>
  `;
}

function summaryGrid(cards) {
  if (!cards.length) {
    return "";
  }
  return `
    <section class="kpi-grid compact-grid">
      ${cards.map((card) => `
        <article class="kpi-card">
          <div class="kpi-label">${escapeHtml(card.label)}</div>
          <div class="kpi-value">${escapeHtml(card.value)}${card.unit ? `<span class="kpi-unit">${escapeHtml(card.unit)}</span>` : ""}</div>
          <div class="muted">${escapeHtml(card.sub || "")}</div>
        </article>
      `).join("")}
    </section>
  `;
}

function pageHeader(title, description, trailing) {
  return `
    <section class="page-header">
      <div>
        <h2>${escapeHtml(title)}</h2>
        <p class="page-lead muted">${escapeHtml(description)}</p>
      </div>
      ${trailing ? `<div class="tag-wrap">${trailing}</div>` : ""}
    </section>
  `;
}

function selectOptions(options, selectedValue) {
  return options.map((option) => `
    <option value="${escapeHtml(option.value)}"${option.value === selectedValue ? " selected" : ""}>${escapeHtml(option.label)}</option>
  `).join("");
}

function severityCounts(alerts) {
  const source = Array.isArray(alerts) ? alerts : [];
  return source.reduce((acc, alert) => {
    const key = String(alert.severity || "info").toLowerCase();
    acc[key] = (acc[key] || 0) + 1;
    return acc;
  }, { info: 0, warn: 0, danger: 0 });
}

function buildAlertItems(alerts) {
  const source = Array.isArray(alerts) ? alerts : [];
  if (!source.length) {
    return `<div class="empty">No active alerts in this scope.</div>`;
  }
  return source.map((alert) => `
    <div class="alert-item">
      <div class="alert-severity ${escapeHtml(alert.severity || "info")}">${escapeHtml(String(alert.severity || "info").toUpperCase())}</div>
      <div>
        <div class="alert-title">${escapeHtml(alert.title)}</div>
        <div class="muted">${escapeHtml(alert.detail)}</div>
      </div>
      <div class="muted">${escapeHtml(alert.time)}</div>
    </div>
  `).join("");
}

function buildTaskRows(tasks) {
  const source = Array.isArray(tasks) ? tasks : [];
  if (!source.length) {
    return `<tr><td colspan="4" class="empty">No tasks in this scope.</td></tr>`;
  }
  return source.map((task) => `
    <tr>
      <td>${escapeHtml(task.title)}</td>
      <td>${escapeHtml(task.assignee)}</td>
      <td><span class="pill">${escapeHtml(task.status)}</span></td>
      <td>${escapeHtml(task.priority)}</td>
    </tr>
  `).join("");
}

function buildDeviceRows(devices) {
  const source = Array.isArray(devices) ? devices : [];
  if (!source.length) {
    return `<tr><td colspan="7" class="empty">No devices in this scope.</td></tr>`;
  }

  const latestTelemetry = (device) => {
    const parts = [];
    if (Number.isFinite(Number(device.temperature))) {
      parts.push(`T ${formatNumber(device.temperature, 1)}C`);
    }
    if (Number.isFinite(Number(device.humidity))) {
      parts.push(`H ${formatNumber(device.humidity, 1)}%`);
    }
    if (Number.isFinite(Number(device.battery))) {
      parts.push(`Battery ${formatNumber(device.battery, 0)}%`);
    }
    if (Number.isFinite(Number(device.rssi))) {
      parts.push(`RSSI ${formatNumber(device.rssi, 0)} dBm`);
    }
    if (!parts.length) {
      return device.connection_state ? String(device.connection_state) : "Awaiting telemetry";
    }
    return parts.join(" | ");
  };

  const latestCommand = (device) => {
    const command = device && device.last_command ? device.last_command : null;
    if (!command) {
      return `<span class="muted">No command</span>`;
    }
    return `
      <div><strong>${escapeHtml(command.cmd || "--")}</strong></div>
      <div><span class="pill ${commandStatusClass(command.status)}">${escapeHtml(String(command.status || "").toUpperCase())}</span></div>
      <div class="muted">${escapeHtml(commandSummary(command))}</div>
    `;
  };

  return source.map((device) => `
    <tr>
      <td>
        <strong>${escapeHtml(device.name)}</strong>
        <div class="muted">ID: ${escapeHtml(device.device_id || device.name)}</div>
      </td>
      <td>${escapeHtml(device.type)}</td>
      <td>${escapeHtml(String(device.protocol || "SIMULATED").toUpperCase())}</td>
      <td><span class="pill ${String(device.status).toLowerCase() === "online" ? "ok" : "warn"}">${escapeHtml(device.status)}</span></td>
      <td>${escapeHtml(device.last_seen)}</td>
      <td>${escapeHtml(latestTelemetry(device))}</td>
      <td class="cell-wrap">${latestCommand(device)}</td>
    </tr>
  `).join("");
}

function buildCommandRows(commands) {
  const source = Array.isArray(commands) ? commands : [];
  if (!source.length) {
    return `<tr><td colspan="6" class="empty">No control commands issued in this scope.</td></tr>`;
  }
  return source.map((command) => `
    <tr>
      <td>
        <strong>${escapeHtml(command.job_id || "--")}</strong>
        <div class="muted">${escapeHtml(command.device_id || "--")}</div>
      </td>
      <td>${escapeHtml(command.cmd || "--")}</td>
      <td class="cell-wrap">${escapeHtml(commandSummary(command))}</td>
      <td><span class="pill ${commandStatusClass(command.status)}">${escapeHtml(String(command.status || "").toUpperCase())}</span></td>
      <td class="cell-wrap">${escapeHtml(command.window && command.window.start ? `${formatDateTime(command.window.start)} -> ${formatDateTime(command.window.end)}` : "Immediate / none")}</td>
      <td>${escapeHtml(command.completed_at ? formatDateTime(command.completed_at) : formatDateTime(command.updated_at || command.created_at))}</td>
    </tr>
  `).join("");
}

function buildPortfolioSection() {
  if (!state.user.permissions.includes("view:portfolio")) {
    return "";
  }
  const portfolio = state.portfolio || {};
  const kpis = portfolio.kpis || {};
  const riskItems = Array.isArray(portfolio.farm_risk_ranking) ? portfolio.farm_risk_ranking : [];
  const comparison = Array.isArray(portfolio.farm_comparison) ? portfolio.farm_comparison : [];
  return `
    <section class="stack">
      ${summaryGrid([
        { label: "Total Yield", value: formatNumber(kpis.total_yield_tons, 1), unit: "tons", sub: "Across accessible farms" },
        { label: "Total Water", value: formatNumber(kpis.total_water_m3, 1), unit: "m3", sub: "Usage today" },
        { label: "Total Cost", value: formatNumber(kpis.total_cost_usd, 0), unit: "USD", sub: "Operations today" },
        { label: "Active Alerts", value: Number.isFinite(Number(kpis.active_alerts)) ? String(kpis.active_alerts) : "--", unit: "items", sub: "Portfolio incidents" }
      ])}
      <section class="two-col">
        <article class="card">
          <div class="card-head"><h3>Top Risk Farms</h3></div>
          <div class="risk-list">
            ${riskItems.length ? riskItems.map((farm, index) => `
              <div class="risk-item">
                <div>
                  <div class="risk-title">${index + 1}. ${escapeHtml(farm.farm_name)}</div>
                  <div class="muted">Alerts: ${escapeHtml(farm.active_alerts)}</div>
                </div>
                <div class="risk-score">Risk ${escapeHtml(farm.risk_score)}</div>
              </div>
            `).join("") : `<div class="empty">No portfolio risk data.</div>`}
          </div>
        </article>
        <article class="card">
          <div class="card-head"><h3>Farm Comparison</h3></div>
          <div class="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Farm</th>
                  <th>Yield (t)</th>
                  <th>Water (m3)</th>
                  <th>Cost (USD)</th>
                </tr>
              </thead>
              <tbody>
                ${comparison.length ? comparison.map((farm) => `
                  <tr>
                    <td>${escapeHtml(farm.farm_name)}</td>
                    <td>${formatNumber(farm.yield_tons, 1)}</td>
                    <td>${formatNumber(farm.water_today_m3, 1)}</td>
                    <td>${formatNumber(farm.cost_today_usd, 0)}</td>
                  </tr>
                `).join("") : `<tr><td colspan="4" class="empty">No comparison data.</td></tr>`}
              </tbody>
            </table>
          </div>
        </article>
      </section>
    </section>
  `;
}

function buildFarmSnapshot() {
  const farm = currentFarm();
  const detail = state.farmDetail || {};
  if (!farm) {
    return emptyState("No Farm Selected", "Select a farm to load dashboard data.");
  }
  return `
    <section class="stack">
      ${summaryGrid([
        { label: "Plots", value: String((detail.farm && detail.farm.plots ? detail.farm.plots.length : 0)), unit: "zones", sub: "Current visible scope" },
        { label: "Devices", value: String((detail.devices || []).length), unit: "units", sub: "Tracked equipment" },
        { label: "Tasks", value: String((detail.tasks || []).length), unit: "items", sub: "Operational backlog" },
        { label: "Alerts", value: String((detail.alerts || []).length), unit: "items", sub: "Current incidents" }
      ])}
      <section class="two-col">
        <article class="card">
          <div class="card-head"><h3>Farm Snapshot</h3></div>
          <div class="detail-grid">
            <div class="detail-item"><span class="detail-label">Organization</span><strong>${escapeHtml(farm.organization)}</strong></div>
            <div class="detail-item"><span class="detail-label">Farm Type</span><strong>${escapeHtml(farm.type)}</strong></div>
            <div class="detail-item"><span class="detail-label">Weather Station</span><strong>${escapeHtml(detail.farm ? detail.farm.weather_station : "--")}</strong></div>
            <div class="detail-item"><span class="detail-label">Metrics</span><strong>${escapeHtml((farm.supported_metrics || []).join(", "))}</strong></div>
          </div>
        </article>
        <article class="card">
          <div class="card-head"><h3>Capabilities</h3></div>
          <div class="capability-block">
            <div>
              <div class="cap-title">Enabled Modules</div>
              <div class="tag-wrap">${tagList(farm.modules)}</div>
            </div>
            <div>
              <div class="cap-title">Available Metrics</div>
              <div class="tag-wrap">${tagList(farm.supported_metrics)}</div>
            </div>
          </div>
        </article>
      </section>
    </section>
  `;
}
function renderOverviewPage() {
  const lead = state.user.is_multi_farm
    ? "Use this page for farm-level and portfolio-level context before drilling down."
    : "A compact snapshot of the active farm, tasks, and risk posture.";
  return `
    ${pageHeader("Overview", lead, tagList([state.user.role_label, currentFarm() ? currentFarm().name : "No Farm"]))}
    ${buildPortfolioSection()}
    ${buildFarmSnapshot()}
  `;
}

function renderMonitoringPage() {
  const farm = currentFarm();
  if (!farm) {
    return emptyState("Monitoring Unavailable", "You do not have an active farm context.");
  }
  const weather = state.weather || {};
  const soilBadge = weather.soil < 30 ? "Low" : weather.soil <= 55 ? "Normal" : "High";
  const tempBadge = weather.temp > 30 ? "Hot" : weather.temp < 10 ? "Cold" : "Comfort";
  const tensionBadge = weather.tension > 60 ? "Dry" : weather.tension > 35 ? "Watch" : "Good";
  return `
    ${pageHeader("Live Monitoring", "Real-time operational view for the selected farm and plot.", tagList([farm.type, state.currentPlotId === "all" ? "All Plots" : currentPlot().name]))}
    <article class="card location-card">
      <div class="card-head">
        <h3>Farm Weather Source</h3>
        <span class="muted" id="pageStatus">This page uses the farm location saved in setup.</span>
      </div>
      <div class="location-row">
        <div class="info-card full-span">
          <h4>Saved Farm Location</h4>
          <p>The active farm location is stored in the backend and used automatically when you refresh weather or forecast data.</p>
        </div>
        <button class="btn btn-primary" id="btnUpdateWeather">Update Weather</button>
      </div>
    </article>
    ${summaryGrid([
      { label: "Soil Moisture", value: formatNumber(weather.soil, 0), unit: "%", sub: `Status: ${soilBadge}` },
      { label: "Temperature", value: formatNumber(weather.temp, 1), unit: "C", sub: `Status: ${tempBadge}` },
      { label: "Tensiometer", value: formatNumber(weather.tension, 0), unit: "kPa", sub: `Status: ${tensionBadge}` },
      { label: "Rainfall", value: formatNumber(weather.rain, 1), unit: "mm", sub: weather.irrigation_hint || "Update weather to generate hint" }
    ])}
    <section class="two-col">
      <article class="card chart-card">
        <div class="card-head">
          <div>
            <h3>Soil Trend and Forecast</h3>
            <p class="muted" id="chartRangeLabel">Last 24h</p>
          </div>
          <div class="segmented">
            <button class="range-btn${state.timeRange === "24h" ? " active" : ""}" data-range="24h">24h</button>
            <button class="range-btn${state.timeRange === "7d" ? " active" : ""}" data-range="7d">7d</button>
            <button class="range-btn${state.timeRange === "30d" ? " active" : ""}" data-range="30d">30d</button>
          </div>
        </div>
        <div class="chart-canvas" id="soilChartCanvas"></div>
      </article>
      <article class="card">
        <div class="card-head"><h3>Farm Capability</h3></div>
        <div class="capability-block">
          <div>
            <div class="cap-title">Enabled Modules</div>
            <div class="tag-wrap">${tagList(farm.modules)}</div>
          </div>
          <div>
            <div class="cap-title">Available Metrics</div>
            <div class="tag-wrap">${tagList(farm.supported_metrics)}</div>
          </div>
          <div class="detail-grid single-column">
            <div class="detail-item"><span class="detail-label">Last update</span><strong>${weather.temp ? new Date().toLocaleTimeString() : "--"}</strong></div>
            <div class="detail-item"><span class="detail-label">Irrigation hint</span><strong>${escapeHtml(weather.irrigation_hint || "--")}</strong></div>
          </div>
        </div>
      </article>
    </section>
  `;
}

function renderInsightsPage() {
  const farm = currentFarm();
  if (!farm) {
    return emptyState("Insights Unavailable", "You do not have an active farm context.");
  }
  const detail = state.farmDetail || {};
  const weather = state.weather || {};
  const plan = currentAutomationPlan();
  const devices = controllableDevices();
  const selectedDeviceId = resolveSelectedCommandDeviceId();
  const selectedDevice = devices.find((device) => device.device_id === selectedDeviceId) || null;
  const commandPayload = buildCommandPayload(plan, selectedDeviceId);
  const forecast = Array.isArray(weather.soil_forecast) ? weather.soil_forecast.map(Number).filter(Number.isFinite) : [];
  const minForecast = forecast.length ? Math.min.apply(null, forecast) : null;
  const riskScore = detail.farm && detail.farm.kpis ? detail.farm.kpis.risk_score : "--";
  const hasPlan = !!plan;
  const amountLabel = plan && Number.isFinite(Number(plan.target && plan.target.litersPerM2))
    ? formatNumber(plan.target.litersPerM2, 1)
    : "--";
  const durationLabel = plan && Number.isFinite(Number(plan.target && plan.target.durationMin))
    ? String(Math.round(Number(plan.target.durationMin)))
    : "--";
  const actionLabel = plan ? plan.recommended_action : "--";
  const actionButtonLabel = plan && plan.recommended_action === "IRRIGATE" ? "Queue Irrigation Command" : "Queue Recommended Action";
  const actionHint = !hasPlan
    ? "Run a forecast first. This panel will then explain the recommendation, the selected device, and the exact command."
    : !devices.length
      ? "No real online device has been detected in this scope yet."
      : selectedDevice && String(selectedDevice.status).toLowerCase() !== "online"
        ? "The selected device is currently offline. The command can still be queued, but execution must wait until it reconnects."
        : plan && !plan.should_irrigate
          ? "The forecast does not justify automatic irrigation right now, so the suggested fallback is a status query."
          : "Queueing this command will place it in the backend dispatch queue for the selected device.";
  const readinessLabel = !hasPlan
    ? "Forecast required"
    : plan.status === "ready"
      ? "Ready to queue"
      : plan.status === "waiting_for_device"
        ? "Queues until device reconnects"
        : "Advisory only";
  const preferredDevice = plan && plan.selected_device && devices.some((device) => device.device_id === plan.selected_device.device_id)
    ? plan.selected_device
    : null;
  const isOverridden = !!(plan && plan.device_id && selectedDeviceId && plan.device_id !== selectedDeviceId);
  const deviceOptions = devices;
  const showPlanDetails = hasPlan;
  const showDispatchControls = hasPlan && deviceOptions.length > 0;
  return `
    ${pageHeader("Predictive Insights", "LSTM forecast, irrigation recommendation, and near-term risk review.", tagList([farm ? farm.name : "No Farm", weather.forecast_hours ? `${weather.forecast_hours}h forecast` : "No forecast"]))}
    ${summaryGrid([
      { label: "Irrigation Advice", value: weather.irrigation_hint || "--", unit: "", sub: "Generated from forecast profile" },
      { label: "Min Forecast Soil", value: minForecast === null ? "--" : formatNumber(minForecast, 1), unit: "%", sub: "Lowest next-period soil level" },
      { label: "Recommended Water", value: amountLabel, unit: "L/m2", sub: `Duration ${durationLabel} min` },
      { label: "Farm Risk Score", value: String(riskScore), unit: "", sub: actionLabel === "--" ? "Backend-defined farm risk" : `Next action ${actionLabel}` }
    ])}
    <section class="two-col">
      <article class="card chart-card">
        <div class="card-head">
          <div>
            <h3>Forecast Curve</h3>
            <p class="muted" id="chartRangeLabel">Last 24h</p>
          </div>
          <div class="segmented">
            <button class="range-btn${state.timeRange === "24h" ? " active" : ""}" data-range="24h">24h</button>
            <button class="range-btn${state.timeRange === "7d" ? " active" : ""}" data-range="7d">7d</button>
            <button class="range-btn${state.timeRange === "30d" ? " active" : ""}" data-range="30d">30d</button>
          </div>
        </div>
        <div class="chart-canvas" id="soilChartCanvas"></div>
      </article>
      <article class="card">
        <div class="card-head">
          <h3>Model-to-Device Control</h3>
          <span class="pill ${planStatusClass(plan ? plan.status : "")}">${escapeHtml(readinessLabel)}</span>
        </div>
        <div class="stack-block">
          <div class="recommendation-hero">
            <div class="muted section-eyebrow">Recommended action</div>
            <h3>${escapeHtml(plan ? plan.headline : "No device control recommendation yet.")}</h3>
            <p>${escapeHtml(plan ? plan.recommendation_summary : "Run Refresh Forecast to generate an actionable recommendation from the current model output.")}</p>
          </div>
          ${showPlanDetails ? `
            <div class="detail-grid">
              <div class="detail-item"><span class="detail-label">Command</span><strong>${escapeHtml(actionLabel)}</strong></div>
              <div class="detail-item"><span class="detail-label">Backend Preferred Device</span><strong>${escapeHtml(preferredDevice && preferredDevice.name ? preferredDevice.name : "No eligible device")}</strong></div>
              <div class="detail-item"><span class="detail-label">Execution Window</span><strong>${escapeHtml(plan && plan.window && plan.window.start ? `${formatDateTime(plan.window.start)} -> ${formatDateTime(plan.window.end)}` : "Immediate / none")}</strong></div>
              <div class="detail-item"><span class="detail-label">Current Dispatch Target</span><strong>${escapeHtml(showDispatchControls && selectedDevice ? selectedDevice.name : "Unavailable until a real device is online")}</strong></div>
            </div>
            <div class="detail-grid">
              <div class="detail-item"><span class="detail-label">Safety Rule</span><strong>${escapeHtml(plan && plan.safety ? `Max ${plan.safety.maxDurationMin || "--"} min, stop if rain >= ${plan.safety.stopIfRainMm || "--"} mm` : "--")}</strong></div>
              <div class="detail-item"><span class="detail-label">Why This Device</span><strong>${escapeHtml(preferredDevice && preferredDevice.control_role ? preferredDevice.control_role : "No eligible device role available")}</strong></div>
            </div>
            <div class="two-col two-col-equal">
              <div class="info-card">
                <h4>Why the Model Recommends This</h4>
                ${buildReasonList(plan ? plan.rationale : [])}
              </div>
              <div class="info-card">
                <h4>Why This Device Was Selected</h4>
                <p><strong>${escapeHtml(preferredDevice && preferredDevice.selection_title ? preferredDevice.selection_title : "No real online device has been selected yet.")}</strong></p>
                <p class="muted">${escapeHtml(preferredDevice && preferredDevice.selection_detail ? preferredDevice.selection_detail : "Automatic control will remain hidden until the backend sees a real device report telemetry and stay online.")}</p>
                ${isOverridden ? `<p class="muted">You have manually overridden the backend preference. The command will be sent to ${escapeHtml(selectedDevice ? selectedDevice.name : selectedDeviceId)} instead.</p>` : ""}
              </div>
            </div>
          ` : ""}
          ${showDispatchControls ? `
            <div class="form-grid command-form">
              <label class="field full-span">
                <span>Dispatch Target</span>
                <select id="commandDeviceSelect">
                  ${selectOptions(
                    deviceOptions.map((device) => ({
                      value: device.device_id,
                      label: deviceSelectLabel(device)
                    })),
                    selectedDeviceId
                  )}
                </select>
              </label>
            </div>
          ` : hasPlan ? `
            <div class="info-card">
              <h4>Automatic Control Is Locked</h4>
              <p>No physical online device has been detected in this scope, so dispatch targeting is hidden.</p>
              <p class="muted">Once a real device registers, reports telemetry, and stays online, the dispatch selector will appear here.</p>
            </div>
          ` : ""}
          <div class="form-actions">
            <div class="inline-actions">
              <button class="btn btn-ghost" id="btnRefreshPrediction">Refresh Forecast</button>
              <button class="btn btn-primary" id="btnIssueCommand"${commandPayload && !state.commandBusy ? "" : " disabled"}>${escapeHtml(actionButtonLabel)}</button>
            </div>
            <span class="muted" id="commandActionHint">${escapeHtml(actionHint)}</span>
          </div>
          <div class="info-card">
            <h4>Command Preview</h4>
            <pre class="command-preview">${escapeHtml(buildCommandPreview(plan, selectedDeviceId))}</pre>
          </div>
        </div>
      </article>
    </section>
    <article class="card">
      <div class="card-head"><h3>Active Alerts Influencing Risk</h3></div>
      <div class="alert-list">${buildAlertItems(detail.alerts)}</div>
    </article>
  `;
}

function renderTasksPage() {
  const tasks = Array.isArray(state.farmDetail && state.farmDetail.tasks) ? state.farmDetail.tasks : [];
  const openCount = tasks.filter((task) => String(task.status).toLowerCase() === "open").length;
  const progressCount = tasks.filter((task) => String(task.status).toLowerCase().includes("progress")).length;
  const doneCount = tasks.filter((task) => String(task.status).toLowerCase() === "done").length;
  const highCount = tasks.filter((task) => String(task.priority).toLowerCase() === "high").length;
  return `
    ${pageHeader("Tasks", "Operational task management for the active farm context.", tagList([state.user.role_label, state.currentPlotId === "all" ? "All Plots" : currentPlot() ? currentPlot().name : state.currentPlotId]))}
    ${summaryGrid([
      { label: "Open", value: String(openCount), unit: "tasks", sub: "Waiting to start" },
      { label: "In Progress", value: String(progressCount), unit: "tasks", sub: "Under execution" },
      { label: "Done", value: String(doneCount), unit: "tasks", sub: "Completed items" },
      { label: "High Priority", value: String(highCount), unit: "tasks", sub: "Needs attention first" }
    ])}
    <article class="card">
      <div class="card-head"><h3>Task List</h3></div>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Task</th>
              <th>Assignee</th>
              <th>Status</th>
              <th>Priority</th>
            </tr>
          </thead>
          <tbody>${buildTaskRows(tasks)}</tbody>
        </table>
      </div>
    </article>
  `;
}

function renderDevicesPage() {
  const devices = Array.isArray(state.farmDetail && state.farmDetail.devices) ? state.farmDetail.devices : [];
  const commands = Array.isArray(state.farmDetail && state.farmDetail.commands) ? state.farmDetail.commands : [];
  const onlineCount = devices.filter((device) => String(device.status).toLowerCase() === "online").length;
  const offlineCount = devices.filter((device) => String(device.status).toLowerCase() !== "online").length;
  const wifiCount = devices.filter((device) => String(device.protocol).toLowerCase() === "wifi").length;
  const queuedCount = commands.filter((command) => ["queued", "dispatched", "received", "running"].includes(String(command.status).toLowerCase())).length;
  const deviceMetrics = Array.from(new Set(devices.flatMap((device) => Array.isArray(device.metrics) ? device.metrics : [])));
  const protocols = Array.from(new Set(devices.map((device) => String(device.protocol || "simulated").toUpperCase())));
  return `
    ${pageHeader("Devices", "Status and coverage of monitored equipment.", tagList([currentFarm() ? currentFarm().name : "No Farm", `${devices.length} devices`, "Auto refresh 5s"]))}
    ${summaryGrid([
      { label: "Online", value: String(onlineCount), unit: "devices", sub: "Healthy connections" },
      { label: "Offline", value: String(offlineCount), unit: "devices", sub: "Needs review" },
      { label: "WiFi", value: String(wifiCount), unit: "devices", sub: "Arduino / LAN uplinks" },
      { label: "Queued Commands", value: String(queuedCount), unit: "jobs", sub: "Pending or in-flight control" }
    ])}
    <section class="two-col">
      <article class="card">
        <div class="card-head"><h3>Device Status</h3></div>
        <div class="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Device</th>
                <th>Type</th>
                <th>Protocol</th>
                <th>Status</th>
                <th>Last Seen</th>
                <th>Latest Telemetry</th>
                <th>Last Command</th>
              </tr>
            </thead>
            <tbody>${buildDeviceRows(devices)}</tbody>
          </table>
        </div>
      </article>
      <article class="card">
        <div class="card-head"><h3>Scope Coverage</h3></div>
        <div class="capability-block">
          <div>
            <div class="cap-title">Detected Protocols</div>
            <div class="tag-wrap">${tagList(protocols)}</div>
          </div>
          <div>
            <div class="cap-title">Live Device Metrics</div>
            <div class="tag-wrap">${tagList(deviceMetrics)}</div>
          </div>
        </div>
      </article>
    </section>
    <article class="card">
      <div class="card-head"><h3>Recent Device Commands</h3></div>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Job</th>
              <th>Command</th>
              <th>Parameters</th>
              <th>Status</th>
              <th>Window</th>
              <th>Updated</th>
            </tr>
          </thead>
          <tbody>${buildCommandRows(commands)}</tbody>
        </table>
      </div>
    </article>
  `;
}

function renderAlertsPage() {
  const alerts = Array.isArray(state.farmDetail && state.farmDetail.alerts) ? state.farmDetail.alerts : [];
  const counts = severityCounts(alerts);
  return `
    ${pageHeader("Alerts", "Incident list for the active farm and plot scope.", tagList([currentFarm() ? currentFarm().name : "No Farm", `${alerts.length} total`]))}
    ${summaryGrid([
      { label: "Critical", value: String(counts.danger || 0), unit: "alerts", sub: "Immediate action" },
      { label: "Warning", value: String(counts.warn || 0), unit: "alerts", sub: "Monitor closely" },
      { label: "Info", value: String(counts.info || 0), unit: "alerts", sub: "Advisory items" },
      { label: "Visible Scope", value: state.currentPlotId === "all" ? "All" : currentPlot() ? currentPlot().name : state.currentPlotId, unit: "", sub: "Context filter" }
    ])}
    <article class="card">
      <div class="card-head"><h3>Alert Feed</h3></div>
      <div class="alert-list">${buildAlertItems(alerts)}</div>
    </article>
  `;
}

function renderSettingsPage() {
  const preferences = state.user.preferences || {};
  const landingOptions = LANDING_OPTIONS
    .filter((item) => (state.user.navigation || []).some((label) => routeForLabel(label).key === item.key))
    .map((item) => ({ value: item.key, label: item.label }));
  const scopeItems = state.farms.map((farm) => `
    <div class="scope-item">
      <strong>${escapeHtml(farm.name)}</strong>
      <span class="muted">${escapeHtml(farm.is_custom ? "Custom farm" : "Catalog farm")} | ${escapeHtml((farm.plots || []).map((plot) => plot.name).join(", ") || "All plots")}</span>
    </div>
  `).join("");
  return `
    ${pageHeader("Settings", "Create farms once, store their locations in the backend, and tune your dashboard preferences.", tagList([state.user.role_label, `${state.farms.length} farm(s)`]))}
    <section class="two-col">
      <article class="card">
        <div class="card-head"><h3>Create Farm</h3></div>
        <div class="form-grid">
          <label class="field">
            <span>Farm Name</span>
            <input id="farmNameInput" class="auth-input" placeholder="e.g. Cedar Ridge" />
          </label>
          <label class="field">
            <span>Farm Type</span>
            <select id="farmTypeInput" class="auth-input">
              <option value="Open Field">Open Field</option>
              <option value="Greenhouse">Greenhouse</option>
              <option value="Orchard">Orchard</option>
            </select>
          </label>
          <label class="field full-span">
            <span>Organization</span>
            <input id="farmOrgInput" class="auth-input" placeholder="Optional operator or organization name" />
          </label>
          <label class="field">
            <span>Latitude</span>
            <input id="farmLatitudeInput" class="auth-input" placeholder="31.2304" />
          </label>
          <label class="field">
            <span>Longitude</span>
            <input id="farmLongitudeInput" class="auth-input" placeholder="121.4737" />
          </label>
          <div class="form-actions full-span">
            <label class="check-row">
              <input id="farmDefaultInput" type="checkbox" checked />
              <span>Set as default farm after creation</span>
            </label>
            <div class="inline-actions">
              <button class="btn" id="farmUseGeoBtn">Use My Location</button>
              <button class="btn btn-primary" id="farmCreateBtn">Create Farm</button>
            </div>
          </div>
          <p class="muted full-span" id="farmSetupStatus">The saved farm location is used later for weather and prediction calls, without showing coordinates on the monitoring panel.</p>
        </div>
      </article>
      <article class="card">
        <div class="card-head"><h3>Display Preferences</h3></div>
        <div class="form-grid">
          <label class="field">
            <span>Theme Palette</span>
            <select id="prefThemeInput" class="auth-input">
              ${selectOptions(Object.entries(PREFERENCE_LABELS.theme_palette).map(([value, label]) => ({ value, label })), preferences.theme_palette)}
            </select>
          </label>
          <label class="field">
            <span>Background Style</span>
            <select id="prefBackgroundInput" class="auth-input">
              ${selectOptions(Object.entries(PREFERENCE_LABELS.background_style).map(([value, label]) => ({ value, label })), preferences.background_style)}
            </select>
          </label>
          <label class="field">
            <span>Avatar Style</span>
            <select id="prefAvatarInput" class="auth-input">
              ${selectOptions(Object.entries(PREFERENCE_LABELS.avatar_style).map(([value, label]) => ({ value, label })), preferences.avatar_style)}
            </select>
          </label>
          <label class="field">
            <span>Density</span>
            <select id="prefDensityInput" class="auth-input">
              ${selectOptions(Object.entries(PREFERENCE_LABELS.dashboard_density).map(([value, label]) => ({ value, label })), preferences.dashboard_density)}
            </select>
          </label>
          <label class="field">
            <span>Default Time Range</span>
            <select id="prefTimeRangeInput" class="auth-input">
              ${selectOptions(Object.entries(PREFERENCE_LABELS.default_time_range).map(([value, label]) => ({ value, label })), preferences.default_time_range)}
            </select>
          </label>
          <label class="field">
            <span>Landing Page</span>
            <select id="prefLandingInput" class="auth-input">
              ${selectOptions(landingOptions, preferences.landing_page)}
            </select>
          </label>
          <div class="form-actions full-span">
            <button class="btn btn-primary" id="preferencesSaveBtn">Save Preferences</button>
            <span class="muted" id="preferencesStatus">Suggested preferences: theme palette, background, avatar, density, default landing page, and default time range.</span>
          </div>
        </div>
      </article>
    </section>
    <article class="card">
      <div class="card-head"><h3>Farm Scope</h3></div>
      <div class="scope-list">${scopeItems || `<div class="empty">No farm scope available.</div>`}</div>
    </article>
  `;
}

function renderFarmsPage() {
  const cards = state.farms.map((farm) => `
    <article class="card farm-card">
      <div class="card-head">
        <div>
          <h3>${escapeHtml(farm.name)}</h3>
          <p class="muted">${escapeHtml(farm.organization)} | ${escapeHtml(farm.type)}</p>
        </div>
        <button class="btn farm-switch-btn" data-farm-id="${escapeHtml(farm.id)}">View Farm</button>
      </div>
      <div class="farm-card-body">
        <div class="detail-grid">
          <div class="detail-item"><span class="detail-label">Plots</span><strong>${escapeHtml((farm.plots || []).length)}</strong></div>
          <div class="detail-item"><span class="detail-label">Metrics</span><strong>${escapeHtml((farm.supported_metrics || []).length)}</strong></div>
          <div class="detail-item"><span class="detail-label">Modules</span><strong>${escapeHtml((farm.modules || []).length)}</strong></div>
        </div>
        <div class="tag-wrap">${tagList(farm.modules)}</div>
      </div>
    </article>
  `).join("");
  return `
    ${pageHeader("Farms", "Browse farms available to the current role and switch active context.", tagList([state.user.role_label]))}
    <section class="farm-grid">${cards || emptyState("No Farms", "This account does not have farm access.")}</section>
  `;
}

function renderPerformancePage() {
  const farm = currentFarm();
  const farmKpis = farm && farm.kpis ? farm.kpis : {};
  return `
    ${pageHeader("Performance Analytics", "Yield, water use, and operational cost comparisons.", tagList([farm ? farm.name : "No Farm"]))}
    ${summaryGrid([
      { label: "Yield", value: formatNumber(farmKpis.yield_tons, 1), unit: "tons", sub: "Current farm total" },
      { label: "Water Today", value: formatNumber(farmKpis.water_today_m3, 1), unit: "m3", sub: "Today usage" },
      { label: "Cost Today", value: formatNumber(farmKpis.cost_today_usd, 0), unit: "USD", sub: "Today spend" },
      { label: "Risk Score", value: String(farmKpis.risk_score || "--"), unit: "", sub: "Risk index" }
    ])}
    ${buildPortfolioSection() || emptyState("Single Farm Analytics", "Portfolio comparison appears when the role can see multiple farms.")}
  `;
}

function renderUsersPage() {
  const navItems = Array.isArray(state.user.navigation) ? state.user.navigation : [];
  return `
    ${pageHeader("Users & Permissions", "Role-aware navigation and access summary for the signed-in account.", tagList([state.user.role_label]))}
    <section class="two-col">
      <article class="card">
        <div class="card-head"><h3>Navigation Model</h3></div>
        <div class="scope-list">
          ${navItems.map((item) => `<div class="scope-item"><strong>${escapeHtml(item)}</strong><span class="muted">${escapeHtml(routeForLabel(item).href)}</span></div>`).join("")}
        </div>
      </article>
      <article class="card">
        <div class="card-head"><h3>Permission Set</h3></div>
        <div class="tag-wrap padded-tags">${tagList(state.user.permissions)}</div>
      </article>
    </section>
    <article class="card">
      <div class="card-head"><h3>Current Access Hierarchy</h3></div>
      <div class="hierarchy-card">
        <div class="hierarchy-item">User Account: <strong>${escapeHtml(state.user.display_name)}</strong></div>
        <div class="hierarchy-item">Role / Permission: <strong>${escapeHtml(state.user.role_label)}</strong></div>
        <div class="hierarchy-item">Farm Scope: <strong>${escapeHtml(state.farms.map((farm) => farm.name).join(", "))}</strong></div>
        <div class="hierarchy-item">Plot / Device / Data Scope: <strong>${escapeHtml(state.currentPlotId === "all" ? "Visible plots in current farm" : currentPlot() ? currentPlot().name : state.currentPlotId)}</strong></div>
      </div>
    </article>
  `;
}

function renderFieldsPage() {
  const cards = state.farms.map((farm) => `
    <article class="card">
      <div class="card-head"><h3>${escapeHtml(farm.name)}</h3></div>
      <div class="scope-list">
        ${(farm.plots || []).map((plot) => `
          <div class="scope-item">
            <strong>${escapeHtml(plot.name)}</strong>
            <span class="muted">${escapeHtml(plot.id)}</span>
          </div>
        `).join("") || `<div class="empty">No plot data.</div>`}
      </div>
    </article>
  `).join("");
  return `
    ${pageHeader("Assigned Fields", "Plots and zones visible to this account.", tagList([`${state.farms.length} farm(s)`]))}
    <section class="stack">${cards || emptyState("No Fields", "No assigned field scope was returned by the backend.")}</section>
  `;
}

function renderStoryPage() {
  const farm = currentFarm();
  if (!farm) {
    return emptyState("Farm Story Unavailable", "No active farm context was found.");
  }
  return `
    ${pageHeader("Farm Story", "Narrative overview for presentation or stakeholder updates.", tagList([farm.name, farm.type]))}
    <section class="two-col">
      <article class="card story-card">
        <div class="card-head"><h3>Identity</h3></div>
        <div class="stack-block">
          <p>${escapeHtml(farm.name)} is operated by ${escapeHtml(farm.organization)} and currently exposed through a ${escapeHtml(farm.type)} management profile.</p>
          <p>The visible dashboard scope includes ${escapeHtml((farm.plots || []).length)} plots and ${escapeHtml((farm.modules || []).length)} enabled modules.</p>
        </div>
      </article>
      <article class="card story-card">
        <div class="card-head"><h3>Operational Focus</h3></div>
        <div class="tag-wrap padded-tags">${tagList(farm.modules)}</div>
      </article>
    </section>
  `;
}

function renderSustainabilityPage() {
  const farm = currentFarm();
  const kpis = farm && farm.kpis ? farm.kpis : {};
  return `
    ${pageHeader("Sustainability Metrics", "Resource use and resilience indicators for the active farm.", tagList([farm ? farm.name : "No Farm"]))}
    ${summaryGrid([
      { label: "Water Today", value: formatNumber(kpis.water_today_m3, 1), unit: "m3", sub: "Daily resource use" },
      { label: "Yield", value: formatNumber(kpis.yield_tons, 1), unit: "tons", sub: "Farm output" },
      { label: "Alerts", value: String(kpis.active_alerts || 0), unit: "items", sub: "Operational stress signals" },
      { label: "Risk Score", value: String(kpis.risk_score || "--"), unit: "", sub: "Resilience indicator" }
    ])}
    <article class="card">
      <div class="card-head"><h3>Supported Measurements</h3></div>
      <div class="tag-wrap padded-tags">${tagList(farm ? farm.supported_metrics : [])}</div>
    </article>
  `;
}

function renderGalleryPage() {
  const farm = currentFarm();
  const plots = farm && Array.isArray(farm.plots) ? farm.plots : [];
  return `
    ${pageHeader("Crop Gallery", "Prototype gallery cards for plots and growing zones.", tagList([farm ? farm.name : "No Farm"]))}
    <section class="gallery-grid">
      ${plots.length ? plots.map((plot) => `
        <article class="card gallery-tile">
          <div class="gallery-art"></div>
          <div class="gallery-meta">
            <h3>${escapeHtml(plot.name)}</h3>
            <p class="muted">${escapeHtml(plot.id)}</p>
          </div>
        </article>
      `).join("") : `<article class="card gallery-tile"><div class="gallery-meta"><h3>No Gallery Items</h3><p class="muted">No plot cards are available.</p></div></article>`}
    </section>
  `;
}

const PAGE_RENDERERS = {
  overview: renderOverviewPage,
  farms: renderFarmsPage,
  monitoring: renderMonitoringPage,
  insights: renderInsightsPage,
  tasks: renderTasksPage,
  devices: renderDevicesPage,
  alerts: renderAlertsPage,
  settings: renderSettingsPage,
  performance: renderPerformancePage,
  users: renderUsersPage,
  fields: renderFieldsPage,
  story: renderStoryPage,
  sustainability: renderSustainabilityPage,
  gallery: renderGalleryPage
};

function buildTimedSeries(values, labels) {
  const sourceValues = Array.isArray(values) ? values : [];
  const sourceLabels = Array.isArray(labels) ? labels : [];
  return sourceValues.reduce((acc, value, index) => {
    const numericValue = Number(value);
    if (!Number.isFinite(numericValue)) {
      return acc;
    }
    acc.push({
      value: numericValue,
      time: sourceLabels[index] || ""
    });
    return acc;
  }, []);
}

function inferForecastTimes(historyTimes, forecastLength) {
  const sourceTimes = Array.isArray(historyTimes) ? historyTimes : [];
  const lastTime = sourceTimes.length ? new Date(sourceTimes[sourceTimes.length - 1]) : null;
  if (!lastTime || Number.isNaN(lastTime.getTime())) {
    return Array.from({ length: forecastLength }, (_, index) => `T+${index + 1}`);
  }
  return Array.from({ length: forecastLength }, (_, index) => {
    const next = new Date(lastTime.getTime() + (index + 1) * 60 * 60 * 1000);
    return next.toISOString();
  });
}

function scaleTimedSeries(points, size) {
  if (!points.length) {
    return [];
  }
  if (points.length === size) {
    return points.slice();
  }
  const result = [];
  for (let index = 0; index < size; index += 1) {
    const sourceIndex = Math.min(points.length - 1, Math.floor(index * points.length / size));
    result.push(points[sourceIndex]);
  }
  return result;
}

function formatChartAxisLabel(value) {
  if (!value) {
    return "--";
  }
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) {
    return String(value);
  }
  if (state.timeRange === "24h") {
    return parsed.toLocaleString([], { month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit" });
  }
  return parsed.toLocaleDateString([], { month: "numeric", day: "numeric" });
}

function xAxisTickIndexes(totalCount, historyCount) {
  if (totalCount <= 0) {
    return [];
  }
  const indexes = new Set([0, totalCount - 1]);
  if (historyCount > 0) {
    indexes.add(Math.max(0, historyCount - 1));
  }
  if (totalCount > 2) {
    indexes.add(Math.floor((totalCount - 1) / 2));
  }
  const sorted = Array.from(indexes)
    .filter((value) => value >= 0 && value < totalCount)
    .sort((a, b) => a - b);
  return sorted;
}

function chartSeries() {
  if (!state.weather) {
    return null;
  }
  const history = buildTimedSeries(state.weather.soil_history || [], state.weather.time_history || []);
  const forecastTimes = Array.isArray(state.weather.time_forecast) && state.weather.time_forecast.length
    ? state.weather.time_forecast
    : inferForecastTimes(state.weather.time_history || [], Array.isArray(state.weather.soil_forecast) ? state.weather.soil_forecast.length : 0);
  const forecast = buildTimedSeries(state.weather.soil_forecast || [], forecastTimes);
  if (state.timeRange === "24h") {
    return { label: "Last 24h", history: history, forecast: forecast };
  }
  if (state.timeRange === "7d") {
    return { label: "Last 7d", history: scaleTimedSeries(history, 7), forecast: scaleTimedSeries(forecast, 7) };
  }
  return { label: "Last 30d", history: scaleTimedSeries(history, 30), forecast: scaleTimedSeries(forecast, 30) };
}

function scaleSeries(values, size) {
  if (!values.length) {
    return [];
  }
  if (values.length === size) {
    return values.slice();
  }
  const result = [];
  for (let index = 0; index < size; index += 1) {
    const sourceIndex = Math.min(values.length - 1, Math.floor(index * values.length / size));
    result.push(Number(values[sourceIndex]));
  }
  return result;
}

function linePath(points) {
  if (!points.length) {
    return "";
  }
  return points.map((point, index) => `${index === 0 ? "M" : "L"} ${point.x} ${point.y}`).join(" ");
}

function renderSoilChart() {
  const canvas = element("soilChartCanvas");
  const label = element("chartRangeLabel");
  if (!canvas) {
    return;
  }
  const series = chartSeries();
  if (!series) {
    canvas.innerHTML = `<div class="chart-empty">Run \"Update Weather\" to render trend.</div>`;
    if (label) {
      label.textContent = "Last 24h";
    }
    return;
  }
  const allSeries = series.history.concat(series.forecast);
  const values = allSeries.map((point) => point.value);
  if (!values.length) {
    canvas.innerHTML = `<div class="chart-empty">No chart data in this scope.</div>`;
    if (label) {
      label.textContent = series.label;
    }
    return;
  }
  const width = 900;
  const height = 320;
  const paddingX = 42;
  const paddingTop = 20;
  const paddingBottom = 42;
  const innerW = width - paddingX * 2;
  const innerH = height - paddingTop - paddingBottom;
  const min = Math.max(0, Math.floor((Math.min.apply(null, values) - 5) / 5) * 5);
  const max = Math.min(100, Math.ceil((Math.max.apply(null, values) + 5) / 5) * 5);
  const safe = Math.max(1, max - min);
  const step = values.length > 1 ? innerW / (values.length - 1) : innerW;
  const points = values.map((value, index) => ({
    x: Number((paddingX + step * index).toFixed(1)),
    y: Number((paddingTop + innerH - ((value - min) / safe) * innerH).toFixed(1))
  }));
  const historyPoints = points.slice(0, series.history.length);
  const forecastPoints = points.slice(Math.max(0, series.history.length - 1));
  const guides = [30, 55].map((mark) => {
    const y = paddingTop + innerH - ((mark - min) / safe) * innerH;
    return `<line class="chart-guide" x1="${paddingX}" y1="${y}" x2="${width - paddingX}" y2="${y}" />`;
  }).join("");
  const yLabels = Array.from({ length: 5 }, (_, index) => {
    const ratio = index / 4;
    const y = paddingTop + innerH * ratio;
    const value = Math.round(max - safe * ratio);
    return `<text class="axis-label" x="${paddingX - 8}" y="${y + 4}" text-anchor="end">${value}%</text>`;
  }).join("");
  const tickIndexes = xAxisTickIndexes(points.length, series.history.length);
  const xLabels = tickIndexes.map((index) => `
    <text class="axis-label x-axis-label" x="${points[index].x}" y="${height - 10}" text-anchor="middle">
      ${escapeHtml(formatChartAxisLabel(allSeries[index].time))}
    </text>
  `).join("");
  const boundary = series.history.length && series.forecast.length
    ? `
      <line class="chart-boundary" x1="${historyPoints[historyPoints.length - 1].x}" y1="${paddingTop}" x2="${historyPoints[historyPoints.length - 1].x}" y2="${paddingTop + innerH}" />
      <text class="axis-label x-axis-label" x="${Math.min(width - paddingX, historyPoints[historyPoints.length - 1].x + 10)}" y="${paddingTop + 12}" text-anchor="start">Now</text>
    `
    : "";
  canvas.innerHTML = `
    <svg viewBox="0 0 ${width} ${height}" preserveAspectRatio="none">
      <rect class="chart-bg" x="${paddingX}" y="${paddingTop}" width="${innerW}" height="${innerH}"></rect>
      ${guides}
      ${yLabels}
      ${boundary}
      <path class="chart-line history" d="${linePath(historyPoints)}"></path>
      <path class="chart-line forecast" d="${linePath(forecastPoints)}"></path>
      <circle class="chart-point" cx="${points[points.length - 1].x}" cy="${points[points.length - 1].y}" r="4"></circle>
      ${xLabels}
    </svg>
  `;
  if (label) {
    label.textContent = series.label;
  }
}

function applyCoordsToInputs() {
  const coords = getSelectedCoords() || loadStoredCoords();
  if (!coords) {
    return;
  }
  const latInput = element("latInput");
  const lonInput = element("lonInput");
  if (latInput) {
    latInput.value = Number(coords.latitude).toFixed(4);
  }
  if (lonInput) {
    lonInput.value = Number(coords.longitude).toFixed(4);
  }
  localStorage.setItem(LOCATION_STORAGE_KEY, JSON.stringify(coords));
  setStatus("Using selected farm/plot coordinates.");
}

async function updateWeather() {
  const latInput = element("latInput");
  const lonInput = element("lonInput");
  const latitude = latInput ? parseFloat(latInput.value) : null;
  const longitude = lonInput ? parseFloat(lonInput.value) : null;
  if (!state.currentFarmId && (!Number.isFinite(latitude) || !Number.isFinite(longitude))) {
    setStatus("Create or select a farm before requesting weather.");
    return;
  }
  setStatus("Fetching weather and LSTM prediction...");
  try {
    const data = await fetchJson(`${API_BASE}/fetch_weather`, {
      method: "POST",
      headers: authHeaders(true),
      body: JSON.stringify({
        latitude: Number.isFinite(latitude) ? latitude : null,
        longitude: Number.isFinite(longitude) ? longitude : null,
        forecast_hours: 48,
        farm_id: state.currentFarmId,
        plot_id: state.currentPlotId
      })
    });
    state.weather = data;
    state.selectedCommandDeviceId = data && data.automation_plan && data.automation_plan.device_id
      ? data.automation_plan.device_id
      : state.selectedCommandDeviceId;
    saveStoredWeather(data);
    renderChrome();
    renderCurrentPage();
    if (data.data_source === "cache") {
      setStatus(`Weather API unavailable. Loaded cached weather for ${state.currentFarmId} (${data.forecast_hours}h forecast).`);
    } else {
      setStatus(`Weather updated for ${state.currentFarmId} (${data.forecast_hours}h forecast).`);
    }
  } catch (error) {
    setStatus(`Failed to update weather: ${error.message}`);
  }
}

async function loadFarmData() {
  if (!state.currentFarmId) {
    return;
  }
  const data = await fetchJson(
    `${API_BASE}/dashboard/farm/${encodeURIComponent(state.currentFarmId)}?plot_id=${encodeURIComponent(state.currentPlotId)}`,
    { headers: authHeaders(false) }
  );
  state.farmDetail = data;
}

function attachWeatherEvents() {
  const useFarmButton = element("btnUseFarmCoords");
  const useGeoButton = element("btnUseGeo");
  const updateButton = element("btnUpdateWeather");
  const refreshPredictionButton = element("btnRefreshPrediction");
  if (useFarmButton) {
    useFarmButton.addEventListener("click", applyCoordsToInputs);
  }
  if (useGeoButton) {
    useGeoButton.addEventListener("click", () => {
      if (!navigator.geolocation) {
        setStatus("Geolocation is not supported in this browser.");
        return;
      }
      setStatus("Locating...");
      navigator.geolocation.getCurrentPosition(
        (position) => {
          const latitude = position.coords.latitude;
          const longitude = position.coords.longitude;
          if (element("latInput")) {
            element("latInput").value = latitude.toFixed(4);
          }
          if (element("lonInput")) {
            element("lonInput").value = longitude.toFixed(4);
          }
          localStorage.setItem(LOCATION_STORAGE_KEY, JSON.stringify({ latitude: latitude, longitude: longitude }));
          setStatus("Using current geolocation.");
        },
        () => setStatus("Failed to retrieve geolocation.")
      );
    });
  }
  if (updateButton) {
    updateButton.addEventListener("click", updateWeather);
  }
  if (refreshPredictionButton) {
    refreshPredictionButton.addEventListener("click", updateWeather);
  }
}

async function issueRecommendedCommand() {
  const plan = currentAutomationPlan();
  const deviceId = resolveSelectedCommandDeviceId();
  const payload = buildCommandPayload(plan, deviceId);
  if (!payload) {
    setStatus("No valid device command can be issued in the current scope.");
    return;
  }

  state.commandBusy = true;
  renderCurrentPage();
  setStatus("Queueing command for the selected device...");

  try {
    const result = await fetchJson(`${API_BASE}/iot/commands`, {
      method: "POST",
      headers: authHeaders(true),
      body: JSON.stringify(payload)
    });
    await loadFarmData();
    setStatus(`Command queued: ${result.command.cmd} for ${result.device.name}. Job ${result.command.job_id}.`);
  } catch (error) {
    setStatus(`Failed to queue command: ${error.message}`);
  } finally {
    state.commandBusy = false;
    renderChrome();
    renderCurrentPage();
  }
}

function attachAutomationEvents() {
  const commandDeviceSelect = element("commandDeviceSelect");
  const issueButton = element("btnIssueCommand");

  if (commandDeviceSelect) {
    commandDeviceSelect.addEventListener("change", (event) => {
      state.selectedCommandDeviceId = event.target.value || null;
      renderCurrentPage();
    });
  }

  if (issueButton) {
    issueButton.addEventListener("click", issueRecommendedCommand);
  }
}

function attachRangeEvents() {
  document.querySelectorAll(".range-btn").forEach((button) => {
    button.addEventListener("click", () => {
      state.timeRange = button.dataset.range || "24h";
      saveStoredContext();
      const timeRange = element("timeRange");
      if (timeRange) {
        timeRange.value = state.timeRange;
      }
      renderCurrentPage();
    });
  });
}

function attachFarmPageEvents() {
  document.querySelectorAll(".farm-switch-btn").forEach((button) => {
    button.addEventListener("click", async () => {
      state.currentFarmId = button.dataset.farmId;
      state.currentPlotId = "all";
      saveStoredContext();
      renderSelectors();
      syncWeatherForContext();
      await loadFarmData();
      renderChrome();
      window.location = ROUTES.overview.href;
    });
  });
}

async function handleCreateFarm() {
  const name = element("farmNameInput") ? element("farmNameInput").value.trim() : "";
  const farmType = element("farmTypeInput") ? element("farmTypeInput").value : "Open Field";
  const organization = element("farmOrgInput") ? element("farmOrgInput").value.trim() : "";
  const latitude = element("farmLatitudeInput") ? parseFloat(element("farmLatitudeInput").value) : Number.NaN;
  const longitude = element("farmLongitudeInput") ? parseFloat(element("farmLongitudeInput").value) : Number.NaN;
  const setAsDefault = element("farmDefaultInput") ? element("farmDefaultInput").checked : true;

  if (!name || !Number.isFinite(latitude) || !Number.isFinite(longitude)) {
    setText("farmSetupStatus", "Enter farm name and valid coordinates.");
    return;
  }

  setText("farmSetupStatus", "Creating farm and saving location...");
  try {
    const data = await fetchJson(`${API_BASE}/farms`, {
      method: "POST",
      headers: authHeaders(true),
      body: JSON.stringify({
        name: name,
        farm_type: farmType,
        organization: organization || null,
        latitude: latitude,
        longitude: longitude,
        set_as_default: setAsDefault,
      }),
    });

    state.user = data.user;
    state.farms = Array.isArray(data.user.farm_scope) ? data.user.farm_scope : [];
    state.farmsById = Object.fromEntries(state.farms.map((farm) => [farm.id, farm]));
    state.currentFarmId = data.user.default_farm_id || data.farm.id;
    state.currentPlotId = "all";
    saveStoredContext();
    syncWeatherForContext();
    await loadFarmData();
    applyPreferences();
    renderProfile();
    renderNavigation();
    renderSelectors();
    renderChrome();
    renderCurrentPage();
    setText("farmSetupStatus", `Farm created: ${data.farm.name}.`);
  } catch (error) {
    setText("farmSetupStatus", `Failed to create farm: ${error.message}`);
  }
}

async function handleSavePreferences() {
  const payload = {
    theme_palette: element("prefThemeInput") ? element("prefThemeInput").value : "meadow",
    background_style: element("prefBackgroundInput") ? element("prefBackgroundInput").value : "mist",
    avatar_style: element("prefAvatarInput") ? element("prefAvatarInput").value : "initials",
    dashboard_density: element("prefDensityInput") ? element("prefDensityInput").value : "comfortable",
    default_time_range: element("prefTimeRangeInput") ? element("prefTimeRangeInput").value : "24h",
    landing_page: element("prefLandingInput") ? element("prefLandingInput").value : "overview",
  };

  setText("preferencesStatus", "Saving preferences...");
  try {
    const profile = await fetchJson(`${API_BASE}/preferences`, {
      method: "PATCH",
      headers: authHeaders(true),
      body: JSON.stringify(payload),
    });
    state.user = profile;
    if (!loadStoredContext().timeRange) {
      state.timeRange = state.user.preferences.default_time_range || state.timeRange;
    }
    applyPreferences();
    renderProfile();
    renderNavigation();
    renderSelectors();
    renderChrome();
    renderCurrentPage();
    setText("preferencesStatus", "Preferences saved and applied.");
  } catch (error) {
    setText("preferencesStatus", `Failed to save preferences: ${error.message}`);
  }
}

function attachSettingsEvents() {
  const createButton = element("farmCreateBtn");
  const geoButton = element("farmUseGeoBtn");
  const saveButton = element("preferencesSaveBtn");

  if (geoButton) {
    geoButton.addEventListener("click", () => {
      if (!navigator.geolocation) {
        setText("farmSetupStatus", "Geolocation is not supported in this browser.");
        return;
      }
      setText("farmSetupStatus", "Locating...");
      navigator.geolocation.getCurrentPosition(
        (position) => {
          if (element("farmLatitudeInput")) {
            element("farmLatitudeInput").value = position.coords.latitude.toFixed(4);
          }
          if (element("farmLongitudeInput")) {
            element("farmLongitudeInput").value = position.coords.longitude.toFixed(4);
          }
          setText("farmSetupStatus", "Current location captured for farm setup.");
        },
        () => setText("farmSetupStatus", "Failed to retrieve geolocation.")
      );
    });
  }

  if (createButton) {
    createButton.addEventListener("click", handleCreateFarm);
  }

  if (saveButton) {
    saveButton.addEventListener("click", handleSavePreferences);
  }
}

function renderCurrentPage() {
  const root = element("pageRoot");
  if (!root) {
    return;
  }
  const renderer = PAGE_RENDERERS[PAGE_KEY] || renderOverviewPage;
  root.innerHTML = renderer();
  attachWeatherEvents();
  attachAutomationEvents();
  attachRangeEvents();
  attachFarmPageEvents();
  attachSettingsEvents();
  applyCoordsToInputs();
  renderSoilChart();
}

async function handleContextChange(resetPlot) {
  if (resetPlot) {
    state.currentPlotId = "all";
  }
  state.selectedCommandDeviceId = null;
  saveStoredContext();
  syncWeatherForContext();
  renderSelectors();
  await loadFarmData();
  renderChrome();
  renderCurrentPage();
}

function attachGlobalEvents() {
  element("logoutBtn").addEventListener("click", logout);
  element("farmSelector").addEventListener("change", async (event) => {
    state.currentFarmId = event.target.value;
    await handleContextChange(true);
  });
  element("plotSelector").addEventListener("change", async (event) => {
    state.currentPlotId = event.target.value;
    await handleContextChange(false);
  });
  element("timeRange").addEventListener("change", (event) => {
    state.timeRange = event.target.value;
    saveStoredContext();
    renderCurrentPage();
  });
}

function resolveInitialContext() {
  const stored = loadStoredContext();
  state.timeRange = stored.timeRange || (state.user && state.user.preferences ? state.user.preferences.default_time_range : "24h") || "24h";
  const allowedFarmIds = state.farms.map((farm) => farm.id);
  const defaultFarmId = state.user.default_farm_id || allowedFarmIds[0] || null;
  state.currentFarmId = allowedFarmIds.includes(stored.farmId) ? stored.farmId : defaultFarmId;
  const farm = state.farmsById[state.currentFarmId];
  const plotIds = farm && Array.isArray(farm.plots) ? farm.plots.map((plot) => plot.id) : [];
  state.currentPlotId = stored.plotId === "all" || plotIds.includes(stored.plotId)
    ? (stored.plotId || state.user.default_plot_id || "all")
    : "all";
  syncWeatherForContext();
}

function assertPageAccess() {
  const allowedKeys = new Set((state.user.navigation || []).map((label) => routeForLabel(label).key));
  if (!allowedKeys.has(PAGE_KEY)) {
    const firstLabel = state.user.navigation && state.user.navigation.length ? state.user.navigation[0] : "Overview";
    window.location = routeForLabel(firstLabel).href;
    return false;
  }
  return true;
}

async function bootstrap() {
  if (!ensureAuth()) {
    return;
  }
  try {
    const data = await fetchJson(`${API_BASE}/dashboard/bootstrap`, { headers: authHeaders(false) });
    state.user = data.user;
    state.portfolio = data.portfolio;
    state.farms = Array.isArray(state.user.farm_scope) ? state.user.farm_scope : [];
    state.farmsById = Object.fromEntries(state.farms.map((farm) => [farm.id, farm]));
    resolveInitialContext();
    if (!assertPageAccess()) {
      return;
    }
    await loadFarmData();
    applyPreferences();
    renderProfile();
    renderNavigation();
    renderSelectors();
    renderChrome();
    renderCurrentPage();
    startLiveRefresh();
  } catch (error) {
    if (error && error.status === 401) {
      localStorage.removeItem("token");
      window.location = "login.html?reason=expired";
      return;
    }
    window.location = "login.html?reason=backend";
  }
}

function init() {
  updateClock();
  window.setInterval(updateClock, 10000);
  attachGlobalEvents();
  bootstrap();
}

let liveRefreshHandle = null;

function startLiveRefresh() {
  if (liveRefreshHandle || PAGE_KEY !== "devices") {
    return;
  }

  liveRefreshHandle = window.setInterval(async () => {
    if (!state.currentFarmId) {
      return;
    }
    try {
      await loadFarmData();
      renderChrome();
      renderCurrentPage();
    } catch (_) {}
  }, 5000);
}

window.addEventListener("load", init);
