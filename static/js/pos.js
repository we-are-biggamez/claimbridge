/*
 * Point of sale: product browser + cart (vanilla JavaScript, no framework).
 *
 * How it works:
 *   1. On load (and while typing) we call  GET /sales/api/lookup/?q=<text>&manufacturer=<id>
 *      with fetch(). The Django view returns JSON with the shop's sellable products.
 *   2. "Add" puts a product in the cart (an array in memory). Quantity and price can
 *      be changed per line; the total is recalculated on every change. Cost and profit
 *      are deliberately NOT shown here: the customer can see this screen.
 *   3. On submit the cart is written as JSON into the hidden <input name="items">.
 *      The server re-checks EVERYTHING (stock, partner, price) - this file only
 *      makes the screen easier to use.
 */
(function () {
  const form = document.getElementById("pos-form");
  if (!form) return;

  const lookupUrl = form.dataset.lookupUrl;
  const query = document.getElementById("pos-q");
  const manufacturer = document.getElementById("pos-manufacturer");
  const results = document.getElementById("pos-results");
  const linesBox = document.getElementById("cart-lines");
  const emptyBox = document.getElementById("cart-empty");
  const itemsField = form.querySelector("[name=items]");
  const submit = document.getElementById("pos-submit");

  let cart = [];        // [{product, name, sku, model_name, image, available, price, qty}]
  let products = {};    // last search results by id, so "Add" knows the details
  let lastList = [];    // same results in the server's order
  let timer = null;     // debounce timer for typing

  // never inject server text as raw HTML (XSS)
  function esc(text) {
    const div = document.createElement("div");
    div.textContent = text == null ? "" : String(text);
    return div.innerHTML;
  }

  // 18500 -> "PKR 18,500"
  function pkr(n) {
    const v = Math.round(Number(n || 0) * 100) / 100;
    return "PKR " + v.toLocaleString("en-PK", { maximumFractionDigits: 2 });
  }

  // ---- product list ------------------------------------------------------
  function renderResults(list) {
    products = {};
    lastList = list;
    if (!list.length) {
      results.innerHTML = '<div class="small muted center" style="padding:24px 0">No products in your stock match this search.</div>';
      return;
    }
    results.innerHTML = list.map((p) => {
      products[p.id] = p;
      const inCart = cart.find((l) => l.product === p.id);
      const left = p.available - (inCart ? inCart.qty : 0); // what can still be added
      const img = p.image ? `<img class="thumb" src="${esc(p.image)}" alt="">` : '<div class="thumb-ph">📦</div>';
      return `<div class="pos-row${p.available <= 0 ? " is-out" : ""}">
        ${img}
        <div class="flex-1" style="min-width:0">
          <div class="strong ellipsis">${esc(p.name)}</div>
          <div class="xs muted ellipsis">${esc(p.model_name)} · <span class="sku">${esc(p.sku)}</span> · ${esc(p.manufacturer)}</div>
        </div>
        <div class="right nowrap">
          <div class="strong small">${Number(p.retail_price) ? pkr(p.retail_price) : "No price set"}</div>
          <div class="xs ${p.available <= 0 ? "text-red" : "muted"}">${p.available <= 0 ? "Out of stock" : esc(p.available) + " in stock"}</div>
        </div>
        <button type="button" class="btn btn--sm ${left > 0 ? "btn--primary" : "btn--secondary"}" data-add="${p.id}" ${left > 0 ? "" : "disabled"}>${inCart ? "Add 1" : "Add"}</button>
      </div>`;
    }).join("");
  }

  // ask the server for products (GET /sales/api/lookup/)
  async function search() {
    const params = new URLSearchParams({ q: query.value.trim(), manufacturer: manufacturer.value });
    try {
      // same-origin sends the session cookie, so the view knows which shop is asking
      const response = await fetch(`${lookupUrl}?${params}`, { headers: { "X-Requested-With": "fetch" }, credentials: "same-origin" });
      if (!response.ok) throw new Error(response.status);
      const data = await response.json();
      renderResults(data.results);
      // barcode scanners type the full code: add the exact match straight away
      if (data.exact && query.value.trim().length >= 4 && products[data.exact] && products[data.exact].available > 0) {
        add(data.exact);
        query.value = "";
        search();
      }
    } catch (err) {
      results.innerHTML = '<div class="alert alert--error"><div>Could not load products. Check your connection and try again.</div></div>';
    }
  }

  // ---- cart --------------------------------------------------------------
  function add(id) {
    const p = products[id];
    if (!p) return;
    const line = cart.find((l) => l.product === p.id);
    if (line) {
      if (line.qty < line.available) line.qty += 1;
    } else {
      cart.push({ product: p.id, name: p.name, sku: p.sku, model_name: p.model_name, image: p.image,
                  available: p.available, price: Number(p.retail_price) || 0, qty: 1 });
    }
    renderCart();
  }

  function renderCart() {
    linesBox.innerHTML = cart.map((l, i) => `
      <div class="cart-line">
        <div class="row row--between" style="align-items:flex-start;gap:8px">
          <div style="min-width:0"><div class="strong small ellipsis">${esc(l.name)}</div><div class="xs muted"><span class="sku">${esc(l.sku)}</span> · ${esc(l.available)} in stock</div></div>
          <button type="button" class="btn btn--ghost btn--sm btn--icon" data-remove="${i}" aria-label="Remove ${esc(l.name)}">✕</button>
        </div>
        <div class="row" style="gap:8px;margin-top:8px">
          <div class="qty" role="group" aria-label="Quantity">
            <button type="button" data-dec="${i}" aria-label="One less">−</button>
            <input type="number" min="1" max="${l.available}" value="${l.qty}" data-qty="${i}" aria-label="Quantity of ${esc(l.name)}">
            <button type="button" data-inc="${i}" aria-label="One more" ${l.qty >= l.available ? "disabled" : ""}>+</button>
          </div>
          <label class="flex-1"><span class="sr-only">Price per unit</span><input class="input input--sm" type="number" min="0" step="1" value="${l.price}" data-price="${i}" aria-label="Price per unit for ${esc(l.name)}"></label>
        </div>
        <div class="row row--between xs muted" style="margin-top:6px"><span>${l.qty} × ${pkr(l.price)}</span><span class="strong" style="color:var(--text-primary)">${pkr(l.qty * l.price)}</span></div>
      </div>`).join("");
    emptyBox.hidden = cart.length > 0;
    updateTotals();
    // refresh "Add" buttons so they respect what's already in the cart
    if (lastList.length) renderResults(lastList);
  }

  // totals only (called while typing so the input keeps focus)
  function updateTotals() {
    let units = 0, total = 0;
    cart.forEach((l) => { units += l.qty; total += l.qty * l.price; });
    document.getElementById("cart-count").textContent = `${units} item${units === 1 ? "" : "s"}`;
    document.getElementById("cart-total").textContent = pkr(total);
    submit.disabled = cart.length === 0;
    // the hidden field the server reads
    itemsField.value = JSON.stringify(cart);
  }

  // ---- events ------------------------------------------------------------
  results.addEventListener("click", (e) => {
    const b = e.target.closest("[data-add]");
    if (b) add(Number(b.dataset.add));
  });
  linesBox.addEventListener("click", (e) => {
    const t = e.target.closest("button");
    if (!t) return;
    if (t.dataset.remove !== undefined) cart.splice(Number(t.dataset.remove), 1);
    if (t.dataset.dec !== undefined) { const l = cart[t.dataset.dec]; l.qty = Math.max(1, l.qty - 1); }
    if (t.dataset.inc !== undefined) { const l = cart[t.dataset.inc]; l.qty = Math.min(l.available, l.qty + 1); }
    renderCart();
  });
  linesBox.addEventListener("input", (e) => {
    const t = e.target;
    if (t.dataset.price !== undefined) cart[t.dataset.price].price = Math.max(0, Number(t.value) || 0);
    if (t.dataset.qty !== undefined) {
      const l = cart[t.dataset.qty];
      l.qty = Math.min(l.available, Math.max(1, parseInt(t.value, 10) || 1));
    }
    updateTotals();
  });
  linesBox.addEventListener("change", () => renderCart()); // tidy the numbers when the field loses focus

  // wait 300ms after the last keystroke before calling the server
  query.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(search, 300); });
  // Enter in the search box searches instead of submitting the whole form
  query.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); clearTimeout(timer); search(); } });
  manufacturer.addEventListener("change", search);
  form.addEventListener("submit", () => { itemsField.value = JSON.stringify(cart); });

  // after a validation error the server sends the cart back, so nothing is lost
  try {
    const saved = JSON.parse(form.dataset.cart || "[]");
    if (Array.isArray(saved)) cart = saved.filter((l) => l && l.product && l.name);
  } catch (err) { cart = []; }
  renderCart();
  search();
})();
