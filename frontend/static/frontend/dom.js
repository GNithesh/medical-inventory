// Small DOM helpers. Text always goes in as text nodes, never as HTML, so
// names and notes typed by people can't inject markup.

export function h(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props ?? {})) {
    if (value === undefined || value === null || value === false) continue;
    if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (key === "class") node.className = value;
    else if (key === "value") node.value = value;
    else node.setAttribute(key, value === true ? "" : value);
  }
  node.append(...children.flat(3).filter((c) => c !== null && c !== undefined && c !== false));
  return node;
}

export const number = (n) => Number(n).toLocaleString();

// A plain date such as an expiry has no time zone, so format it as UTC.
export const day = (iso) =>
  new Date(`${iso}T00:00:00Z`).toLocaleDateString(undefined, {
    day: "numeric", month: "short", year: "numeric", timeZone: "UTC",
  });

export const moment = (iso) =>
  new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });

let toastTimer;
export function toast(message) {
  const box = document.getElementById("toast");
  box.textContent = message;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (box.textContent = ""), 5000);
}

export function table(columns, rows, { empty, className = "" }) {
  if (!rows.length) return h("div", { class: "sheet empty" }, empty);
  return h("div", { class: "sheet" },
    h("table", { class: className },
      h("thead", {}, h("tr", {}, columns.map((c) => h("th", { class: c.class, scope: "col" }, c.title)))),
      h("tbody", {}, rows.map((row) =>
        h("tr", {}, columns.map((c) => h("td", { class: c.class }, c.cell(row))))))));
}

export function pager({ page, pageSize, count, go }) {
  const pages = Math.max(1, Math.ceil(count / pageSize));
  if (pages === 1) return null;
  return h("div", { class: "pager" },
    h("button", { class: "button", disabled: page <= 1, onclick: () => go(page - 1) }, "Previous"),
    h("span", {}, `Page ${page} of ${pages}`),
    h("button", { class: "button", disabled: page >= pages, onclick: () => go(page + 1) }, "Next"));
}

function control(field) {
  const common = {
    name: field.name, required: field.required, value: field.value ?? "",
    autocomplete: field.autocomplete ?? "off", oninput: field.oninput,
  };
  if (!field.options) {
    return h("input", { type: "text", ...common, min: field.min, maxlength: field.maxlength, ...(field.type && { type: field.type }) });
  }
  const select = h("select", common, field.options.map(([value, label]) => h("option", { value }, label)));
  if (field.value !== undefined && field.value !== null) select.value = field.value;
  return select;
}

// Build a form from field descriptions. `save` gets the values; if it throws an
// ApiError, each message is shown beside the field it belongs to.
export function form({ fields, submit, save, cancel }) {
  const problems = {};
  const general = h("p", { class: "problem", role: "alert", hidden: true });
  const build = (field) => {
    if (Array.isArray(field)) return h("div", { class: "pair" }, field.map(build));
    const input = control(field);
    const problem = h("span", { class: "problem", id: `problem-${field.name}`, hidden: true });
    problems[field.name] = { input, problem };
    return h("label", { class: "field" }, h("span", {}, field.label), input,
      field.help && h("small", {}, field.help), problem);
  };
  const button = h("button", { class: "button primary" }, submit);
  const node = h("form", {
    onsubmit: async (event) => {
      event.preventDefault();
      button.disabled = true;
      general.hidden = true;
      for (const { input, problem } of Object.values(problems)) {
        problem.hidden = true;
        input.removeAttribute("aria-invalid");
      }
      try {
        await save(Object.fromEntries(new FormData(node)));
      } catch (error) {
        const rest = [];
        for (const [name, messages] of Object.entries(error.fields ?? {})) {
          const text = [messages].flat().join(" ");
          if (!problems[name]) { rest.push(text); continue; }
          const { input, problem } = problems[name];
          problem.textContent = text;
          problem.hidden = false;
          input.setAttribute("aria-invalid", "true");
          input.setAttribute("aria-describedby", problem.id);
        }
        if (!error.fields) rest.push(error.message);
        general.textContent = rest.join(" ");
        general.hidden = !rest.length;
        node.querySelector("[aria-invalid]")?.focus();
      } finally {
        button.disabled = false;
      }
    },
  }, fields.map(build), general,
  h("div", { class: "form-actions" },
    cancel && h("button", { class: "button", type: "button", onclick: cancel }, "Cancel"), button));
  return node;
}

export function openForm({ title, intro, save, ...rest }) {
  const dialog = h("dialog", { "aria-label": title, onclose: () => dialog.remove() });
  dialog.append(form({
    ...rest,
    cancel: () => dialog.close(),
    save: async (values) => { await save(values); dialog.close(); },
  }));
  dialog.firstChild.prepend(h("h2", {}, title), ...(intro ? [h("p", { class: "quiet" }, intro)] : []));
  document.body.append(dialog);
  dialog.showModal();
}
