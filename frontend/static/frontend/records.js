// Movements, audit trail and staff accounts.
import { api } from "./api.js";
import { h, moment, openForm, pager, table, toast } from "./dom.js";
import { movementColumns } from "./stock.js";

const ROLES = [
  ["admin", "Administrator"], ["manager", "Inventory manager"],
  ["pharmacist", "Pharmacist"], ["auditor", "Auditor"],
];
const ACTIONS = {
  "stock.receive": "Stock received", "stock.issue": "Stock issued", "stock.adjust": "Stock adjusted",
  "medicine.created": "Medicine added", "medicine.updated": "Medicine edited",
  "medicine.archived": "Medicine archived", "medicine.restored": "Medicine restored",
  "category.created": "Category added", "user.created": "Account added", "user.updated": "Account edited",
  "auth.login": "Signed in", "auth.logout": "Signed out", "auth.login_failed": "Failed sign-in",
  "auth.token_issued": "API token requested", "access.denied": "Access refused",
};

// A page with filters above a paged table.
async function listView(main, { heading, path, filters, columns, empty }) {
  const query = { page: 1 };
  const results = h("div", { "aria-live": "polite" });
  let latest = 0;
  async function load() {
    const ticket = ++latest;
    const data = await api.get(path, { ...query, page_size: 25 });
    if (ticket !== latest) return;
    results.replaceChildren(
      table(columns, data.results, { empty }),
      pager({ page: query.page, pageSize: 25, count: data.count, go: (page) => { query.page = page; refresh(); } }) ?? "");
  }
  const refresh = () => load().catch((error) => toast(error.fields ? Object.values(error.fields).flat().join(" ") : error.message));
  main.replaceChildren(
    h("div", { class: "head" }, h("h1", {}, heading)),
    h("div", { class: "filters" }, filters.map((f) => {
      const onchange = (event) => { query[f.name] = event.target.value.trim(); query.page = 1; refresh(); };
      return h("label", {}, f.label, f.options
        ? h("select", { onchange }, f.options.map(([value, label]) => h("option", { value }, label)))
        : h("input", { type: f.type ?? "text", onchange }));
    })),
    results);
  await load();
}

export const movementsView = (main) => listView(main, {
  heading: "Stock movements", path: "movements/", empty: "No movements match.",
  columns: movementColumns(true),
  filters: [{ name: "kind", label: "Type", options: [["", "All types"], ["receive", "Received"], ["issue", "Issued"], ["adjust", "Adjusted"]] }],
});

const blank = (value) => value === null || value === "";

// "shelf: B2" for a new value, "shelf: B2 to B3" for an edit.
const changeList = (changes) => Object.entries(changes)
  .filter(([, c]) => !(blank(c.from) && blank(c.to)))
  .map(([field, c]) => {
    const to = blank(c.to) ? "empty" : c.to;
    return h("li", {}, `${field.replaceAll("_", " ")}: ${blank(c.from) ? to : `${c.from} to ${to}`}`);
  });

export const auditView = (main) => listView(main, {
  heading: "Audit trail", path: "audit/", empty: "No events match these filters.",
  filters: [
    { name: "action", label: "Event", options: [["", "All events"], ...Object.entries(ACTIONS)] },
    { name: "username", label: "Username" },
    { name: "date_from", label: "From", type: "date" },
    { name: "date_to", label: "To", type: "date" },
  ],
  columns: [
    { title: "When", class: "nowrap top", cell: (e) => moment(e.timestamp) },
    { title: "Who", class: "top", cell: (e) => [h("span", { class: "name" }, e.actor.username), e.actor.ip && h("small", {}, e.actor.ip)] },
    { title: "Event", class: "nowrap top", cell: (e) => ACTIONS[e.action] ?? e.action },
    { title: "Details", class: "top", cell: (e) => [e.summary, h("ul", { class: "changes" }, changeList(e.changes))] },
  ],
});

export async function usersView(main) {
  const reload = () => usersView(main);
  const { results } = await api.get("users/", { page_size: 100 });
  const edit = (user) => openForm({
    title: user ? `Edit ${user.username}` : "Add account",
    submit: user ? "Save changes" : "Add account",
    fields: [
      ...(user ? [] : [{ name: "username", label: "Username", required: true, maxlength: 150 }]),
      [{ name: "first_name", label: "First name", value: user?.first_name, maxlength: 150 },
       { name: "last_name", label: "Last name", value: user?.last_name, maxlength: 150 }],
      { name: "email", label: "Email", type: "email", value: user?.email },
      { name: "role", label: "Role", value: user?.role ?? "auditor", options: ROLES },
      ...(user ? [{ name: "is_active", label: "Access", value: String(user.is_active), options: [["true", "Can sign in"], ["false", "Deactivated"]] }] : []),
      { name: "password", label: user ? "New password" : "Starting password", type: "password", required: !user,
        autocomplete: "new-password", help: user ? "Leave empty to keep the current one" : "At least 8 characters" },
    ],
    save: async ({ password, ...values }) => {
      if (password) values.password = password;
      if (user) await api.patch(`users/${user.id}/`, values);
      else await api.post("users/", values);
      toast(user ? "Changes saved" : "Account added");
      await reload();
    },
  });
  main.replaceChildren(
    h("div", { class: "head" }, h("h1", {}, "Staff accounts"),
      h("button", { class: "button primary", onclick: () => edit(null) }, "Add account")),
    table([
      { title: "Username", cell: (u) => [h("span", { class: "name" }, u.username), h("small", {}, `${u.first_name} ${u.last_name}`.trim())] },
      { title: "Role", cell: (u) => u.role_label },
      { title: "Access", cell: (u) => (u.is_active ? "Can sign in" : h("span", { class: "state bad" }, "Deactivated")) },
      { title: "Last sign-in", cell: (u) => (u.last_login ? moment(u.last_login) : "Never") },
      { title: h("span", { class: "visually-hidden" }, "Actions"), class: "num", cell: (u) => h("button", { class: "link", onclick: () => edit(u), "aria-label": `Edit ${u.username}` }, "Edit") },
    ], results, { empty: "No accounts." }));
}
