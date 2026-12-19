// Theme menu, confirm dialog, chart tooltip, and a refresh that keeps your place. No outside libraries.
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

  // confirm dialog for buttons with data-ask; outside .shell, like the theme menu
  const dialog = document.createElement("dialog");
  dialog.className = "confirm";
  dialog.setAttribute("aria-labelledby", "confirm-title");
  dialog.innerHTML = "<h2 id='confirm-title'></h2><p></p><form method='dialog' class='actions end'>" +
    "<button value='' autofocus>Cancel</button><button value='yes'></button></form>";
  document.body.append(dialog);
  let asking = null;
  document.addEventListener("submit", (event) => {
    const form = event.target;
    if (!form.dataset.ask) return;
    event.preventDefault();
    asking = form;
    const source = form.querySelector("button");
    const yes = dialog.querySelector("button[value=yes]");
    dialog.querySelector("h2").textContent = source.textContent;
    dialog.querySelector("p").textContent = form.dataset.ask;
    yes.textContent = source.textContent;
    yes.className = source.className === "danger" ? "danger-filled" : source.className;
    dialog.returnValue = "";
    dialog.showModal();
  });
  // a click on the dimmed page cancels
  dialog.addEventListener("click", (event) => { if (event.target === dialog) dialog.close(); });
  dialog.addEventListener("close", () => {
    // submit() does not raise the submit event, so the dialog does not open again
    if (dialog.returnValue === "yes") asking.submit();
    asking = null;
  });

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
    // an open popup inside .shell would be replaced, and so closed
    if (document.hidden || dialog.open || document.querySelector(".shell :popover-open") ||
        document.activeElement?.closest("form")) return;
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
