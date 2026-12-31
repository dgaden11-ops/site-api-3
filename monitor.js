"use strict";
const modes = {
  http: [
    "Прямой запрос HTTPS",
    "Только исходный HTML. При недоступности сайта выберите файл или вставьте HTML.",
  ],
  browser: [
    "Playwright · эксперимент",
    "Временный профиль Edge или Chrome. Исполняются скрипты страницы. Доступны только запросы GET к тому же домену без параметров. При ограничениях Windows вкладка может не открыться.",
  ],
  copy: ["Файл примера", "Сравнение с файлом examples/catalog.html, без обращения к интернету."],
  dom: [
    "Пример в панели",
    "Панель разбирает локальную копию сайта без запуска её скриптов. Это не проверка свежих данных в интернете.",
  ],
  paste: [
    "Файл или вставка HTML",
    "Только открытые страницы без личных данных. Скрипты из файла не запускаются.",
  ],
};
const baseUrl = "https://example.org/";
let tokenReview = "",
  jobs = {},
  busy = false,
  sequence = 0;
const selected = () => profiles.find((p) => p.id === el("target").value);
function imports(where, selector) {
  const box = el(where),
    select = el(selector);
  select.replaceChildren(...Object.entries(modes).map(([k, v]) => new Option(v[0], k)));
  const input = document.createElement("input"),
    area = document.createElement("textarea");
  input.type = "file";
  input.accept = ".html,.htm";
  input.ariaLabel = "Сохранённая страница";
  area.rows = 4;
  area.placeholder = "Вставьте HTML или скопированный фрагмент страницы";
  area.id = where + "Text";
  input.onchange = async () => {
    const f = input.files[0];
    if (!f) return;
    if (f.size > 3000000) {
      msg("Размер файла больше 3 МБ.");
      return;
    }
    area.value = await f.text();
  };
  area.onpaste = (e) => {
    const html = e.clipboardData.getData("text/html");
    if (html && !e.clipboardData.getData("text/plain").trim().startsWith("<")) {
      e.preventDefault();
      area.value = html;
    }
  };
  box.append(input, area);
  const hint = document.createElement("p");
  hint.className = "muted";
  if (selector === "how") select.after(hint);
  select.onchange = () => {
    box.hidden = select.value !== "paste";
    (selector === "mode" ? el("modehint") : hint).textContent = modes[select.value][1];
    if (selector === "mode") timerState();
  };
  if (selector === "how") select.value = "copy";
  select.onchange();
}
const labelMode = (k) => (k === "capture" ? "Браузер · опубликованный сайт" : modes[k]?.[0] || k);
const localTime = (v) =>
  v ? new Date(v).toLocaleString("ru-RU", { dateStyle: "short", timeStyle: "short" }) : "нет данных";
function timerState() {
  const key = el("target").value,
    j = jobs[key];
  el("saveTimer").disabled = !["http", "browser", "copy"].includes(el("mode").value);
  el("saveTimer").textContent = j ? "Изменить расписание" : "Включить";
  el("disableTimer").hidden = !j;
  let lines = [];
  if (j) {
    lines.push(labelMode(j.mode) + " · каждые " + j.minutes + " мин");
    lines.push(j.review ? "Пауза до рассмотрения изменений" : "Следующая попытка · " + localTime(j.next));
    if (j.last_ok)
      lines.push("Последняя успешная сверка · " + localTime(j.last_ok) + " · " + labelMode(j.last_ok_mode));
    if (j.result === "error")
      lines.push("Последняя попытка через " + labelMode(j.mode) + " · " + localTime(j.last) + " · " + j.note);
  } else lines.push("Проверка по расписанию выключена.");
  el("timerStatus").innerText = lines.join("\n");
}
async function loadTimers(sync = false) {
  const v = await api("/api/watch");
  jobs = v.jobs;
  const n = Object.keys(jobs).length,
    a = jobs.sample;
  const j = jobs[el("target").value];
  if (sync && j) {
    el("period").value = String(j.minutes);
    el("mode").value = j.mode;
    el("mode").onchange();
  }
  let summary = v.running ? "Фоновые задания · " + n : "Планировщик остановлен";
  if (a?.review) summary += " · Пример — есть изменения";
  if (a?.last_ok) summary += " · Пример — " + localTime(a.last_ok) + " · " + labelMode(a.last_ok_mode);
  if (a?.result === "error") summary += " · Ошибка канала «" + labelMode(a.mode) + "»";
  el("watchInfo").innerText = summary;
  timerState();
}
imports("importCheck", "mode");
imports("importCreate", "how");
function sanitize(raw) {
  if (!raw.trim() || new Blob([raw]).size > 3000000) throw Error("Нужен HTML до 3 МБ.");
  const tpl = document.createElement("template");
  tpl.innerHTML = raw;
  const root = tpl.content;
  root
    .querySelectorAll(
      "script,style,link,form,noscript,meta,iframe,embed,template,object,textarea,input,svg,base",
    )
    .forEach((n) => n.remove());
  for (const n of root.querySelectorAll("*")) {
    for (const a of [...n.attributes])
      if (!["class", "id", "href"].includes(a.name)) n.removeAttribute(a.name);
  }
  return "<html><body>" + tpl.innerHTML + "</body></html>";
}
async function prepare(mode, url, box) {
  if (mode === "dom") {
    if (url !== baseUrl) throw Error("Эта копия относится только к странице примера.");
    return sanitize((await api("/local-copy", {})).html);
  }
  if (mode === "paste") return sanitize(el(box + "Text").value);
  return "";
}
function append(parent, tag, text, cls = "") {
  const n = document.createElement(tag);
  n.textContent = text;
  n.className = cls;
  parent.append(n);
  return n;
}
function format(item) {
  if (!item) return "—";
  if (!item.name) return JSON.stringify(item);
  return [
    item.category,
    item.name,
    item.duration || item.detail,
    item.price,
    item.fields ? JSON.stringify(item.fields) : null,
    item.url,
  ]
    .filter(Boolean)
    .join(" · ");
}
async function historyView() {
  const k = el("target").value;
  if (!k) return;
  const seq = ++sequence;
  const r = await api("/api/" + k + "/history");
  if (seq !== sequence || k !== el("target").value) return;
  const p = selected();
  el("origin").textContent = p.url + " · " + p.count + " строк · " + p.rule;
  el("repeat").disabled = !p.task;
  el("undo").hidden = !r.backups;
  el("events").replaceChildren();
  if (!r.events.length) append(el("events"), "p", "Проверок ещё не было.", "muted");
  for (const v of r.events) {
    const a = append(el("events"), "article", "");
    append(a, "time", localTime(v.time) + " · " + labelMode(v.mode) + (v.background ? " · фон" : ""));
    append(a, "div", v.message, v.status === "error" ? "bad" : v.status === "ok" ? "good" : "");
  }
  el("pending").hidden = !r.pending;
  tokenReview = r.pending?.id || "";
  if (r.pending) {
    const d = r.pending.delta;
    el("delta").textContent =
      r.pending.source + " · различий " + d.total + " · новая версия содержит " + d.rows + " строк";
    el("changes").replaceChildren();
    for (const row of d.details) {
      const a = append(el("changes"), "article", "");
      append(
        a,
        "b",
        {
          added: "Добавлено",
          removed: "Удалено",
          changed: "Изменено",
          contacts: "Контакты",
          categories: "Разделы",
        }[row.type],
      );
      if (row.before) append(a, "div", "Было · " + format(row.before), "bad");
      if (row.after) append(a, "div", "Стало · " + format(row.after), "good");
    }
  }
}
function selectResource() {
  const p = selected();
  if (!p) return;
  el("mode").value = jobs[p.id]?.mode || (p.mode in modes ? p.mode : p.mode === "copy" ? "dom" : "http");
  el("mode").onchange();
  el("importCheckText").value = "";
  el("pending").hidden = true;
  el("undo").hidden = true;
  el("events").replaceChildren();
  el("period").value = String(jobs[p.id]?.minutes || 30);
  loadTimers().catch((e) => msg(e.message));
  historyView().catch((e) => msg(e.message));
}
el("target").onchange = () => {
  msg("");
  selectResource();
};
document.querySelector('nav [data-id="check"]').addEventListener("click", selectResource);
el("review").onclick = () => {
  el("target").value = el("sites").value;
  page("check");
  selectResource();
};
el("repeat").onclick = () => {
  const p = selected();
  if (!p?.task) return;
  el("url").value = p.url;
  el("task").value = p.task;
  el("key").value = p.id.slice(0, 33) + "_copy";
  el("reuse").checked = true;
  el("kind").value = "";
  el("how").value = el("mode").value;
  el("how").onchange();
  el("importCreateText").value = el("importCheckText").value;
  page("create");
};
async function verify(p, mode, auto = false) {
  if (busy) throw Error("Проверка уже выполняется.");
  busy = true;
  try {
    const html = await prepare(mode, p.url, "importCheck");
    const r = await api("/check", { key: p.id, mode, html });
    if (!auto || r.status === "review") msg(p.id + " · " + r.message);
    await loadTimers();
  } finally {
    busy = false;
    if (el("target").value === p.id) await historyView();
  }
}
for (const id of ["saveTimer", "disableTimer"])
  action(id, async () => {
    const key = el("target").value;
    await api("/watch", {
      key,
      enabled: id === "saveTimer" ? "yes" : "no",
      mode: el("mode").value,
      minutes: el("period").value,
    });
    await loadTimers(true);
    await historyView();
    msg(id === "saveTimer" ? "Расписание сохранено на компьютере." : "Расписание отключено.");
  });
loadTimers().catch((e) => msg(e.message));
setInterval(async () => {
  if (document.hidden || busy) return;
  try {
    await loadTimers();
    if (!el("check").hidden && !tokenReview) await historyView();
  } catch {
    el("watchInfo").textContent = "Нет связи с сервером.";
  }
}, 15000);
action("verify", () => verify(selected(), el("mode").value));
for (const act of ["accept", "reject", "undo"])
  action(act, async () => {
    const key = el("target").value;
    const r = await api("/decide", { key, action: act, id: tokenReview });
    await load(key);
    await loadTimers();
    await historyView();
    msg(r.message);
  });
action("build", async () => {
  const b = {
    kind: el("kind").value,
    key: el("key").value,
    url: el("url").value.trim(),
    task: el("task").value,
    mode: el("how").value,
    reuse: el("reuse").checked ? "yes" : "no",
  };
  b.html = await prepare(b.mode, b.url, "importCreate");
  const p = await api("/create", b);
  await load(p.id);
  page("catalog");
  msg("Готово · " + p.rule + " · " + p.url + " · строк " + p.count);
});
