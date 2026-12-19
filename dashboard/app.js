// Theme menu, chart tooltip, and a refresh that keeps your place. No outside libraries.
(() => {
  const root = document.documentElement;
  const tip = document.createElement("div");
  tip.className = "tip";
  tip.hidden = true;
  document.body.append(tip);

  // theme menu: "auto" and "claude" are the defaults, so nothing is stored for them
  const mark = () => {
    for (const b of document.querySelectorAll("[data-mode]"))
      b.setAttribute("aria-pressed", b.dataset.mode === (root.dataset.theme || "auto"));
    for (const b of document.querySelectorAll("[data-color]"))
      b.setAttribute("aria-pressed", b.dataset.color === (root.dataset.palette || "claude"));
  };
  const choose = (key, value, standard) => {
    if (value === standard) {
      delete root.dataset[key];
      localStorage.removeItem(key);
    } else {
      root.dataset[key] = value;
      localStorage.setItem(key, value);
    }
    mark();
  };
  document.addEventListener("click", (event) => {
    const picked = event.target.closest("[data-mode], [data-color]");
    if (!picked) return;
    if (picked.dataset.mode) choose("theme", picked.dataset.mode, "auto");
    else choose("palette", picked.dataset.color, "claude");
  });
  mark();

  const show = (column) => {
    tip.textContent = column.dataset.tip;
    tip.hidden = false;
    const box = column.getBoundingClientRect();
    const left = box.left + box.width / 2 - tip.offsetWidth / 2;
    tip.style.left = Math.max(8, Math.min(left, innerWidth - tip.offsetWidth - 8)) + "px";
    tip.style.top = Math.max(8, box.top - tip.offsetHeight - 6) + "px";
  };
  for (const [on, off] of [["mouseover", "mouseout"], ["focusin", "focusout"]]) {
    document.addEventListener(on, (e) => { const c = e.target.closest("[data-tip]"); if (c) show(c); });
    document.addEventListener(off, (e) => { if (e.target.closest("[data-tip]")) tip.hidden = true; });
  }
  addEventListener("scroll", () => { tip.hidden = true; }, true);

  // drop a button's message from the address, so it is not shown again
  const address = new URL(location.href);
  if (address.searchParams.has("msg")) {
    address.searchParams.delete("msg");
    history.replaceState(null, "", address);
  }

  setTimeout(() => document.body.classList.remove("intro"), 900);
  setInterval(async () => {
    if (document.hidden || document.activeElement?.closest("form")) return;
    try {
      const reply = await fetch(location.href, { cache: "no-store" });
      if (!reply.ok) return;
      const next = new DOMParser().parseFromString(await reply.text(), "text/html");
      const chartAt = document.querySelector(".newest")?.scrollLeft;
      document.querySelector(".shell").replaceWith(next.querySelector(".shell"));
      const chart = document.querySelector(".newest");
      if (chart && chartAt !== undefined) chart.scrollLeft = chartAt;
      tip.hidden = true;
    } catch {
      const footer = document.querySelector("footer");
      if (footer) footer.textContent = "The dashboard is not running. It starts again with your next Claude session.";
    }
  }, 30000);
})();
