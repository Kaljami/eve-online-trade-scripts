"use strict";

const byId = (id) => document.getElementById(id);
// The app can be mounted under a prefix such as /hauling, so API URLs come from the page.
const apiRoot = document.body.dataset.apiRoot;
const form = byId("scan");
const mode = byId("mode");
const statusMessage = byId("status");
const scanProgress = byId("scan-progress");
const regionList = byId("region-list");
const regionSearch = byId("region-search");
const selectAll = byId("select-all-regions");
const destination = byId("destination");
const submit = byId("submit");
const results = byId("results");
const cargo = byId("cargo");
const minProfit = byId("min-profit");
const sort = byId("sort");
const fmt = new Intl.NumberFormat(undefined, { maximumFractionDigits: 2 });
const quantityFmt = new Intl.NumberFormat(undefined, { maximumFractionDigits: 8 });
const compactFmt = new Intl.NumberFormat(undefined, { notation: "compact", maximumFractionDigits: 2 });
const PAGE_SIZE = 50;
let data = [];
let page = 0;
const storageKey = "eve-market-hauling-settings";
const settingIds = ["item", "margin", "density", "days", "cargo", "min-profit", "sort"];
const saved = readSettings();
const fees = { buy: "2.25", sell: "5.75" };
const groups = [];
let regionBoxes = [];
let regionsLoaded = false;

for (const id of settingIds) {
  if (typeof saved[id] === "string") byId(id).value = saved[id];
}
for (const method of Object.keys(fees)) {
  if (typeof saved.fees?.[method] === "string") fees[method] = saved.fees[method];
}
if (saved.mode === "buy" || saved.mode === "sell") mode.value = saved.mode;
const savedHub = Array.from(destination.options).find((option) =>
  Number(option.value) === saved.destinationSystem || Number(option.dataset.region) === saved.destination
);
if (savedHub) destination.value = savedHub.value;
let previousMode = mode.value;
updateMode();

function readSettings() {
  try {
    const saved = JSON.parse(localStorage.getItem(storageKey));
    return saved && typeof saved === "object" ? saved : {};
  } catch (error) {
    storageWarning(error);
    return {};
  }
}

function storageWarning(error) {
  console.warn("Could not access saved hauling settings:", error);
  byId("settings-warning").hidden = false;
}

function saveSettings() {
  const settings = Object.fromEntries(settingIds.map((id) => [id, byId(id).value]));
  Object.assign(settings, {
    mode: mode.value,
    fees: { ...fees, [mode.value]: byId("fees").value },
    regions: regionsLoaded ? selectedRegions() : saved.regions,
    destinationSystem: Number(destination.value),
  });
  try {
    localStorage.setItem(storageKey, JSON.stringify(settings));
  } catch (error) {
    storageWarning(error);
  }
}

async function json(url, options) {
  const response = await fetch(url, options);
  if (!response.ok) {
    const body = response.headers.get("content-type")?.includes("application/json") ? await response.json() : {};
    throw new Error(body.error || `Request failed (${response.status}).`);
  }
  return response.json();
}

async function scanWithProgress(request) {
  const response = await fetch(`${apiRoot}/hauls/stream`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(request),
  });
  if (!response.ok) throw new Error(`Request failed (${response.status}).`);
  if (!response.body) throw new Error("The browser cannot read scan progress.");
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  try {
    while (true) {
      const { value, done } = await reader.read();
      buffer += decoder.decode(value, { stream: !done });
      const lines = buffer.split("\n");
      buffer = lines.pop();
      for (const line of lines) {
        if (!line) continue;
        const event = JSON.parse(line);
        if (event.type === "error") throw new Error(event.error);
        if (event.type === "result") return event;
        if (event.type === "progress") {
          statusMessage.textContent = event.message;
          if (event.total > 0 && event.completed !== null) {
            scanProgress.value = Math.max(0, Math.min(1, event.completed / event.total));
          } else {
            scanProgress.removeAttribute("value");
          }
        }
      }
      if (done) throw new Error("The scan ended before returning results.");
    }
  } finally {
    await reader.cancel();
  }
}

function selectedRegions() {
  return regionBoxes.filter((box) => box.checked).map((box) => Number(box.value));
}

function updateBulkChoice(toggle, boxes) {
  const count = boxes.filter((box) => box.checked).length;
  toggle.checked = count > 0 && count === boxes.length;
  toggle.indeterminate = count > 0 && count < boxes.length;
}

function selectRegions(toggle, boxes) {
  for (const box of boxes) box.checked = toggle.checked;
  updateRegionCount();
  saveSettings();
}

function updateRegionCount() {
  if (!regionsLoaded) return;
  const count = selectedRegions().length;
  const listing = mode.value === "sell";
  byId("region-count").textContent = `${count} selected · choose at least ${listing ? "one source region" : "two regions"}`;
  updateBulkChoice(selectAll, regionBoxes);
  for (const { toggle, boxes } of groups) updateBulkChoice(toggle, boxes);
  submit.disabled = count < (listing ? 1 : 2) ||
    (listing && !destination.value) || form.getAttribute("aria-busy") === "true";
}

function updateRegionSearch() {
  const search = regionSearch.value.trim().toLowerCase();
  for (const { fieldset, boxes } of groups) {
    for (const box of boxes) box.parentElement.hidden = !box.parentElement.dataset.name.includes(search);
    fieldset.hidden = boxes.every((box) => box.parentElement.hidden);
  }
}

async function loadRegions() {
  try {
    const regions = await json(`${apiRoot}/regions`);
    const defaults = Array.isArray(saved.regions) ? saved.regions : [10000002, 10000043];
    for (const [key, title] of [["empire", "Empire regions"], ["null-sec", "Null-sec regions"], ["special", "Special regions"]]) {
      const fieldset = document.createElement("fieldset");
      fieldset.className = "regions";
      const legend = document.createElement("legend");
      legend.textContent = title;
      const bulkLabel = document.createElement("label");
      bulkLabel.className = "bulk-choice";
      const toggle = document.createElement("input");
      toggle.type = "checkbox";
      bulkLabel.append(toggle, `Select all ${title.toLowerCase()}`);
      const options = document.createElement("div");
      options.className = "region-options";
      const boxes = regions.filter((region) => region.group === key).map(({ id, name }) => {
        const label = document.createElement("label");
        label.dataset.name = name.toLowerCase();
        const checkbox = document.createElement("input");
        checkbox.type = "checkbox";
        checkbox.value = id;
        checkbox.checked = defaults.includes(id);
        checkbox.addEventListener("change", () => { updateRegionCount(); saveSettings(); });
        label.append(checkbox, name);
        options.append(label);
        return checkbox;
      });
      if (!boxes.length) continue;
      toggle.addEventListener("change", () => selectRegions(toggle, boxes));
      fieldset.append(legend, bulkLabel, options);
      regionList.append(fieldset);
      groups.push({ fieldset, toggle, boxes });
    }
    regionBoxes = groups.flatMap(({ boxes }) => boxes);
    regionsLoaded = true;
    selectAll.disabled = !regionBoxes.length;
    updateRegionSearch();
    updateMode();
  } catch (error) {
    byId("region-count").textContent = "Regions unavailable";
    statusMessage.textContent = `Could not load regions: ${error.message} Reload to retry.`;
  }
}

selectAll.addEventListener("change", () => selectRegions(selectAll, regionBoxes));
regionSearch.addEventListener("input", updateRegionSearch);
for (const id of [...settingIds, "fees", "destination"]) byId(id).addEventListener("change", saveSettings);

mode.addEventListener("change", () => {
  fees[previousMode] = byId("fees").value;
  previousMode = mode.value;
  updateMode();
  saveSettings();
});

function updateMode() {
  byId("fees").value = fees[mode.value];
  const listing = mode.value === "sell";
  byId("destination-setting").hidden = !listing;
  destination.disabled = !listing || !regionsLoaded;
  byId("history-setting").hidden = !listing;
  byId("days").disabled = !listing;
  byId("method-note").textContent = listing
    ? "Sells at the hub's main trade station, priced at the lowest competing ask anywhere in the hub system and capped by average daily volume across its region."
    : "Uses buy orders posted at the destination station, not orders posted elsewhere with a wider range.";
  updateRegionCount();
}

function render() {
  const filtersValid = cargo.validity.valid && minProfit.validity.valid;
  for (const input of [cargo, minProfit]) input.setAttribute("aria-invalid", String(!input.validity.valid));
  const limit = cargo.value === "" ? Infinity : cargo.valueAsNumber;
  const profitFloor = minProfit.value === "" ? 0 : minProfit.valueAsNumber;
  const order = sort.value;
  const rows = filtersValid
    ? data.filter((row) => row.cargo <= limit && row.profit >= profitFloor).sort((a, b) => b[order] - a[order])
    : [];
  const pages = Math.ceil(rows.length / PAGE_SIZE);
  page = Math.max(0, Math.min(page, pages - 1));
  const fragment = document.createDocumentFragment();
  for (const row of rows.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE)) {
    const tr = document.createElement("tr");
    const text = [
      [row.item, `${quantityFmt.format(row.unit_volume)} m³/unit`],
      [row.source, row.source_region, row.source_security],
      [row.destination, row.destination_region, row.destination_security],
    ];
    for (const [main, sub, security] of text) {
      const cell = tr.insertCell();
      const small = document.createElement("small");
      small.textContent = sub;
      if (security) {
        const badge = document.createElement("span");
        badge.classList.add("security", `security-${security.category}`);
        badge.textContent = `${security.value} ${security.category}-sec`;
        small.append(" · ", badge);
      }
      cell.append(document.createTextNode(main), small);
    }
    const jumps = tr.insertCell();
    jumps.textContent = row.jumps == null ? "—" : fmt.format(row.jumps);
    const difference = row.price_difference_14d;
    const boundedDifference = difference === null ? null : Math.max(-100, Math.min(100, difference));
    const sign = boundedDifference > 0 ? "+" : "";
    const comparison = difference === null ? "—"
      : `${difference > 100 ? "≥" : difference < -100 ? "≤" : ""}${sign}${fmt.format(boundedDifference)}%`;
    const numbers = [
      [row.units], [row.demand], [row.cargo, null, false, quantityFmt],
      [row.cost, `${fmt.format(row.cost / row.units)} each`],
      [row.gross_revenue, `${fmt.format(row.gross_revenue / row.units)} each`],
      [comparison],
      [row.profit, `${fmt.format(row.profit / row.units)} each`, true],
      [row.highest_buy],
      [`${fmt.format(100 * row.margin)}%`], [row.profit_density], [row.score],
    ];
    numbers.forEach(([value, perUnit, profit, exactFmt = fmt], index) => {
      const cell = tr.insertCell();
      if (value === null) {
        cell.textContent = "—";
      } else if (typeof value === "number" && Math.abs(value) >= 1e6) {
        cell.textContent = compactFmt.format(value);
        cell.title = exactFmt.format(value);
      } else {
        cell.textContent = typeof value === "number" ? exactFmt.format(value) : value;
      }
      if (perUnit) {
        const small = document.createElement("small");
        small.textContent = perUnit;
        cell.append(small);
      }
      if (index === 5 && difference !== null && Math.abs(difference) > 100) {
        cell.title = `Actual difference: ${difference > 0 ? "+" : ""}${fmt.format(difference)}%`;
      }
      if (profit) cell.className = "profit";
    });
    fragment.append(tr);
  }
  byId("rows").replaceChildren(fragment);
  byId("result-count").textContent = `${fmt.format(rows.length)} of ${fmt.format(data.length)} opportunities`;
  byId("empty").hidden = rows.length > 0;
  byId("empty").textContent = filtersValid
    ? "No hauls match the current filters."
    : "Enter a non-negative number for each results filter, or leave it blank.";
  byId("pagination").hidden = pages <= 1;
  byId("page").textContent = `Page ${page + 1} of ${pages}`;
  byId("previous").disabled = page === 0;
  byId("next").disabled = page + 1 >= pages;
}

for (const input of [cargo, minProfit, sort]) input.addEventListener("input", () => { page = 0; render(); });
byId("previous").addEventListener("click", () => { page--; render(); });
byId("next").addEventListener("click", () => { page++; render(); });

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (submit.disabled) return;
  const request = {
    regions: selectedRegions(),
    mode: mode.value,
    item: byId("item").value,
    "Minimum margin": byId("margin").valueAsNumber,
    "Minimum ISK/m3": byId("density").valueAsNumber,
    "Resale costs": byId("fees").valueAsNumber,
    "History days": requestDays(),
  };
  if (mode.value === "sell") request.destination_system = Number(destination.value);
  saveSettings();
  form.setAttribute("aria-busy", "true");
  updateRegionCount();
  results.hidden = true;
  scanProgress.hidden = false;
  scanProgress.removeAttribute("value");
  statusMessage.textContent = "Starting scan. Broad scans may take several minutes.";
  try {
    const scan = await scanWithProgress(request);
    data = scan.results;
    const navigationWarning = byId("navigation-warning");
    navigationWarning.textContent = scan.navigation_warning || "";
    navigationWarning.hidden = !scan.navigation_warning;
    byId("demand-header").textContent = request.mode === "sell" ? "Regional units/day" : "Posted buy units";
    byId("sell-price-header").textContent = request.mode === "sell" ? "Gross sale at lowest ask (ISK)" : "Gross sale from buy orders (ISK)";
    statusMessage.textContent = data.length ? "Scan complete." : "No profitable hauls found for this scan.";
    scanProgress.value = 1;
    page = 0;
    render();
    results.hidden = false;
  } catch (error) {
    statusMessage.textContent = `Scan failed: ${error.message}`;
    scanProgress.hidden = true;
  } finally {
    form.setAttribute("aria-busy", "false");
    updateRegionCount();
  }
});

function requestDays() {
  const days = byId("days");
  return days.disabled ? 14 : days.valueAsNumber;
}

loadRegions();
