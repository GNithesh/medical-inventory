// The stock list and the page for a single medicine.
import { api } from "./api.js";
import { day, h, moment, number, openForm, pager, table, toast } from "./dom.js";

const FORMS = [
  ["tablet", "Tablet"], ["capsule", "Capsule"], ["liquid", "Oral liquid"], ["injection", "Injection"],
  ["inhaler", "Inhaler"], ["topical", "Cream or ointment"], ["drops", "Drops"], ["other", "Other"],
];
const STATUS = { ok: "In stock", low: "Below reorder level", out: "Out of stock" };

const title = (m) => `${m.name} ${m.strength}`.trim();
const state = (m) => h("span", { class: `state ${m.status}` }, STATUS[m.status]);

// Ten pockets stand for twice the reorder level, so the notch in the middle is
// the reorder level itself.
function blister(m, big = false) {
  const scale = m.reorder_level * 2;
  const filled = !m.available ? 0
    : scale ? Math.min(10, Math.max(1, Math.floor((m.available / scale) * 10))) : 10;
  return h("span", {
    class: `blister ${m.status} ${big ? "big" : ""} ${scale ? "" : "none"}`,
    role: "img",
    "aria-label": `${number(m.available)} available, reorder level ${number(m.reorder_level)}`,
  }, Array.from({ length: 10 }, (_, i) => h("i", { class: i < filled ? "full" : "" })));
}

const categoryOptions = async () => (await api.get("categories/")).map((c) => [String(c.id), c.name]);

async function medicineForm(medicine, done) {
  const categories = await categoryOptions();
  const m = medicine ?? { form: "tablet", unit: "tablet", reorder_level: 0 };
  openForm({
    title: medicine ? `Edit ${title(medicine)}` : "Add medicine",
    submit: medicine ? "Save changes" : "Add medicine",
    fields: [
      [{ name: "name", label: "Name", value: m.name, required: true, maxlength: 150 },
       { name: "strength", label: "Strength", value: m.strength, maxlength: 50, help: "For example 500 mg" }],
      [{ name: "code", label: "Code", value: m.code, required: true, maxlength: 30 },
       { name: "form", label: "Form", value: m.form, options: FORMS }],
      [{ name: "category", label: "Category", value: m.category && String(m.category), required: true,
         options: [["", "Choose a category"], ...categories, ["new", "New category"]],
         oninput: (event) => {
           const box = event.target.form.elements.new_category.closest("label");
           box.hidden = event.target.value !== "new";
         } },
       { name: "new_category", label: "New category name", maxlength: 80 }],
      [{ name: "unit", label: "Counted in", value: m.unit, required: true, maxlength: 30, help: "For example tablet, vial, bottle" },
       { name: "reorder_level", label: "Reorder level", type: "number", min: 0, value: m.reorder_level, required: true }],
      [{ name: "manufacturer", label: "Manufacturer", value: m.manufacturer, maxlength: 120 },
       { name: "location", label: "Shelf", value: m.location, maxlength: 50 }],
    ],
    save: async ({ new_category, ...values }) => {
      if (values.category === "new") {
        try {
          const created = await api.post("categories/", { name: new_category });
          values.category = created.id;
          // If the medicine is then refused, a retry must not add the category again.
          const select = document.querySelector("dialog select[name=category]");
          select.add(new Option(created.name, created.id));
          select.value = created.id;
          select.dispatchEvent(new Event("input"));
        } catch (error) {
          if (error.fields?.name) error.fields = { new_category: error.fields.name };
          throw error;
        }
      }
      const saved = medicine
        ? await api.patch(`medicines/${medicine.id}/`, values)
        : await api.post("medicines/", values);
      toast(medicine ? "Changes saved" : `${title(saved)} added`);
      done(saved);
    },
  });
  document.querySelector("dialog [name=new_category]").closest("label").hidden = true;
}

export async function stockView(main, { can }) {
  const query = { search: "", category: "", status: "", archived: "", page: 1 };
  const tabs = h("div", { class: "tabs" });
  const results = h("div", { "aria-live": "polite" });
  const [summary, categories] = await Promise.all([api.get("summary/"), categoryOptions()]);

  const choices = [
    ["", "", "Medicines", summary.medicines],
    ["low", "", "Below reorder level", summary.low],
    ["out", "", "Out of stock", summary.out],
    ["", "true", "Archived", null],
  ];
  const drawTabs = () => tabs.replaceChildren(...choices.map(([status, archived, label, count]) =>
    h("button", {
      "aria-pressed": String(query.status === status && query.archived === archived),
      onclick: () => { Object.assign(query, { status, archived, page: 1 }); drawTabs(); load(); },
    }, label, count === null ? null : [" ", h("b", {}, number(count))])));

  let latest = 0;
  async function load() {
    const ticket = ++latest;
    const data = await api.get("medicines/", query);
    if (ticket !== latest) return; // a newer search has started
    const filtered = query.search || query.category || query.status || query.archived;
    results.replaceChildren(
      table([
        { title: "Medicine", cell: (m) => [h("a", { class: "name", href: `#/medicines/${m.id}` }, title(m)), h("small", {}, `${m.code}, ${m.form_label.toLowerCase()}`)] },
        { title: "Category", class: "extra", cell: (m) => m.category_name },
        { title: "Shelf", class: "extra", cell: (m) => m.location || h("span", { class: "quiet" }, "Not set") },
        { title: "Stock level", cell: (m) => blister(m) },
        { title: "Available", class: "num", cell: (m) => number(m.available) },
        { title: "Status", cell: (m) => [state(m), m.expired ? h("small", {}, `${number(m.expired)} expired`) : null] },
      ], data.results, {
        className: "stock",
        empty: filtered ? "No medicines match these filters." : "No medicines yet. Add the first one to start tracking stock.",
      }),
      pager({ page: query.page, pageSize: 25, count: data.count, go: (page) => { query.page = page; load(); } }) ?? "");
  }
  const refresh = () => load().catch((error) => toast(error.message));

  let typing;
  const change = (key, delay) => (event) => {
    query[key] = event.target.value;
    query.page = 1;
    clearTimeout(typing);
    typing = setTimeout(refresh, delay);
  };
  drawTabs();
  main.replaceChildren(
    h("div", { class: "head" }, h("h1", {}, "Stock"),
      can("medicine.manage") && h("button", {
        class: "button primary",
        onclick: () => medicineForm(null, (m) => (location.hash = `#/medicines/${m.id}`)).catch((e) => toast(e.message)),
      }, "Add medicine")),
    tabs,
    h("div", { class: "filters" },
      h("label", { class: "wide" }, "Search", h("input", { type: "search", placeholder: "Name, code, strength or manufacturer", oninput: change("search", 250) })),
      h("label", {}, "Category", h("select", { oninput: change("category", 0) },
        h("option", { value: "" }, "All categories"), categories.map(([id, name]) => h("option", { value: id }, name))))),
    results,
    h("p", { class: "quiet legend" }, "In the stock level column, the dashed line marks the reorder level."));
  await load();
}

export const movementColumns = (withMedicine) => [
  { title: "When", class: "nowrap", cell: (m) => moment(m.created_at) },
  withMedicine && { title: "Medicine", cell: (m) => h("a", { class: "name", href: `#/medicines/${m.medicine}` }, m.medicine_name) },
  { title: "Type", cell: (m) => m.kind_label },
  { title: "Batch", class: "nowrap", cell: (m) => m.batch_number },
  { title: "Change", class: "num", cell: (m) => `${m.change > 0 ? "+" : "−"}${number(Math.abs(m.change))}` },
  { title: "Batch balance", class: "num", cell: (m) => number(m.balance) },
  { title: "By", cell: (m) => m.username },
  { title: "Note", cell: (m) => m.note },
].filter(Boolean);

export async function medicineView(main, { can }, id) {
  const reload = () => medicineView(main, { can }, id);
  const [m, batches, movements] = await Promise.all([
    api.get(`medicines/${id}/`),
    api.get(`medicines/${id}/batches/`),
    api.get("movements/", { medicine: id, page_size: 20 }),
  ]);
  const usable = batches.filter((b) => b.quantity && !b.is_expired);
  const batchLabel = (b) => `${b.number}, expires ${day(b.expiry_date)}, ${number(b.quantity)} left`;
  const operate = (name, done) => async (values) => {
    await api.post(`medicines/${id}/${name}/`, values);
    toast(done(values));
    await reload();
  };

  const receive = () => openForm({
    title: `Receive ${title(m)}`, submit: "Receive stock",
    fields: [
      [{ name: "batch_number", label: "Batch number", required: true, maxlength: 50 },
       { name: "expiry_date", label: "Expiry date", type: "date", required: true }],
      { name: "quantity", label: `Quantity (${m.unit})`, type: "number", min: 1, required: true },
      { name: "note", label: "Note", maxlength: 200, help: "Optional, such as a delivery reference" },
    ],
    save: operate("receive", (v) => `Received ${number(v.quantity)}`),
  });
  const issue = () => openForm({
    title: `Issue ${title(m)}`, submit: "Issue stock", intro: `${number(m.available)} available`,
    fields: [
      { name: "quantity", label: `Quantity (${m.unit})`, type: "number", min: 1, required: true },
      { name: "batch", label: "Take from", options: [["", "Batch that expires first"], ...usable.map((b) => [b.id, batchLabel(b)])] },
      { name: "note", label: "Note", maxlength: 200, help: "Optional, such as the ward or counter" },
    ],
    save: (v) => operate("issue", () => `Issued ${number(v.quantity)}`)({ ...v, batch: v.batch || null }),
  });
  const adjust = (batch) => openForm({
    title: `Adjust batch ${batch.number}`, submit: "Adjust stock",
    intro: `The record says ${number(batch.quantity)}. Enter what is on the shelf, or 0 to write the batch off.`,
    fields: [
      { name: "counted", label: `Counted (${m.unit})`, type: "number", min: 0, required: true },
      { name: "note", label: "Reason", required: true, maxlength: 200, help: "For example stock count, damaged or expired" },
    ],
    save: (v) => operate("adjust", () => `Batch ${batch.number} adjusted`)({ ...v, batch: batch.id }),
  });
  const archive = async (path, method, message) => {
    try { await api[method](path); toast(message); await reload(); } catch (error) { toast(error.message); }
  };

  main.replaceChildren(
    h("a", { class: "back", href: "#/" }, "Back to stock"),
    h("div", { class: "head" },
      h("div", {}, h("h1", {}, title(m)), h("p", { class: "quiet" }, `${m.code}, ${m.form_label.toLowerCase()}`)),
      h("div", { class: "actions" },
        m.is_active && can("stock.issue") && h("button", { class: "button primary", disabled: !m.available, onclick: issue }, "Issue stock"),
        m.is_active && can("stock.receive") && h("button", { class: "button primary", onclick: receive }, "Receive stock"),
        can("medicine.manage") && h("button", { class: "button", onclick: () => medicineForm(m, reload).catch((e) => toast(e.message)) }, "Edit"),
        can("medicine.manage") && (m.is_active
          ? h("button", { class: "button danger", onclick: () => archive(`medicines/${id}/`, "delete", "Medicine archived") }, "Archive")
          : h("button", { class: "button", onclick: () => archive(`medicines/${id}/restore/`, "post", "Medicine restored") }, "Restore")))),
    m.is_active ? "" : h("p", { class: "notice" }, "This medicine is archived. Its history stays here, and its stock can't change until it is restored."),
    h("div", { class: "overview" },
      h("div", { class: "level" }, blister(m, true),
        h("p", {}, h("strong", {}, `${number(m.available)} available`), ". ", state(m), m.expired ? `. ${number(m.expired)} expired, not counted.` : ".")),
      h("dl", { class: "facts" }, [
        ["Reorder level", number(m.reorder_level)], ["Counted in", m.unit], ["Category", m.category_name],
        ["Shelf", m.location || "Not set"], ["Manufacturer", m.manufacturer || "Not set"],
      ].map(([term, value]) => h("div", {}, h("dt", {}, term), h("dd", {}, value))))),
    h("section", {}, h("h2", {}, "Batches"),
      table([
        { title: "Batch", cell: (b) => h("span", { class: "name" }, b.number) },
        { title: "Expires", class: "nowrap", cell: (b) => [day(b.expiry_date), b.is_expired && h("span", { class: "state bad" }, " Expired")] },
        { title: "Quantity", class: "num", cell: (b) => number(b.quantity) },
        ...(m.is_active && can("stock.adjust")
          ? [{ title: h("span", { class: "visually-hidden" }, "Actions"), class: "num", cell: (b) => h("button", { class: "link", onclick: () => adjust(b) }, "Adjust") }] : []),
      ], batches, { empty: "No batches yet. Receive stock to add one." })),
    h("section", {}, h("h2", {}, movements.count > 20 ? "Latest 20 movements" : "Movements"),
      table(movementColumns(false), movements.results, { empty: "No stock has moved yet." })));
}
