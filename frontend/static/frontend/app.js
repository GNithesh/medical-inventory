import { api } from "./api.js";
import { form, h, openForm, toast } from "./dom.js";
import { auditView, movementsView, usersView } from "./records.js";
import { medicineView, stockView } from "./stock.js";

const root = document.getElementById("app");
let session = null;

// Hiding a link is only a convenience. The API checks the role on every request.
const PAGES = [
  { hash: "#/", label: "Stock", needs: "inventory.view", view: stockView },
  { hash: "#/movements", label: "Movements", needs: "inventory.view", view: movementsView },
  { hash: "#/audit", label: "Audit trail", needs: "audit.view", view: auditView },
  { hash: "#/users", label: "Staff accounts", needs: "user.manage", view: usersView },
];

function signIn() {
  session = null;
  const node = form({
    submit: "Sign in",
    fields: [
      { name: "username", label: "Username", required: true, autocomplete: "username" },
      { name: "password", label: "Password", type: "password", required: true, autocomplete: "current-password" },
    ],
    save: async (values) => { start(await api.post("auth/login/", values)); },
  });
  node.prepend(h("h1", {}, "Medical Inventory"));
  root.replaceChildren(h("main", { class: "signin", style: "max-width:none" }, node));
  node.querySelector("input").focus();
}

function changePassword() {
  openForm({
    title: "Change password", submit: "Change password",
    fields: [
      { name: "current_password", label: "Current password", type: "password", required: true, autocomplete: "current-password" },
      { name: "password", label: "New password", type: "password", required: true, autocomplete: "new-password" },
    ],
    save: async (values) => { await api.post("auth/password/", values); toast("Password changed"); },
  });
}

function start(user) {
  session = { user, can: (capability) => user.capabilities.includes(capability) };
  root.replaceChildren(h("div", { class: "frame" },
    h("header", { class: "side" },
      h("div", { class: "brand" }, "Medical Inventory"),
      h("nav", { "aria-label": "Main" }, PAGES.filter((p) => session.can(p.needs)).map((p) => h("a", { href: p.hash }, p.label))),
      h("div", { class: "who" }, h("div", {}, user.name), h("div", { class: "role" }, user.role_label),
        h("button", { class: "link", onclick: changePassword }, "Change password"),
        h("button", {
          class: "link",
          onclick: async () => {
            try { await api.post("auth/logout/"); location.hash = "#/"; signIn(); } catch (error) { toast(error.message); }
          },
        }, "Sign out"))),
    h("main", {})));
  route();
}

async function route() {
  if (!session) return;
  document.querySelector("dialog")?.close();
  const hash = location.hash || "#/";
  const medicine = hash.match(/^#\/medicines\/(\d+)$/);
  const page = medicine ? PAGES[0] : PAGES.find((p) => p.hash === hash && session.can(p.needs)) ?? PAGES[0];
  for (const link of document.querySelectorAll(".side nav a")) {
    if (link.getAttribute("href") === page.hash) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  // Each navigation draws into its own element, so a slow page that finishes
  // late can't overwrite the one opened after it.
  const main = h("main", {});
  document.querySelector(".frame > main").replaceWith(main);
  try {
    await (medicine ? medicineView(main, session, medicine[1]) : page.view(main, session));
  } catch (error) {
    if (error.status === 401 || error.status === 403) {
      // The session may have ended, or the role may have changed.
      try { start(await api.get("auth/me/")); location.hash = "#/"; } catch { signIn(); }
      return;
    }
    main.replaceChildren(
      h("div", { class: "head" }, h("h1", {}, error.status === 404 ? "This medicine doesn't exist" : "This page didn't load")),
      h("p", {}, error.status === 404 ? "Go back to the stock list to find it." : error.message));
  }
}

window.addEventListener("hashchange", route);
api.get("auth/me/").then(start, signIn);
