/**
 * The question loop of Part I and Part II.
 *
 * An engine prints questions and waits for answers. This page follows its transcript, shows the
 * current question, sends the answer back, and finally shows the recommended cars.
 */

import {
  byId,
  carTable,
  element,
  formatValues,
  loadAttributeNames,
  post,
  recall,
} from "./study.js";

const QUESTION = "Please choose the option you favor more:";
const RESULT = "=== FINAL RECOMMENDATION ===";
const SKIP = 0;
const STOP = -99;

const DOUBLE_CLICK = 400; // ms after a new question in which a click still belongs to the last one
const HEARTBEAT = 30_000; // ms between signs of life while the participant is thinking
const RETRY = 1000; // ms before trying again when the server cannot be reached
const SECTIONS = ["loadingSection", "questionSection", "finalRecommendations", "startSection"];

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

/** The latest question and the recommended cars in an engine's transcript. */
export function readTranscript(lines) {
  const asked = lines.flatMap((line, index) => (line.includes(QUESTION) ? [index] : []));

  // A question is a small text table: attribute ids first, then one row per car.
  const [attributes, ...options] = lines
    .slice(asked.at(-1) ?? lines.length)
    .filter((line) => line.startsWith("|"))
    .map((line) => line.split("|").map((cell) => cell.trim()))
    .map((cells) => cells.filter((cell) => cell && !cell.startsWith("Option")).map(Number));
  const complete = options.length === 2 && options[1].length === attributes.length;

  const result = lines.findIndex((line) => line.includes(RESULT));
  const cars = lines.slice(result < 0 ? lines.length : result).flatMap((line) => {
    const [, id, values] = line.match(/^Option (\d+): (.+)$/) ?? [];
    if (!id) return [];
    const dimensions = [...values.matchAll(/dim (\d+): (-?[\d.]+)/g)].map(
      ([, dimension, value]) => ({ dimension: Number(dimension), value: Number(value) }),
    );
    return [{ id: Number(id), dimensions }];
  });

  const discovered = lines.find((line) => line.startsWith("final dimensions:")) ?? "";
  return {
    question: complete ? { number: asked.length, attributes, options } : null,
    cars,
    discovered: (discovered.match(/\d+/g) ?? []).map(Number),
  };
}

/**
 * Run one part of the study on the current page.
 *
 * part: {
 *   urls: { start, answer, status }, startBody,
 *   optionName(number), canSkip,
 *   resultKey, countKey: where the cars and the number of answers are kept,
 *   groupTitle, groupAttributes(discovered): the attributes listed first in the result,
 *   onStart(), onResult(answered): optional hooks
 * }
 */
export function runPart(part) {
  const names = loadAttributeNames();
  let current = null; // the question on screen, as long as it has no answer
  let latest = 0; // number of the last question shown
  let shownAt = 0;

  function show(visible) {
    for (const id of SECTIONS) byId(id).hidden = id !== visible;
    const running = visible === "loadingSection" || visible === "questionSection";
    byId("statusIndicator").textContent = running ? "Running" : "Stopped";
    byId("statusIndicator").classList.toggle("status-running", running);
  }

  function setAnswered(count) {
    byId("questionsCounter").textContent = count;
    sessionStorage.setItem(part.countKey, count);
  }

  function setConnected(connected) {
    byId("connectionMessage").hidden = connected;
  }

  /** Offer to start (again) when there is nothing to continue. */
  function offerStart(message) {
    byId("startMessage").textContent = message;
    show("startSection");
  }

  async function start() {
    latest = 0;
    setAnswered(0);
    sessionStorage.removeItem(part.resultKey);
    part.onStart?.();
    show("loadingSection");
    try {
      const reply = await post(part.urls.start, part.startBody);
      if (!reply.success) throw new Error(reply.message);
    } catch (error) {
      console.error("Error starting algorithm:", error);
      offerStart("Failed to start the algorithm. Please try again.");
      return;
    }
    await follow();
  }

  /** Wait for the next question or the result. Asks often at first, because engines are fast. */
  async function follow() {
    for (let pause = 50; ; pause = Math.min(pause * 1.4, RETRY)) {
      try {
        const { running, output } = await post(part.urls.status);
        const { question, cars, discovered } = readTranscript(output);
        setConnected(true);
        if (running && question?.number > latest) return showQuestion(question);
        if (!running && cars.length) return showResult(cars, discovered);
        if (!running) {
          return offerStart("The algorithm stopped before it finished. Please start it again.");
        }
      } catch (error) {
        console.error("Error reading status:", error);
        setConnected(false);
        pause = RETRY;
      }
      await sleep(pause);
    }
  }

  async function showQuestion(question) {
    const { number, attributes, options } = question;
    const labels = await names;
    const card = (value, name, cells = []) => {
      const key = element("span", { className: "key", textContent: value, "aria-hidden": "true" });
      const button = element("button", { type: "button", onclick: () => answer(value) }, key, name);
      const node = element("div", { className: "option-card" }, button, ...cells);
      node.dataset.choice = value;
      return node;
    };

    const rows = attributes.map((id, row) =>
      formatValues(
        id,
        options.map((values) => values[row]),
      ),
    );
    const cards = options.map((_, index) =>
      card(
        index + 1,
        part.optionName(index + 1),
        attributes.map((id, row) => {
          const label = { className: "visually-hidden", textContent: `${labels[id]}:` };
          return element("div", {}, element("span", label), rows[row][index]);
        }),
      ),
    );
    const skip = card(SKIP, "Option 0: Not interested");
    skip.classList.add("skip-option");
    const column = element("div", { className: "option-labels", "aria-hidden": "true" });
    column.append(
      element("div"),
      ...attributes.map((id) => element("div", { textContent: labels[id] })),
    );

    const container = byId("optionsContainer");
    const hadFocus = container.contains(document.activeElement);
    container.style.setProperty("--rows", attributes.length + 1);
    container.replaceChildren(...(part.canSkip ? [skip] : []), column, ...cards);
    byId("questionNumber").textContent = `Question ${number}`;
    byId("questionSection").classList.remove("waiting");
    show("questionSection");
    if (hadFocus) byId("questionTitle").focus({ preventScroll: true });
    // Keep the page where it is, unless the top of the new question would be out of sight
    if (byId("questionNumber").getBoundingClientRect().top < 0) {
      byId("questionNumber").scrollIntoView();
    }

    setAnswered(number - 1);
    latest = number;
    current = question;
    shownAt = performance.now();
  }

  async function answer(value) {
    // One answer per question, also for a double click or a key held down
    if (!current || performance.now() - shownAt < DOUBLE_CLICK) return;
    const { number } = current;
    current = null;
    document.querySelector(`[data-choice="${value}"]`)?.classList.add("selected");
    byId("questionSection").classList.add("waiting");
    if (value !== STOP) setAnswered(number);
    try {
      await post(part.urls.answer, { input: String(value) });
    } catch (error) {
      // It may still have arrived, so give the engine time to react to it.
      // If it did not arrive, the same question shows up again.
      console.error("Error sending answer:", error);
      setConnected(false);
      await sleep(RETRY);
      latest = number - 1;
    }
    await follow();
  }

  async function showResult(cars, discovered) {
    const attributes = part.groupAttributes(discovered);
    const groups = attributes.length ? [{ title: part.groupTitle, attributes }] : [];
    byId("recommendationsContainer").replaceChildren(carTable(cars, await names, groups));
    show("finalRecommendations");
    sessionStorage.setItem(part.resultKey, JSON.stringify(cars));
    part.onResult?.(Number(sessionStorage.getItem(part.countKey)));
  }

  /** Start, or continue after a refresh or the Back button. */
  async function open() {
    if (sessionStorage.getItem("autoStart") === "true") {
      sessionStorage.removeItem("autoStart");
      return start();
    }
    byId("questionsCounter").textContent = sessionStorage.getItem(part.countKey) ?? 0;
    show("loadingSection");
    const status = await post(part.urls.status).catch(() => null);
    if (status?.output?.length) return follow();
    const cars = recall(part.resultKey); // the server may have restarted since
    if (cars?.length) return showResult(cars, []);
    offerStart('Click "Start Algorithm" to begin.');
  }

  byId("startBtn").addEventListener("click", start);
  byId("stopEarlyBtn").addEventListener("click", () => answer(STOP));
  document.addEventListener("keydown", (event) => {
    if (event.repeat || event.ctrlKey || event.metaKey || event.altKey) return;
    if (["1", "2"].includes(event.key) || (part.canSkip && event.key === "0")) {
      answer(Number(event.key));
    }
  });
  // The server stops engines that nobody asks about, so tell it that this tab is still open.
  setInterval(async () => {
    const status = current && (await post(part.urls.status).catch(() => null));
    if (current && status && !status.running) {
      current = null;
      follow();
    }
  }, HEARTBEAT);

  open();
}
