/**
 * Helpers shared by the study pages.
 *
 * A participant's progress lives in sessionStorage, so it lasts as long as the tab.
 */

const MODEL_YEAR = 0; // attribute id
const MAX_DECIMALS = 3;
const REDIRECT_DELAY = 1000; // ms to read the confirmation after a form is saved

export const byId = (id) => document.getElementById(id);

export function sessionId() {
  let id = sessionStorage.getItem("sessionId");
  if (!id) {
    id = Date.now().toString(36) + Math.random().toString(36).slice(2);
    sessionStorage.setItem("sessionId", id);
  }
  return id;
}

/** A value from sessionStorage that was stored as JSON, or null. */
export function recall(key) {
  try {
    return JSON.parse(sessionStorage.getItem(key));
  } catch {
    return null;
  }
}

/** POST JSON and return the server's JSON reply, whether it accepted the request or not. */
export async function post(url, body = {}) {
  const response = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ...body, session_id: sessionId() }),
  });
  return response.json();
}

/** Attribute id to display name. */
export async function loadAttributeNames() {
  try {
    return await (await fetch("/map.json")).json();
  } catch (error) {
    console.error("Error loading attribute names:", error);
    return Object.fromEntries(Array.from({ length: 57 }, (_, id) => [id, `Dimension ${id}`]));
  }
}

/** The values of one attribute for several cars, all with the same number of decimals. */
export function formatValues(attribute, values) {
  if (attribute === MODEL_YEAR) return values.map((value) => String(Math.round(value)));
  const decimals = values.map((value) => {
    const [, fraction = ""] = String(Number(value.toFixed(MAX_DECIMALS))).split(".");
    return fraction.length;
  });
  const digits = Math.max(...decimals);
  const format = { minimumFractionDigits: digits, maximumFractionDigits: digits };
  return values.map((value) => value.toLocaleString("en-US", format));
}

/** A new element. Names with a dash, like "aria-label", are attributes, the rest properties. */
export function element(tag, properties = {}, ...children) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(properties)) {
    if (name.includes("-")) node.setAttribute(name, value);
    else node[name] = value;
  }
  node.append(...children);
  return node;
}

/**
 * Recommended cars as a table: one row per attribute, one column per car.
 *
 * cars: [{ id, dimensions: [{ dimension, value }] }]
 * groups: [{ title, attributes }]. Attributes without a group follow under "Other attributes".
 */
export function carTable(cars, names, groups = []) {
  const grouped = new Set(groups.flatMap((group) => group.attributes));
  const rest = cars[0].dimensions.map((d) => d.dimension).filter((id) => !grouped.has(id));
  const sections = [...groups, { title: groups.length ? "Other attributes" : "", attributes: rest }];
  const values = cars.map((car) => new Map(car.dimensions.map((d) => [d.dimension, d.value])));

  const head = element("tr", {}, element("th", { scope: "col", textContent: "Attribute" }));
  head.append(
    ...cars.map((car) => element("th", { scope: "col", textContent: `Option ${car.id}` })),
  );

  const bodies = sections
    .filter((section) => section.attributes.length)
    .map(({ title, attributes }) => {
      const body = element("tbody");
      if (title) {
        const heading = element("th", { scope: "rowgroup", textContent: title });
        body.append(
          element("tr", { className: "group" }, heading, element("td", { colSpan: cars.length })),
        );
      }
      for (const id of attributes) {
        const row = values.map((car) => car.get(id));
        const cells = formatValues(id, row).map((text) => element("td", { textContent: text }));
        body.append(
          element("tr", {}, element("th", { scope: "row", textContent: names[id] }), ...cells),
        );
      }
      return body;
    });

  const table = element("table", { className: "cars" }, element("thead", {}, head), ...bodies);
  const frame = element("div", { className: "cars-frame", tabIndex: 0 }, table);
  const hint = element("p", { className: "scroll-hint" });
  new ResizeObserver(() => {
    const directions = [];
    if (frame.scrollHeight > frame.clientHeight) {
      directions.push(`down to see all ${cars[0].dimensions.length} attributes`);
    }
    if (frame.scrollWidth > frame.clientWidth) {
      directions.push(`sideways to see all ${cars.length} options`);
    }
    hint.textContent = directions.length ? `Scroll ${directions.join(" and ")}.` : "";
  }).observe(frame);
  const className = cars.length === 1 ? "cars-box one-car" : "cars-box";
  return element("div", { className }, frame, hint);
}

/** The 1 to 10 rating picked for a question, or null. */
export function rating(name) {
  const picked = document.querySelector(`input[name="${name}"]:checked`);
  return picked && Number(picked.value);
}

export function showError(text) {
  byId("errorMessage").textContent = text;
  byId("errorMessage").hidden = !text;
}

/** Save a form, confirm it, and continue. If that fails, the participant can try again. */
export async function submitForm({ url, body, doneKey, confirmation, failure, next }) {
  const button = byId("submitButton");
  const label = button.textContent;
  showError("");
  button.disabled = true;
  button.textContent = "Submitting...";
  try {
    const reply = await post(url, { ...body, timestamp: new Date().toISOString() });
    if (!reply.success) throw new Error(reply.error);
  } catch (error) {
    console.error(`${url} failed:`, error);
    showError(failure);
    button.disabled = false;
    button.textContent = label;
    return;
  }
  sessionStorage.setItem(doneKey, "true");
  byId("successMessage").textContent = confirmation;
  byId("successMessage").hidden = false;
  setTimeout(() => location.assign(next), REDIRECT_DELAY);
}
