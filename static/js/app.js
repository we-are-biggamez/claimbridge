/*
 * ClaimBridge front-end behaviour (vanilla JavaScript, no framework).
 *
 * Django renders every page on the server. This file only adds small
 * improvements on top, using "data-" attributes in the templates so that
 * the HTML stays readable:
 *
 *   data-toggle="sidebar"        opens/closes the mobile sidebar
 *   data-dropdown                a menu that opens on click
 *   data-confirm="..."           asks for confirmation (modal) before submitting a form
 *   data-modal-open="id"         opens the <dialog id="id">
 *   data-href="/url"             makes a table row clickable
 *   data-autosubmit              submits a filter form when a select changes
 *   data-copy="text"             copies text to the clipboard
 *   data-print                   prints the page
 *   data-countdown="60"          disables a button for N seconds (OTP resend)
 *   .otp inputs                  6 boxes that behave like one code field
 *   data-mirror="#id"            copies a field's value into another element (live preview)
 *   data-counter="#id"           shows "123 / 1,000 characters" for a textarea with maxlength
 *   data-money-toggle            shows/hides private amounts (.secret: cost, profit, sales totals)
 *
 * Forms automatically disable their submit button after the first click to
 * prevent duplicate submissions (the server also protects against this).
 * Django "messages" are rendered as toast notifications.
 */
(function () {
  "use strict";

  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

  /* ---------- Toast notifications ---------- */
  const ICONS = {
    success: '<path d="M20 6 9 17l-5-5"/>',
    error: '<circle cx="12" cy="12" r="10"/><path d="m15 9-6 6"/><path d="m9 9 6 6"/>',
    warning: '<path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3"/><path d="M12 9v4"/><path d="M12 17h.01"/>',
    info: '<circle cx="12" cy="12" r="10"/><path d="M12 16v-4"/><path d="M12 8h.01"/>',
  };

  function toast(message, level = "info", timeout = 5000) {
    let box = $(".toasts");
    if (!box) {
      box = document.createElement("div");
      box.className = "toasts";
      box.setAttribute("role", "status");
      box.setAttribute("aria-live", "polite");
      document.body.appendChild(box);
    }
    const el = document.createElement("div");
    el.className = `toast toast--${level}`;
    el.innerHTML = `<svg class="icon" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${ICONS[level] || ICONS.info}</svg><div></div><button class="toast__close" aria-label="Dismiss">✕</button>`;
    el.querySelector("div").textContent = message; // textContent: never inject HTML from messages
    const close = () => { el.classList.add("is-leaving"); setTimeout(() => el.remove(), 250); };
    el.querySelector("button").addEventListener("click", close);
    box.appendChild(el);
    if (timeout) setTimeout(close, timeout);
  }
  window.cbToast = toast;

  // Django messages are printed into a hidden <ul id="django-messages"> by base.html.
  $$("#django-messages li").forEach((li) => toast(li.textContent.trim(), li.dataset.level || "info", 6000));

  /* ---------- Sidebar (mobile) ---------- */
  document.addEventListener("click", (e) => {
    if (e.target.closest('[data-toggle="sidebar"]')) document.body.classList.toggle("nav-open");
    if (e.target.closest(".scrim")) document.body.classList.remove("nav-open");
  });

  /* ---------- Dropdown menus ---------- */
  document.addEventListener("click", (e) => {
    const trigger = e.target.closest("[data-dropdown] > [data-dropdown-trigger]");
    $$("[data-dropdown].is-open").forEach((d) => { if (!trigger || d !== trigger.parentElement) d.classList.remove("is-open"); });
    if (trigger) {
      const dd = trigger.parentElement;
      dd.classList.toggle("is-open");
      trigger.setAttribute("aria-expanded", dd.classList.contains("is-open"));
    }
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      $$("[data-dropdown].is-open").forEach((d) => d.classList.remove("is-open"));
      document.body.classList.remove("nav-open");
    }
  });

  /* ---------- Modals (<dialog>) ---------- */
  document.addEventListener("click", (e) => {
    const opener = e.target.closest("[data-modal-open]");
    if (opener) {
      const dlg = document.getElementById(opener.dataset.modalOpen);
      if (dlg) { dlg.showModal(); const f = dlg.querySelector("input:not([type=hidden]), textarea, select"); if (f) f.focus(); }
    }
    if (e.target.closest("[data-modal-close]")) e.target.closest("dialog").close();
    if (e.target.tagName === "DIALOG") e.target.close(); // click on the backdrop
  });

  /* ---------- Confirmation dialog for dangerous actions ---------- */
  // <form data-confirm="Reject this request?" data-confirm-text="..." data-confirm-variant="danger">
  const confirmDialog = $("#confirm-dialog");
  let pendingForm = null;
  document.addEventListener("submit", (e) => {
    const form = e.target;
    if (form.dataset.confirm && !form.dataset.confirmed && confirmDialog) {
      e.preventDefault();
      pendingForm = form;
      $("#confirm-title", confirmDialog).textContent = form.dataset.confirm;
      $("#confirm-text", confirmDialog).textContent = form.dataset.confirmText || "";
      const ok = $("#confirm-ok", confirmDialog);
      ok.textContent = form.dataset.confirmLabel || "Confirm";
      ok.className = "btn " + (form.dataset.confirmVariant === "danger" ? "btn--danger" : "btn--primary");
      $(".modal__icon", confirmDialog).className = "modal__icon" + (form.dataset.confirmVariant === "danger" ? " modal__icon--danger" : "");
      confirmDialog.showModal();
      return;
    }
    // Prevent double submission: disable the clicked button and show a spinner.
    if (!form.matches("[data-no-lock]") && form.method.toLowerCase() === "post") {
      if (form.dataset.submitting) { e.preventDefault(); return; }
      form.dataset.submitting = "1";
      const btn = e.submitter || form.querySelector('[type="submit"]');
      if (btn) {
        btn.classList.add("is-loading");
        // keep the submitter's name/value (e.g. action=approve) by adding a hidden input
        if (btn.name) { const h = document.createElement("input"); h.type = "hidden"; h.name = btn.name; h.value = btn.value; form.appendChild(h); }
      }
    }
  }, true);
  if (confirmDialog) {
    $("#confirm-ok", confirmDialog).addEventListener("click", () => {
      if (!pendingForm) return;
      pendingForm.dataset.confirmed = "1";
      confirmDialog.close();
      if (pendingForm.requestSubmit) pendingForm.requestSubmit(); else pendingForm.submit();
    });
  }

  /* ---------- Clickable rows, auto-submit filters, copy, print ---------- */
  document.addEventListener("click", (e) => {
    const row = e.target.closest("tr[data-href]");
    if (row && !e.target.closest("a, button, form, input")) window.location = row.dataset.href;
    const copy = e.target.closest("[data-copy]");
    if (copy) {
      navigator.clipboard.writeText(copy.dataset.copy).then(() => toast("Copied to clipboard", "success", 2000));
    }
    if (e.target.closest("[data-print]")) window.print();
  });

  // Private amounts: hidden on every page until the owner presses the eye button.
  // Remembered only for this browser tab (sessionStorage) and hidden again after 2 minutes,
  // so a screen left open at the counter does not keep showing profit.
  const moneyBtn = $("[data-money-toggle]");
  if (moneyBtn && $(".secret")) {
    moneyBtn.hidden = false;
    let hideTimer;
    const setMoney = (show) => {
      document.body.classList.toggle("money-shown", show);
      moneyBtn.setAttribute("aria-pressed", String(show));
      moneyBtn.title = show ? "Hide amounts" : "Show amounts";
      moneyBtn.setAttribute("aria-label", show ? "Hide cost and profit" : "Show cost and profit");
      try { show ? sessionStorage.setItem("cb-money", "1") : sessionStorage.removeItem("cb-money"); } catch (err) { /* private mode */ }
      clearTimeout(hideTimer);
      if (show) hideTimer = setTimeout(() => setMoney(false), 120000);
    };
    let remembered = false;
    try { remembered = sessionStorage.getItem("cb-money") === "1"; } catch (err) { /* private mode */ }
    setMoney(remembered);
    moneyBtn.addEventListener("click", () => setMoney(!document.body.classList.contains("money-shown")));
  }
  $$("[data-autosubmit]").forEach((form) => {
    form.addEventListener("change", (e) => { if (e.target.matches("select, input[type=radio], input[type=date]")) form.submit(); });
  });

  /* ---------- Debounced live search on list pages ---------- */
  $$("input[data-live-search]").forEach((input) => {
    let timer;
    input.addEventListener("input", () => {
      clearTimeout(timer);
      timer = setTimeout(() => input.form.submit(), 600);
    });
    // keep the cursor at the end after the page reloads with the search applied
    if (input.value && document.activeElement !== input && input.dataset.focus === "1") {
      input.focus(); input.setSelectionRange(input.value.length, input.value.length);
    }
  });

  /* ---------- OTP inputs: six boxes that fill one hidden field ---------- */
  $$("[data-otp]").forEach((group) => {
    const boxes = $$("input", group);
    const target = document.getElementById(group.dataset.otp);
    const sync = () => { target.value = boxes.map((b) => b.value).join(""); };
    boxes.forEach((box, i) => {
      box.addEventListener("input", () => {
        box.value = box.value.replace(/\D/g, "").slice(-1);
        if (box.value && boxes[i + 1]) boxes[i + 1].focus();
        sync();
        if (target.value.length === boxes.length && group.dataset.autosubmit !== undefined) group.closest("form").requestSubmit();
      });
      box.addEventListener("keydown", (e) => { if (e.key === "Backspace" && !box.value && boxes[i - 1]) boxes[i - 1].focus(); });
      box.addEventListener("paste", (e) => {
        const digits = (e.clipboardData.getData("text") || "").replace(/\D/g, "").slice(0, boxes.length);
        if (!digits) return;
        e.preventDefault();
        digits.split("").forEach((d, j) => { boxes[j].value = d; });
        (boxes[digits.length] || boxes[boxes.length - 1]).focus();
        sync();
      });
    });
    if (boxes[0]) boxes[0].focus();
  });

  /* ---------- Countdown buttons (OTP resend cooldown) ---------- */
  $$("[data-countdown]").forEach((btn) => {
    let left = parseInt(btn.dataset.countdown, 10);
    if (!left || left <= 0) return;
    const label = btn.textContent.trim();
    btn.disabled = true;
    const tick = () => {
      if (left <= 0) { btn.disabled = false; btn.textContent = label; return; }
      btn.textContent = `${label} (${left}s)`;
      left -= 1;
      setTimeout(tick, 1000);
    };
    tick();
  });

  /* ---------- Show/hide fields depending on a radio choice ---------- */
  // <div data-show-when="fulfilment=delivery"> is visible only when that radio is checked.
  function updateConditional() {
    $$("[data-show-when]").forEach((el) => {
      const [name, value] = el.dataset.showWhen.split("=");
      const checked = $(`input[name="${name}"]:checked`) || $(`select[name="${name}"]`);
      const show = checked && checked.value === value;
      el.hidden = !show;
      $$("input, select, textarea", el).forEach((f) => { f.disabled = !show; });
    });
  }
  document.addEventListener("change", (e) => { if (e.target.matches("input[type=radio], select")) updateConditional(); });
  updateConditional();

  /* ---------- Image preview for file inputs ---------- */
  $$("input[type=file][data-preview]").forEach((input) => {
    input.addEventListener("change", () => {
      const img = document.getElementById(input.dataset.preview);
      const file = input.files[0];
      if (img && file && file.type.startsWith("image/")) { img.src = URL.createObjectURL(file); img.hidden = false; }
      // Optional: show the chosen file name and size, and hide a placeholder.
      const name = input.dataset.filename && $(input.dataset.filename);
      if (name && file) name.textContent = `${file.name} · ${(file.size / 1048576).toFixed(1)} MB`;
      $$(`[data-preview-placeholder="${input.dataset.preview}"]`).forEach((el) => { el.hidden = true; });
      $$(`[data-preview-copy="${input.dataset.preview}"]`).forEach((el) => { if (file && img) { el.src = img.src; el.hidden = false; } });
    });
  });

  /* ---------- Live preview: copy what the user types into a preview card ---------- */
  // <input data-mirror="#preview-name" data-mirror-format="SKU {}"> updates #preview-name.
  $$("[data-mirror]").forEach((field) => {
    const target = $(field.dataset.mirror);
    if (!target) return;
    const fallback = target.textContent;
    const format = field.dataset.mirrorFormat || "{}";
    const update = () => {
      let value = field.tagName === "SELECT" ? (field.value ? field.selectedOptions[0].textContent : "") : field.value.trim();
      if (field.type === "checkbox") value = field.checked ? "on" : "";
      target.textContent = value ? format.replace("{}", value) : fallback;
    };
    field.addEventListener("input", update);
    field.addEventListener("change", update);
    update();
  });
  // A checkbox can switch a badge between two labels: data-badge-on / data-badge-off.
  $$("[data-badge-toggle]").forEach((box) => {
    const badge = $(box.dataset.badgeToggle);
    if (!badge) return;
    const update = () => {
      badge.className = "badge " + (box.checked ? "badge--green" : "badge--gray");
      badge.lastChild.textContent = box.checked ? "Active" : "Draft";
    };
    box.addEventListener("change", update);
    update();
  });

  /* ---------- Character counters for long text fields ---------- */
  $$("[data-counter]").forEach((field) => {
    const out = $(field.dataset.counter);
    const max = parseInt(field.getAttribute("maxlength"), 10);
    if (!out || !max) return;
    const fmt = (n) => n.toLocaleString("en-US");
    const update = () => { out.textContent = `${fmt(field.value.length)} / ${fmt(max)} characters`; };
    field.addEventListener("input", update);
    update();
  });

  /* ---------- Register: "Continue as ..." follows the chosen role card ---------- */
  const roleSubmit = $("[data-role-submit]");
  if (roleSubmit) {
    const sync = () => { const r = $("input[name=role]:checked"); if (r) roleSubmit.textContent = r.dataset.roleLabel; };
    document.addEventListener("change", (e) => { if (e.target.name === "role") sync(); });
    sync();
  }
})();
