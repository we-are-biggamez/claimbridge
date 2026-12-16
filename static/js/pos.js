/*
 * Point of sale: live product lookup by SKU or barcode.
 *
 * How the browser talks to Django here:
 *   1. The retailer picks a connected manufacturer and types (or scans) a SKU.
 *   2. We call  GET /sales/api/lookup/?manufacturer=<id>&q=<sku>  with fetch().
 *   3. Django (sales.views.product_lookup) checks the user is a retailer with an
 *      APPROVED partnership, finds the product, and returns JSON such as
 *      {"found": true, "product": {"id": 3, "name": "...", "available": 19, ...}}
 *   4. We show the product card and copy its id into the hidden "product" field.
 * The server checks everything again when the form is submitted, so this
 * JavaScript only improves the experience; it is not a security boundary.
 *
 * A keyboard-style barcode scanner simply "types" the code and presses Enter,
 * so scanning works with the same input box.
 */
(function () {
  "use strict";
  const form = document.getElementById("pos-form");
  if (!form) return;

  const manufacturer = form.querySelector("[name=manufacturer]");
  const query = document.getElementById("sku-query");
  const productField = form.querySelector("[name=product]");
  const result = document.getElementById("lookup-result");
  const suggestions = document.getElementById("sku-suggestions");
  const lookupUrl = form.dataset.lookupUrl;
  let timer = null;

  function escapeHtml(text) {
    const div = document.createElement("div");
    div.textContent = text == null ? "" : String(text);
    return div.innerHTML;
  }

  function renderProduct(p) {
    const out = p.available <= 0;
    result.innerHTML = `
      <div class="pos-product fade-in" style="${out ? "border-color: var(--red-200); background: var(--red-50)" : ""}">
        ${p.image ? `<img class="thumb" src="${escapeHtml(p.image)}" alt="">` : '<div class="thumb-ph">📦</div>'}
        <div class="flex-1">
          <div class="strong">${escapeHtml(p.name)}</div>
          <div class="small muted">Model ${escapeHtml(p.model_name)} · <span class="sku">${escapeHtml(p.sku)}</span></div>
          <div class="xs muted mt-1">${escapeHtml(p.warranty_months)}-month warranty · ${escapeHtml(p.category || "Uncategorised")}</div>
        </div>
        <div class="pos-product__stock">
          <strong class="${out ? "text-red" : ""}">${escapeHtml(p.available)}</strong>
          <span class="xs muted">available</span>
        </div>
      </div>
      ${out ? '<div class="alert alert--error mt-3"><div><div class="alert__title">Out of stock</div>This product cannot be sold until the manufacturer allocates more units.</div></div>' : ""}`;
    productField.value = out ? "" : p.id;
    document.querySelectorAll("[data-requires-product]").forEach((el) => { el.disabled = out; });
    const price = form.querySelector("[name=selling_price]");
    if (price && !price.value && p.suggested_price) price.value = p.suggested_price;
  }

  function renderMessage(text, level) {
    result.innerHTML = `<div class="alert alert--${level} fade-in"><div>${escapeHtml(text)}</div></div>`;
    productField.value = "";
  }

  async function lookup(exact) {
    const q = query.value.trim();
    suggestions.innerHTML = "";
    if (!manufacturer.value) { renderMessage("Select a connected manufacturer first.", "info"); return; }
    if (q.length < 2) { result.innerHTML = ""; productField.value = ""; return; }
    result.innerHTML = '<div class="skeleton" style="height:76px"></div>';
    try {
      const url = `${lookupUrl}?manufacturer=${encodeURIComponent(manufacturer.value)}&q=${encodeURIComponent(q)}`;
      const response = await fetch(url, { headers: { "X-Requested-With": "fetch" }, credentials: "same-origin" });
      if (!response.ok) throw new Error(response.status);
      const data = await response.json();
      if (data.found) {
        renderProduct(data.product);
      } else if (data.suggestions && data.suggestions.length && !exact) {
        result.innerHTML = "";
        productField.value = "";
        suggestions.innerHTML = data.suggestions.map((s) =>
          `<button type="button" class="dropdown__item" data-sku="${escapeHtml(s.sku)}"><span class="sku">${escapeHtml(s.sku)}</span> ${escapeHtml(s.name)} <span class="muted xs" style="margin-left:auto">${escapeHtml(s.available)} left</span></button>`).join("");
      } else {
        renderMessage(data.message || "No product with this SKU or barcode in your stock from this manufacturer.", "warning");
      }
    } catch (err) {
      renderMessage("Lookup failed. Check your connection and try again.", "error");
    }
  }

  query.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(() => lookup(false), 350); });
  query.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); clearTimeout(timer); lookup(true); } });
  manufacturer.addEventListener("change", () => { productField.value = ""; result.innerHTML = ""; if (query.value) lookup(false); });
  suggestions.addEventListener("click", (e) => {
    const b = e.target.closest("[data-sku]");
    if (b) { query.value = b.dataset.sku; lookup(true); }
  });

  // If the page reloaded with errors, show the product again.
  if (query.value) lookup(true);
})();
