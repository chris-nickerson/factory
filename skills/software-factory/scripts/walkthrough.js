"use strict";
// Optional reading aids. The page works without this script; the Content Security Policy admits only this text.
(() => {
  const capture = document.body.dataset.capture;
  const rail = new Map();
  for (const link of document.querySelectorAll(".rail a[href^='#']")) rail.set(link.hash.slice(1), link);
  const marks = [...rail.keys()].map((id) => document.getElementById(id)).filter(Boolean);
  const steps = [...document.querySelectorAll(".step")];
  const reading = () => innerHeight * 0.3;
  const motion = () => (matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth");

  let current = null;
  let queued = false;
  const spy = () => {
    queued = false;
    let active = marks[0];
    for (const mark of marks) if (mark.getBoundingClientRect().top <= reading()) active = mark;
    if (!active || active === current) return;
    if (current) rail.get(current.id).removeAttribute("aria-current");
    rail.get(active.id).setAttribute("aria-current", "location");
    current = active;
  };
  addEventListener("scroll", () => {
    if (!queued) {
      queued = true;
      requestAnimationFrame(spy);
    }
  }, { passive: true });
  spy();

  // A link into a collapsed file opens it, then centers the cited line.
  const reveal = () => {
    const id = decodeURIComponent(location.hash.slice(1));
    const target = id && document.getElementById(id);
    if (!target) return;
    for (let node = target.parentElement; node; node = node.parentElement) if (node.tagName === "DETAILS") node.open = true;
    const row = target.closest(".row");
    (row || target).scrollIntoView({ block: row ? "center" : "start" });
  };
  addEventListener("hashchange", reveal);
  reveal();

  // Closed details print empty, so open them all for printing.
  addEventListener("beforeprint", () => {
    for (const details of document.querySelectorAll("details")) details.open = true;
  });

  addEventListener("keydown", (event) => {
    const offset = { j: 1, k: -1 }[event.key];
    if (!offset || event.altKey || event.ctrlKey || event.metaKey || event.target.closest("input, textarea, select, summary, [contenteditable]")) return;
    let index = -1;
    steps.forEach((step, position) => {
      if (step.getBoundingClientRect().top <= reading() + 1) index = position;
    });
    const next = steps[Math.min(Math.max(index + offset, 0), steps.length - 1)];
    next.scrollIntoView({ block: "start", behavior: motion() });
    next.focus({ preventScroll: true });
  });

  // Show the reader's committed prediction beside the answer.
  const guess = document.getElementById("guess");
  const echo = document.getElementById("guess-echo");
  document.getElementById("answer").addEventListener("toggle", () => {
    const text = guess.value.trim();
    echo.hidden = !text;
    document.getElementById("guess-text").textContent = text;
  });

  // Viewed files collapse and are remembered for this capture.
  const key = `factory-walkthrough-viewed:${capture}`;
  let viewed;
  try {
    viewed = new Set(JSON.parse(localStorage.getItem(key) || "[]"));
  } catch {
    viewed = new Set();
  }
  const progress = document.getElementById("viewed-progress");
  const boxes = [...document.querySelectorAll("input[data-file]")];
  const count = () => {
    progress.textContent = `${boxes.filter((box) => box.checked).length} of ${boxes.length} files viewed`;
  };
  for (const box of boxes) {
    box.closest("label").hidden = false;
    box.checked = viewed.has(box.dataset.file);
    const file = document.getElementById(box.dataset.file);
    if (box.checked) file.open = false;
    box.addEventListener("change", () => {
      viewed[box.checked ? "add" : "delete"](box.dataset.file);
      if (box.checked) file.open = false;
      try {
        localStorage.setItem(key, JSON.stringify([...viewed]));
      } catch {}
      count();
    });
  }
  count();

  for (const button of document.querySelectorAll("[data-files]")) {
    button.hidden = false;
    button.addEventListener("click", () => {
      for (const file of document.querySelectorAll("details.file")) file.open = button.dataset.files === "open";
    });
  }
  for (const node of document.querySelectorAll("[data-js]")) node.hidden = false;
})();
