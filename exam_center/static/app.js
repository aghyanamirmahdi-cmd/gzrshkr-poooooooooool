/* مرکز آزمون — مینی‌اپ تلگرام (HTML + JS خالص، بدون نیاز به build)
   همه‌ی متن‌ها با textContent رندر می‌شوند (el())؛ بنابراین حتی اگر متن سوال حاوی HTML باشد اجرا نمی‌شود (ضد XSS). */
"use strict";

const tg = window.Telegram && window.Telegram.WebApp;
const BASE = location.pathname.endsWith("/") ? location.pathname : location.pathname + "/";
const API = BASE + "api";
const root = document.getElementById("app");
const FA = "۰۱۲۳۴۵۶۷۸۹";
const fa = (n) => String(n).replace(/\d/g, (d) => FA[d]);
// فصل ۹۹ مخصوص سوال‌هایی است که با فایلِ «آزمون جامع» وارد می‌شوند
// کلید فصل: فیزیولوژی ۱ تا ۸۵، آناتومی از ۱۰۱، بیوشیمی از ۲۰۱ (مطابق catalog.py)
const COURSE_KEYS = [[1500, "زمین‌شناسی"], [1400, "زیست‌شناسی"], [1300, "فیزیک"], [1200, "شیمی"], [1100, "ریاضی"], [800, "جنین‌شناسی"], [700, "بافت‌شناسی"], [600, "انگل‌شناسی"], [500, "قارچ‌شناسی"], [400, "ویروس‌شناسی"], [300, "باکتری‌شناسی"], [200, "بیوشیمی"], [100, "آناتومی"], [0, "فیزیولوژی"]];
const chName = (n) => { if (n === 99) return "آزمون جامع";
  for (const s of (S.meta && S.meta.catalog.subjects) || []) for (const u of s.units) for (const c of u.chapters)
    if (c.no === n && c.grade) return s.name + " فصل " + fa(c.num) + " " + c.grade;
  const [off, name] = COURSE_KEYS.find(([o]) => n > o); return name + " " + fa(n - off); };
const mmss = (s) => { s = Math.max(0, Math.round(s)); return fa(String(Math.floor(s / 60)).padStart(2, "0") + ":" + String(s % 60).padStart(2, "0")); };

/* ---------- ابزار ساخت DOM ---------- */
function el(tag, attrs, ...kids) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") n.className = v;
    else if (k.startsWith("on") && typeof v === "function") n.addEventListener(k.slice(2), v);
    else if (k === "style" && typeof v === "object") Object.entries(v).forEach(([p, x]) => p.startsWith("--") ? n.style.setProperty(p, x) : (n.style[p] = x));
    else n.setAttribute(k, v === true ? "" : v);
  }
  const add = (c) => {
    if (c === null || c === undefined || c === false) return;
    if (Array.isArray(c)) c.forEach(add);
    else n.appendChild(c instanceof Node ? c : document.createTextNode(String(c)));
  };
  kids.forEach(add);
  return n;
}
function mount(...nodes) { root.replaceChildren(...nodes.filter((n) => n || n === 0)); window.scrollTo(0, 0); }
function toast(msg, ms = 2600) {
  const t = document.getElementById("toast");
  t.textContent = msg; t.hidden = false;
  clearTimeout(toast._t); toast._t = setTimeout(() => (t.hidden = true), ms);
}
const haptic = (k) => { try { tg.HapticFeedback[k === "ok" ? "notificationOccurred" : "selectionChanged"](k === "ok" ? "success" : undefined); } catch (e) {} };

// بازسازی همان صفحه بدون پرش: اسکرول صفحه و ردیف‌های افقی حفظ می‌شود
function rerender(render) {
  const y = window.scrollY, xs = [...root.querySelectorAll(".chips")].map((c) => c.scrollLeft);
  render();
  root.querySelectorAll(".chips").forEach((c, i) => { c.scrollLeft = xs[i] || 0; });
  window.scrollTo(0, y);
}

/* ---------- ارتباط با API (احراز هویت با initData در هدر) ---------- */
async function api(method, path, body, opts = {}) {
  const headers = { Authorization: "tma " + (tg ? tg.initData : "") };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  let res;
  try {
    res = await fetch(API + path, { method, headers, cache: "no-store", keepalive: !!opts.keepalive,
      body: body !== undefined ? JSON.stringify(body) : undefined });
  } catch (e) { const err = new Error("ارتباط با سرور برقرار نشد"); err.network = true; throw err; }
  let data = null;
  try { data = await res.json(); } catch (e) {}
  if (!res.ok) {
    const err = new Error((data && data.error && data.error.message) || "خطای ناشناخته");
    err.status = res.status; err.code = data && data.error && data.error.code;
    throw err;
  }
  return data;
}

/* ---------- وضعیت برنامه ---------- */
const S = { meta: null, exams: [], history: [], fChapter: null, fCount: null, custom: { chapters: [], count: 20, difficulty: null, unseen: false },
  practice: false, negative: false };
let E = null;   // آزمون در جریان

function fatal(msg, retry) {
  mount(el("div", { class: "center" }, el("h2", {}, "⚠️ " + msg),
    retry && el("button", { class: "btn", onclick: () => { mount(el("div", { class: "center muted" }, "در حال بارگذاری…")); retry(); } }, "تلاش دوباره")));
}

/* =====================================================================
   صفحه‌ی اصلی: لیست آزمون
   ===================================================================== */
async function loadHome() {
  closeSheet();
  cleanupExam();
  try {
    const [meta, ex, hist] = await Promise.all([api("GET", "/meta"), api("GET", "/exams"), api("GET", "/attempts?limit=8")]);
    S.meta = meta; S.exams = ex.exams; S.history = hist.attempts;
  } catch (e) { return fatal(e.message, loadHome); }
  renderHome();
}

function renderHome() {
  const m = S.meta, st = m.stats;
  const nodes = [];
  nodes.push(el("div", { class: "hero" },
    el("div", { class: "row between" }, el("h1", {}, "📖 مرکز آزمون"), el("span", { class: "pill" }, "🪙 " + fa(st.coins))),
    el("div", { class: "hero-sub" }, "کلبه‌ی مطالعه در دل جنگل 🌿")));
  nodes.push(el("div", { class: "card row" },
    el("div", { class: "stat" }, el("b", {}, fa(st.total_attempts)), el("span", { class: "muted" }, "آزمون")),
    el("div", { class: "stat" }, el("b", {}, fa(st.total_questions)), el("span", { class: "muted" }, "سوال")),
    el("div", { class: "stat" }, el("b", {}, st.total_questions ? fa(Math.round(st.total_correct / st.total_questions * 100)) + "٪" : "—"), el("span", { class: "muted" }, "دقت")),
    el("div", { class: "stat" }, el("b", {}, fa(Math.round(st.best_percent)) + "٪"), el("span", { class: "muted" }, "بهترین"))));

  if (m.education) {
    const ed = m.education;
    nodes.push(el("div", { class: "card" },
      el("b", {}, "🎓 " + (ed.title ? "رشته‌ی تو: " + ed.title : "رشته‌ات ثبت نشده")),
      el("div", { class: "muted" }, !ed.title || !ed.level
        ? "از ربات: تنظیمات ← پروفایل من ← مقطع و رشته"
        : m.catalog.track === "konkur" ? "بانک تست کنکور تجربی • ضرایب: " + Object.entries(m.catalog.coefficients).map(([n, c]) => n + " " + fa(c)).join("، ")
        : ed.major === "medicine" ? "محتوای مرکز آزمون برای رشته‌ی توست."
        : "آزمون‌های فعلی مخصوص رشته‌ی پزشکی‌اند؛ همه برایت باز هستند.")));
  }

  if (m.catalog.track === "konkur") {
    nodes.push(el("div", { class: "card row between" },
      el("div", { class: "grow" }, el("b", {}, "🎯 آزمون جامع کنکور"), el("div", { class: "muted" }, "۳۶ سوال به نسبت ضرایب")),
      el("button", { class: "btn", onclick: () => start({ mock: true, count: 36 }) }, "شروع")));
  }

  if (m.active_attempt) {
    nodes.push(el("div", { class: "card banner row between" },
      el("div", { class: "grow" }, el("b", {}, "آزمون نیمه‌تمام داری"), el("div", { class: "muted" }, m.active_attempt.title)),
      !m.active_attempt.fixed && el("button", { class: "btn ghost", onclick: () => confirmCancel(m.active_attempt.id, m.active_attempt.is_practice) }, "لغو"),
      el("button", { class: "btn", onclick: () => resume(m.active_attempt.id) }, "ادامه")));
  }

  nodes.push(el("div", { class: "card row between" },
    el("div", { class: "grow" }, el("b", {}, "🏆 رتبه‌بندی هفتگی"), el("div", { class: "muted" }, "بر اساس سکه‌های این هفته • بدون نام")),
    el("button", { class: "btn", onclick: openLeaderboard }, "دیدن")));

  if (st.total_attempts) {
    nodes.push(el("div", { class: "card row between" },
      el("div", { class: "grow" }, el("b", {}, "📊 تحلیل عملکرد من"), el("div", { class: "muted" }, "فصل‌ها و مبحث‌های قوی و ضعیف")),
      el("button", { class: "btn", onclick: openAnalysis }, "دیدن")));
  }

  if (m.mistakes_count) {
    nodes.push(el("div", { class: "card row between" },
      el("div", { class: "grow" }, el("b", {}, "🔁 مرور غلط‌های من"),
        el("div", { class: "muted" }, fa(m.mistakes_count) + " سوال • هر بار حداکثر ۲۰ تا • بدون سکه")),
      el("button", { class: "btn", onclick: () => start({ mistakes: true }) }, "شروع")));
  }

  if (m.marked_count) {
    nodes.push(el("div", { class: "card row between" },
      el("div", { class: "grow" }, el("b", {}, "★ مرور علامت‌دارها"),
        el("div", { class: "muted" }, fa(m.marked_count) + " سوال • هر بار حداکثر ۲۰ تا • بدون سکه")),
      el("button", { class: "btn", onclick: () => start({ marked: true }) }, "شروع")));
  }

  if (m.chapter_stats.length) {
    nodes.push(el("h2", {}, "عملکرد من در فصل‌ها"));
    nodes.push(el("div", { class: "card" }, m.chapter_stats.map((c) => {
      const pct = Math.round(c.correct / c.answered * 100);
      return el("div", { class: "chstat" },
        el("div", { class: "row between" }, el("span", {}, chName(c.chapter_no)),
          el("span", { class: "muted" }, fa(pct) + "٪ از " + fa(c.answered) + " پاسخ")),
        el("div", { class: "bar" }, el("i", { style: { width: pct + "%" } })));
    })));
  }

  nodes.push(el("div", { class: "card row between" },
    el("div", { class: "grow" }, el("b", {}, "📚 درس‌ها و سرفصل‌ها"), el("div", { class: "muted" }, "رشته‌ی " + m.catalog.field + " • " + m.catalog.subjects.map((x) => x.name).join("، "))),
    el("button", { class: "btn", onclick: openCourses }, "دیدن")));

  // فیلترها
  nodes.push(el("h2", {}, "آزمون‌های آماده"));
  nodes.push(el("div", { class: "chips" },
    chip("همه‌ی فصل‌ها", S.fChapter === null, () => { S.fChapter = null; rerender(renderHome); }),
    m.chapters.map((c) => chip(chName(c.chapter_no), S.fChapter === c.chapter_no, () => { S.fChapter = c.chapter_no; rerender(renderHome); }))));
  const counts = [...new Set(S.exams.map((x) => x.question_count))].sort((a, b) => a - b);
  nodes.push(el("div", { class: "chips" },
    chip("هر تعداد", S.fCount === null, () => { S.fCount = null; rerender(renderHome); }),
    counts.map((c) => chip(fa(c) + " سوال", S.fCount === c, () => { S.fCount = c; rerender(renderHome); }))));

  const list = S.exams.filter((x) => (S.fChapter === null || x.chapter_no === S.fChapter) && (S.fCount === null || x.question_count === S.fCount));
  if (!list.length) nodes.push(el("div", { class: "card muted" }, "آزمونی با این فیلتر پیدا نشد. می‌توانی پایین‌تر «آزمون دلخواه» بسازی."));
  list.forEach((x) => nodes.push(el("div", { class: "card exam-card", onclick: () => confirmStart(x) },
    el("div", { class: "row between" }, el("b", {}, x.title), x.my_best !== null && el("span", { class: "pill" }, "بهترین: " + fa(Math.round(x.my_best)) + "٪")),
    el("div", { class: "muted" }, fa(Math.min(x.question_count, x.pool)) + " سوال • " + fa(Math.round(examSeconds(x) / 60)) + " دقیقه" +
      (x.pool < x.question_count ? " (فقط " + fa(x.pool) + " سوال موجود است)" : "") + (x.my_tries ? " • " + fa(x.my_tries) + " بار شرکت" : "")))));

  // آزمون دلخواه
  const cu = S.custom;
  cu.chapters = cu.chapters.filter((n) => m.chapters.some((c) => c.chapter_no === n));
  const pickBtn = el("button", { class: "picker", onclick: () => pickChapters(pickBtn) }, chaptersLabel());
  nodes.push(el("h2", {}, "ساخت آزمون دلخواه"));
  nodes.push(el("div", { class: "card" }, pickBtn,
    el("div", { class: "chips" }, m.count_options.map((c) => chip(fa(c), cu.count === c, () => { cu.count = c; rerender(renderHome); }))),
    el("div", { class: "chips" }, [[null, "همه‌ی سطح‌ها"], [1, "آسان"], [2, "متوسط"], [3, "سخت"]].map(([v, l]) =>
      chip(l, cu.difficulty === v, () => { cu.difficulty = v; rerender(renderHome); }))),
    el("div", { class: "chips" }, chip("🆕 فقط ندیده‌ها (" + fa(m.unseen_count) + ")", cu.unseen, () => { cu.unseen = !cu.unseen; rerender(renderHome); })),
    modeControls(() => rerender(renderHome)),
    el("button", { class: "btn block", onclick: () => start({ difficulty: cu.difficulty, chapter_nos: cu.chapters, count: cu.count, unseen: cu.unseen, ...modes() }) }, S.practice ? "شروع تمرین" : "شروع آزمون دلخواه"),
    !S.practice && el("div", { class: "muted", style: { marginTop: "6px" } }, "زمان: هر سوال حدود " + fa(Math.round(m.seconds_per_question)) + " ثانیه")));

  const exams = S.history.filter((a) => !a.is_practice);
  if (exams.length > 1) {
    nodes.push(el("h2", {}, "روند نمره‌های اخیر"));
    nodes.push(el("div", { class: "card trend" }, [...exams].reverse().map((a) => {
      const pct = Math.round(a.score_percent);
      return el("button", { class: "col", "aria-label": a.title + "، " + fa(pct) + " درصد", onclick: () => openResult(a.id) },
        el("span", {}, fa(pct)), el("i", { style: { height: Math.max(3, pct * 0.8) + "px" } }));
    })));
  }

  if (S.history.length) {
    nodes.push(el("h2", {}, "آزمون‌های اخیر"));
    S.history.forEach((a) => nodes.push(el("div", { class: "card exam-card row between", onclick: () => openResult(a.id) },
      el("div", { class: "grow" }, el("b", {}, (a.is_practice ? "📖 " : "") + a.title), el("div", { class: "muted" }, dateFa(a.finished_at) + " • " + fa(a.correct_count) + "/" + fa(a.total_questions) + " درست")),
      el("span", { class: "pill" }, fa(Math.round(a.score_percent)) + "٪"))));
  }
  mount(...nodes);
  if (tg) { tg.BackButton.hide(); }
}
const chip = (label, on, fn) => el("button", { class: "chip" + (on ? " on" : ""), onclick: fn }, label);
function dateFa(ts) { try { return new Date(ts * 1000).toLocaleDateString("fa-IR-u-ca-persian", { timeZone: "Asia/Tehran" }); } catch (e) { return ""; } }

/* ---------- انتخاب چند فصل برای آزمون دلخواه ---------- */
function chaptersLabel() {
  const list = [...S.custom.chapters].sort((a, b) => a - b);
  if (!list.length) return "همه‌ی فصل‌ها ▾";
  return (list.length <= 3 ? list.map(chName).join("، ") : fa(list.length) + " فصل انتخاب شده") + " ▾";
}
function pickChapters(button) {
  const cu = S.custom, rows = [];
  const badges = [];
  const paint = () => {
    badges.forEach(([nos, tag]) => {
      const n = nos.filter((x) => cu.chapters.includes(x)).length;
      tag.textContent = n ? fa(n) + " انتخاب" : fa(nos.length) + " فصل";
    });
    rows.forEach(([n, b]) => {
      const on = n === null ? !cu.chapters.length : cu.chapters.includes(n);
      b.classList.toggle("sel", on); b.setAttribute("aria-pressed", String(on));
    });
    button.textContent = chaptersLabel();
  };
  const row = (n, label) => {
    const b = el("button", { class: "opt", onclick: () => {
      if (n === null) cu.chapters = [];
      else cu.chapters = cu.chapters.includes(n) ? cu.chapters.filter((x) => x !== n) : [...cu.chapters, n];
      haptic("sel"); paint();
    } }, el("span", { class: "grow" }, label));
    rows.push([n, b]);
    return b;
  };
  openSheet(el("div", {}, el("h2", {}, "کدام فصل‌ها؟"),
    el("div", { class: "muted" }, "می‌توانی چند فصل را با هم انتخاب کنی."),
    row(null, "همه‌ی فصل‌ها"),
    S.meta.catalog.subjects.map((s) => s.units.map((u) => {
      const have = S.meta.chapters.filter((c) => u.chapters.some((x) => x.no === c.chapter_no));
      if (!have.length) return false;
      const nos = have.map((c) => c.chapter_no), tag = el("span", { class: "tag" });
      badges.push([nos, tag]);
      return el("details", { class: "card unit", open: nos.some((x) => cu.chapters.includes(x)) },
        el("summary", {}, el("b", { class: "grow" }, s.name + " — " + u.title), tag),
        el("div", { class: "chgrid" }, have.map((c) => row(c.chapter_no, chName(c.chapter_no) + ": " + c.chapter_title + " (" + fa(c.question_count) + ")"))));
    })),
    el("div", { class: "sheet-foot" }, el("button", { class: "btn block", onclick: closeSheet }, "تأیید"))));
  paint();
}

/* ---------- رتبه‌بندی هفتگی ---------- */
async function openLeaderboard() {
  let d;
  const screen = root.firstChild;
  try { d = await api("GET", "/leaderboard"); } catch (e) { return toast(e.message); }
  if (E || root.firstChild !== screen) return;      // کاربر در این فاصله صفحه را عوض کرده است
  const row = (x) => el("div", { class: "lbrow row between" + (x.me ? " me" : "") },
    el("b", {}, ["🥇", "🥈", "🥉"][x.rank - 1] || fa(x.rank)),
    el("span", { class: "grow" }, x.me ? "تو" : "کاربر ناشناس"),
    el("span", {}, "🪙 " + fa(x.coins)));
  openSheet(el("div", {}, el("h2", {}, "🏆 رتبه‌بندی این هفته"),
    el("div", { class: "muted" }, fa(d.players) + " نفر • " + fa(d.days_left) + " روز تا شروع هفته‌ی بعد (شنبه)"),
    d.top.length ? d.top.map(row) : el("div", { class: "card muted" }, "این هفته هنوز کسی سکه نگرفته است."),
    d.me && !d.top.some((x) => x.me) && [el("div", { class: "muted" }, "رتبه‌ی تو"), row(d.me)],
    !d.me && el("p", { class: "muted" }, "تو هنوز این هفته سکه نگرفته‌ای."),
    el("button", { class: "btn ghost block", onclick: closeSheet }, "بستن")));
}

/* ---------- درس‌ها و سرفصل‌ها ---------- */
document.addEventListener("toggle", (e) => {
  const d = e.target;
  if (d.open && d.classList.contains("unit")) d.parentNode.querySelectorAll("details.unit[open]").forEach((o) => { if (o !== d) o.open = false; });
}, true);

function openCourses() {
  const cat = S.meta.catalog;
  openSheet(el("div", {}, el("h2", {}, "📚 رشته‌ی " + cat.field),
    el("div", { class: "chips" }, cat.contexts.map((c) => el("span", { class: "chip" + (c.active ? " on" : "") }, c.title + (c.active ? "" : " (به‌زودی)")))),
    cat.groups.map((g) => [el("h3", {}, g.title), el("div", { class: "chips", style: { flexWrap: "wrap" } },
      g.courses.map((name) => cat.subjects.some((s) => s.name === name)
        ? el("button", { class: "chip on", onclick: () => openUnits(name) }, name + " ←")
        : el("span", { class: "chip", style: { opacity: ".5" } }, name)))]),
    el("p", { class: "muted" }, "درس‌های کم‌رنگ به‌زودی فعال می‌شوند."),
    el("button", { class: "btn ghost block", onclick: closeSheet }, "بستن")));
}
function openUnits(name) {
  const subject = S.meta.catalog.subjects.find((s) => s.name === name), count = new Map(S.meta.chapters.map((c) => [c.chapter_no, c.question_count]));
  const run = (nos) => { closeSheet(); start({ chapter_nos: nos, count: 20, ...modes() }); };
  openSheet(el("div", {}, el("h2", {}, subject.name), el("div", { class: "muted" }, subject.book),
    modeControls(() => openUnits(name)),
    subject.units.map((u) => {
      const have = u.chapters.map((c) => c.no).filter((n) => count.has(n));
      const total = have.reduce((s, n) => s + count.get(n), 0);
      return el("details", { class: "card unit" },
        el("summary", {}, el("div", { class: "grow" }, el("b", {}, u.chapters[0].grade ? u.title : "بخش " + fa(u.no) + ": " + u.title), el("div", { class: "muted" }, total ? fa(total) + " سوال" : "هنوز سوالی ندارد"))),
        total >= 3 && el("button", { class: "btn block", onclick: () => run(have) }, "آزمون از کل این بخش"),
        el("div", { class: "chgrid" }, u.chapters.map((c) => el("button", { class: "opt", disabled: (count.get(c.no) || 0) < 3, onclick: () => run([c.no]) },
          el("span", { class: "no" }, fa(c.num)), el("span", { class: "grow" }, c.title), el("span", { class: "tag" }, fa(count.get(c.no) || 0))))));
    }),
    el("button", { class: "btn ghost block", onclick: openCourses }, "بازگشت به درس‌ها")));
}

/* ---------- تحلیل عملکرد ---------- */
async function openAnalysis() {
  let d;
  const screen = root.firstChild;
  try { d = (await api("GET", "/analysis")).analysis; } catch (e) { return toast(e.message); }
  if (E || root.firstChild !== screen) return;
  if (!d) return toast("هنوز آزمون تمام‌شده‌ای نداری");
  const pctText = (v) => (v === null ? "—" : fa(Math.round(v)) + "٪");
  const bar = (name, x) => el("div", { class: "chstat" },
    el("div", { class: "row between" }, el("span", {}, name), el("span", { class: "muted" }, fa(x.correct) + " درست از " + fa(x.answered))),
    el("div", { class: "bar" }, el("i", { style: { width: x.pct + "%" } })));
  const list = (title, items) => items.length > 0 && [el("h3", {}, title), el("div", { class: "card" }, items)];
  // تمرین روی ضعیف‌ترین فصل‌هایی که هنوز سوال فعال دارند
  const weak = d.weak.map((c) => c.chapter_no).filter((n) => S.meta.chapters.some((c) => c.chapter_no === n)).slice(0, 3);
  openSheet(el("div", {}, el("h2", {}, "📊 تحلیل عملکرد من"),
    el("div", { class: "kpis" },
      el("div", { class: "kpi" }, el("b", {}, pctText(d.avg_score)), "میانگین نمره"),
      el("div", { class: "kpi" }, el("b", {}, pctText(d.accuracy)), "پاسخ درست"),
      el("div", { class: "kpi" }, el("b", {}, d.sec_per_question === null ? "—" : fa(d.sec_per_question)), "ثانیه هر سوال")),
    d.trend && el("p", {}, "میانگین " + fa(d.trend.size) + " آزمون اخیر " + fa(d.trend.recent) + "٪، پیش از آن " + fa(d.trend.previous) + "٪"),
    list("نیازمند مرور", d.weak.slice(0, 5).map((c) => bar(chName(c.chapter_no), c))),
    list("مبحث‌های ضعیف", d.weak_topics.map((t) => bar(chName(t.chapter_no) + " • " + t.topic, t))),
    list("مسلط هستی", d.strong.slice(0, 5).map((c) => bar(chName(c.chapter_no), c))),
    !d.weak.length && !d.strong.length && el("p", { class: "muted" }, "برای تشخیص قوت و ضعف، حداقل ۵ سوال از یک فصل پاسخ بده."),
    weak.length > 0 && el("button", { class: "btn block", onclick: () => { closeSheet(); start({ chapter_nos: weak, count: 20, practice: true }); } }, "تمرین ۲۰ سوال از فصل‌های ضعیف"),
    el("p", { class: "muted" }, "گزارش PDF همین تحلیل: در ربات «آمار من» ← «دریافت گزارش کامل»."),
    el("button", { class: "btn ghost block", onclick: closeSheet }, "بستن")));
}

/* ---------- لغو آزمون نیمه‌تمام ---------- */
function confirmCancel(id, practice) {
  const left = S.meta ? S.meta.cancels_left : null;
  const blocked = !practice && left === 0;
  openSheet(el("div", {}, el("h2", {}, blocked ? "امروز دیگر نمی‌توانی لغو کنی" : "آزمون لغو شود؟"),
    el("p", {}, blocked ? "سقف لغو امروز پر شده است. می‌توانی آزمون را ادامه بدهی و تمامش کنی."
      : "پاسخ‌های این آزمون پاک می‌شود و هیچ نمره، سکه یا آماری برایش ثبت نمی‌شود. این کار برگشت ندارد."),
    !practice && !blocked && left !== null && el("p", { class: "muted" }, "لغوهای باقی‌مانده‌ی امروز: " + fa(left)),
    el("div", { class: "row" },
      el("button", { class: "btn ghost grow", onclick: closeSheet }, blocked ? "باشه" : "انصراف"),
      !blocked && el("button", { class: "btn danger grow", onclick: () => cancelAttempt(id) }, "بله، لغو شود"))));
}
async function cancelAttempt(id) {
  closeSheet();
  if (E) await flush();                   // اگر سرور لغو را نپذیرد، پاسخ آخر از دست نرود
  cleanupExam();                          // تایمر و ذخیره‌ی خودکار متوقف شوند
  try { await api("POST", "/attempts/" + id + "/cancel"); toast("آزمون لغو شد"); }
  catch (e) { toast(e.message); }
  loadHome();
}
// آزمونی که از دستگاه دیگری لغو شده است
function examGone() { closeSheet(); cleanupExam(); toast("این آزمون لغو شده است"); loadHome(); }

/* =====================================================================
   شروع / ادامه‌ی آزمون
   ===================================================================== */
let starting = false;           // دوبار لمس، دو درخواست شروع نفرستد
async function start(body) {
  if (starting) return;
  starting = true;
  try {
    const st = await api("POST", "/attempts", body);
    if (st.resumed) return openUnfinished(st.attempt);     // بی‌خبر وارد آزمون قبلی نشو
    if (st.count_adjusted) toast("تعداد سوال بانک کمتر از درخواست بود؛ با سوال‌های موجود ساخته شد");
    enterExam(st);
  } catch (e) { toast(e.message); }
  finally { starting = false; }
}
function openUnfinished(open) {
  openSheet(el("div", {}, el("h2", {}, "یک آزمون نیمه‌تمام داری"),
    el("p", {}, "برای شروع آزمون تازه اول باید «" + open.title + "» را تمام " + (open.fixed ? "کنی." : "یا لغو کنی.")),
    el("div", { class: "row" },
      !open.fixed && el("button", { class: "btn ghost grow", onclick: () => confirmCancel(open.id, !!open.is_practice) }, "لغو آن"),
      el("button", { class: "btn grow", onclick: () => { closeSheet(); resume(open.id); } }, "ادامه‌ی آن")),
    el("button", { class: "btn ghost block", onclick: closeSheet }, "انصراف")));
}
/* ---------- حالت تمرینی و نمره‌ی منفی ---------- */
const modes = () => ({ practice: S.practice, negative: !S.practice && S.negative });
function modeControls(rerender) {
  return el("div", {},
    el("div", { class: "chips" },
      chip("⏱ آزمون", !S.practice, () => { S.practice = false; rerender(); }),
      chip("📖 تمرین", S.practice, () => { S.practice = true; rerender(); }),
      !S.practice && chip("➖ نمره‌ی منفی", S.negative, () => { S.negative = !S.negative; rerender(); })),
    el("div", { class: "muted" }, S.practice ? "پاسخ و توضیح بعد از هر سوال • بدون تایمر و سکه"
      : S.negative ? "هر ۳ پاسخ غلط، یک پاسخ درست را کم می‌کند" : "زمان‌دار، کارنامه در پایان"));
}
// زمان واقعی آزمون، مثل سرور: اگر سوال بانک کمتر باشد زمان هم کم می‌شود
function examSeconds(x) {
  const n = Math.min(x.question_count, x.pool);
  return n === x.question_count ? x.duration_sec : Math.max(60, Math.ceil(x.duration_sec * n / x.question_count));
}
// آزمون زمان‌دار با یک لمس اتفاقی شروع نشود
function confirmStart(x) {
  if (S.meta.active_attempt) return openUnfinished(S.meta.active_attempt);
  if (x.fixed && x.my_tries) return toast("در آزمون جامع فقط یک بار می‌توان شرکت کرد");
  const practice = !x.fixed && S.practice;       // آزمون جامع فقط زمان‌دار است
  const n = Math.min(x.question_count, x.pool);
  const sec = examSeconds(x);
  openSheet(el("div", {},
    el("h2", {}, x.title),
    el("p", {}, practice ? fa(n) + " سوال • بدون محدودیت زمان" : fa(n) + " سوال • " + fa(Math.round(sec / 60)) + " دقیقه. بعد از شروع، زمان متوقف نمی‌شود."),
    !x.fixed && modeControls(() => confirmStart(x)),
    el("div", { class: "row" },
      el("button", { class: "btn ghost grow", onclick: closeSheet }, "انصراف"),
      el("button", { class: "btn grow", onclick: () => { closeSheet(); start({ exam_id: x.id, ...(x.fixed ? {} : modes()) }); } }, practice ? "شروع تمرین" : "شروع آزمون"))));
}
function reportQuestion(qid) {
  const reasons = [["key", "پاسخ کلیدی اشتباه است"], ["text", "متن سوال یا گزینه‌ها ایراد دارد"],
    ["expl", "توضیح پاسخ نادرست یا ناقص است"], ["other", "مشکل دیگر"]];
  const send = async (reason) => {
    closeSheet();
    try {
      const r = await api("POST", "/questions/" + qid + "/report", { reason });
      toast(r.duplicate ? "این سوال را قبلاً گزارش کرده‌ای" : "گزارش ثبت شد");
    } catch (e) { toast(e.message); }
  };
  openSheet(el("div", {}, el("h2", {}, "اشکال این سوال چیست؟"),
    reasons.map(([k, l]) => el("button", { class: "opt", onclick: () => send(k) }, l)),
    el("button", { class: "btn ghost block", onclick: closeSheet }, "انصراف")));
}
async function resume(id) {
  try {
    const st = await api("GET", "/attempts/" + id);
    if (st.finished) return openResult(id);
    enterExam(st);
  } catch (e) { toast(e.message); }
}

function enterExam(st) {
  cleanupExam();
  E = {
    id: st.attempt.id, title: st.attempt.title, total: st.questions.length, qs: st.questions, idx: 0,
    practice: st.attempt.is_practice, fixed: st.attempt.fixed, revealed: st.revealed || {}, checking: false,
    answers: st.answers || {}, deadline: performance.now() + st.attempt.remaining_sec * 1000,
    struck: {}, pending: new Map(), ver: 0, saveState: "saved", timer: null, flushT: null, retryT: null, finishing: false,
  };
  E.lastLeft = remaining();
  E.timer = setInterval(tick, 1000);
  if (tg) {
    try { tg.enableClosingConfirmation(); } catch (e) {}
    tg.BackButton.offClick(loadHome);     // دکمه‌ی برگشتِ کارنامه نباید وسط آزمون فعال بماند
    tg.BackButton.show(); tg.BackButton.onClick(onBack);
  }
  document.addEventListener("visibilitychange", onVisibility);
  window.addEventListener("pagehide", onHide);
  renderExam();
}
function cleanupExam() {
  if (!E) return;
  clearInterval(E.timer); clearTimeout(E.flushT); clearTimeout(E.retryT);
  document.removeEventListener("visibilitychange", onVisibility);
  window.removeEventListener("pagehide", onHide);
  if (tg) { try { tg.disableClosingConfirmation(); tg.BackButton.offClick(onBack); tg.BackButton.hide(); } catch (e) {} }
  E = null;
}
function onBack() {
  if (!E) return;
  openSheet(el("div", {},
    el("h2", {}, "خروج موقت از آزمون؟"),
    el("p", { class: "muted" }, (E.practice ? "پاسخ‌هایت ذخیره شده‌اند و تمرین تا ۲۴ ساعت باز می‌ماند." : "زمان آزمون متوقف نمی‌شود و پاسخ‌هایت ذخیره شده‌اند.") + " هر وقت خواستی از صفحه‌ی اصلی «ادامه» را بزن."),
    el("div", { class: "row" },
      el("button", { class: "btn ghost grow", onclick: closeSheet }, "ماندن"),
      el("button", { class: "btn grow", onclick: async () => {
        closeSheet();
        const run = E;
        await flush();
        if (E !== run) return;
        if (run.pending.size) return toast("پاسخ‌ها هنوز ذخیره نشده‌اند؛ اتصال را بررسی کن");
        loadHome();
      } }, "خروج")),
    !E.fixed && el("button", { class: "btn ghost danger-text block", style: { marginTop: "8px" }, onclick: () => confirmCancel(E.id, E.practice) }, E.practice ? "لغو تمرین" : "لغو آزمون")));
}
function onVisibility() {
  if (!E) return;
  if (document.hidden) flush(true);
  else resync();
}
function onHide() { if (E) flush(true); }

/* ---------- تایمر (مرجع زمان، سرور است؛ کلاینت فقط نمایش می‌دهد) ---------- */
function remaining() { return Math.max(0, Math.round((E.deadline - performance.now()) / 1000)); }
function tick() {
  if (!E) return;
  const r = remaining();
  if (E.practice) { if (r <= 0 && !E.finishing) finishExam(true); return; }
  const t = document.getElementById("timer");
  if (t) { t.textContent = "⏱ " + mmss(r); t.classList.toggle("low", r <= 60); }
  // هشدار ۵ دقیقه و ۱ دقیقه‌ی پایانی؛ فقط هنگام عبور از آستانه
  const limit = [60, 300].find((s) => r > 0 && r <= s && E.lastLeft > s);
  if (limit) {
    toast("⏳ کمتر از " + fa(limit / 60) + " دقیقه مانده است", 4000);
    try { tg.HapticFeedback.notificationOccurred("warning"); } catch (e) {}
  }
  E.lastLeft = r;
  if (r <= 0 && !E.finishing) finishExam(true);
}
async function resync() {
  if (!E) return;
  try {
    const st = await api("GET", "/attempts/" + E.id);
    if (st.finished) { const id = E.id; closeSheet(); cleanupExam(); return openResult(id); }
    E.deadline = performance.now() + st.attempt.remaining_sec * 1000;
    tick();
  } catch (e) { if (e.code === "attempt_not_found") return examGone(); /* خطای گذرا؛ بعداً دوباره */ }
}

/* ---------- ذخیره‌ی خودکار ---------- */
function queue(qid, patch) {
  const cur = E.pending.get(qid) || { patch: {}, ver: 0 };
  Object.assign(cur.patch, patch); cur.ver = ++E.ver;
  E.pending.set(qid, cur);
  setSave("saving");
  clearTimeout(E.flushT);
  E.flushT = setTimeout(() => flush(false), 400);
}
function setSave(s) {
  if (!E) return;
  E.saveState = s;
  const n = document.getElementById("save");
  if (!n) return;
  n.className = "save" + (s === "error" ? " err" : "");
  n.textContent = s === "saving" ? "در حال ذخیره…" : s === "error" ? "ذخیره نشد؛ تلاش مجدد…" : "ذخیره شد ✓";
}
// فقط یک صف ارسال فعال است؛ فراخوانی‌های بعدی منتظر همان می‌مانند
function flush(keepalive) {
  const run = E;
  if (!run) return Promise.resolve();
  if (!run.flushP) run.flushP = drain(run, keepalive).finally(() => { run.flushP = null; });
  return run.flushP;
}
async function drain(run, keepalive) {
  try {
    while (E === run && run.pending.size) {          // تغییرهای حین ارسال هم فرستاده می‌شوند
      const [qid, entry] = run.pending.entries().next().value;
      const ver = entry.ver;                         // entry در جا تغییر می‌کند؛ نسخه را قبل از ارسال نگه دار
      const r = await api("PUT", "/attempts/" + run.id + "/answers/" + qid, { ...entry.patch }, { keepalive });
      if (E !== run) return;
      if (entry.ver === ver) run.pending.delete(qid);
      if (typeof r.remaining_sec === "number") run.deadline = performance.now() + r.remaining_sec * 1000;
    }
    if (E === run) setSave("saved");
  } catch (e) {
    if (E !== run) return;
    if (e.code === "attempt_not_found" || e.code === "question_not_in_attempt") return examGone();
    if (e.code === "time_over" || e.code === "attempt_closed") return finishExam(true);
    setSave("error");
    clearTimeout(run.retryT); run.retryT = setTimeout(() => flush(false), 3000);
  }
}

/* =====================================================================
   صفحه‌ی آزمون
   ===================================================================== */
function renderExam() {
  const q = E.qs[E.idx], a = E.answers[q.id] || {};
  const answered = Object.values(E.answers).filter((x) => x.selected !== null && x.selected !== undefined).length;
  const top = el("div", { class: "topbar" },
    el("div", { class: "row between" },
      E.practice ? el("span", { class: "pill" }, "📖 تمرین") : el("span", { id: "timer", class: "timer" }, "⏱ " + mmss(remaining())),
      el("span", { class: "muted" }, "سوال " + fa(E.idx + 1) + " از " + fa(E.total)),
      el("button", { class: "iconbtn" + (a.marked ? " on" : ""), onclick: toggleMark }, a.marked ? "★ علامت‌دار" : "☆ علامت")),
    el("div", { class: "bar" }, el("i", { style: { width: (answered / E.total * 100) + "%" } })));
  const struck = E.struck[q.id] || new Set();
  const rv = E.revealed[q.id];
  const opts = rv ? reviewOptions(q.options, rv.selected, rv.correct) : q.options.map((t, i) => el("div", { class: "optrow" },
    el("button", { class: "opt" + (a.selected === i ? " sel" : "") + (struck.has(i) ? " struck" : ""), onclick: () => choose(i) },
      el("span", { class: "no" }, fa(i + 1)), el("span", { class: "grow" }, t)),
    el("button", { class: "iconbtn strike" + (struck.has(i) ? " on" : ""), "aria-pressed": String(struck.has(i)),
      "aria-label": "خط‌زدن گزینه‌ی " + fa(i + 1), onclick: () => strike(i) }, "✕")));
  const last = E.idx === E.total - 1;
  const bottom = el("div", { class: "bottom" }, el("div", { class: "in" },
    el("button", { class: "btn ghost", disabled: E.idx === 0, onclick: () => go(E.idx - 1) }, "قبلی"),
    el("button", { class: "btn ghost", onclick: openNav }, "▦ " + fa(answered) + "/" + fa(E.total)),
    last ? el("button", { class: "btn grow", onclick: confirmFinish }, "پایان آزمون")
         : el("button", { class: "btn grow", onclick: () => go(E.idx + 1) }, "بعدی")));
  const keepY = E.shownIdx === E.idx ? window.scrollY : 0;   // همان سوال: جای صفحه حفظ شود
  E.shownIdx = E.idx;
  mount(top, fontControls(renderExam), el("div", { class: "qtext" }, q.text), ...opts,
    rv && rv.explanation && el("div", { class: "expl" }, "💡 " + rv.explanation),
    el("div", { id: "save", class: "save" }, ""), bottom);
  setSave(E.saveState);
  window.scrollTo(0, keepY);
}
function go(i) { if (!E) return; E.idx = Math.max(0, Math.min(E.total - 1, i)); renderExam(); }
function choose(i) {
  const q = E.qs[E.idx], cur = E.answers[q.id] || { selected: null, marked: false };
  if (E.practice) return check(q.id, i);
  const next = cur.selected === i ? null : i;          // لمس دوباره‌ی همان گزینه = پاک‌کردن پاسخ
  E.answers[q.id] = { selected: next, marked: cur.marked };
  if (E.struck[q.id]) E.struck[q.id].delete(i);        // انتخاب گزینه، خط آن را برمی‌دارد
  haptic("sel"); queue(q.id, { selected_index: next }); renderExam();
}
// حالت تمرینی: انتخاب گزینه قطعی است و پاسخ همان لحظه نشان داده می‌شود
async function check(qid, i) {
  if (E.revealed[qid] || E.checking) return;
  const run = E;
  run.checking = true;
  try {
    const r = await api("POST", "/attempts/" + run.id + "/check/" + qid, { selected_index: i });
    if (E !== run || run.finishing) return;   // صفحه‌ی «در حال ثبت» بازنویسی نشود
    run.revealed[qid] = r;
    run.answers[qid] = { selected: r.selected, marked: !!(run.answers[qid] || {}).marked };
    haptic("sel"); renderExam();
  } catch (e) {
    if (E !== run || run.finishing) return;
    if (e.code === "attempt_not_found") return examGone();
    if (e.code === "time_over" || e.code === "attempt_closed") return finishExam(true);
    toast(e.message);
  } finally { run.checking = false; }
}
function strike(i) {
  const q = E.qs[E.idx], set = E.struck[q.id] || (E.struck[q.id] = new Set());
  if (set.has(i)) set.delete(i);
  else {
    if ((E.answers[q.id] || {}).selected === i) choose(i);   // گزینه‌ی خط‌خورده انتخاب‌شده نمی‌ماند
    set.add(i);
  }
  haptic("sel"); renderExam();
}

/* ---------- اندازه‌ی متن سوال و گزینه‌ها (روی همین دستگاه ذخیره می‌شود) ---------- */
const FONT_STEPS = [0.9, 1, 1.15, 1.3, 1.45];
let fontStep = 1;
try { const v = localStorage.getItem("examFont"); if (v !== null && FONT_STEPS[+v]) fontStep = +v; } catch (e) {}
const applyFont = () => document.documentElement.style.setProperty("--qscale", FONT_STEPS[fontStep]);
applyFont();
function fontControls(rerender) {
  const btn = (label, name, d) => el("button", { class: "iconbtn", "aria-label": name,
    disabled: !FONT_STEPS[fontStep + d],
    onclick: () => {
      fontStep += d; applyFont();
      try { localStorage.setItem("examFont", fontStep); } catch (e) {}
      rerender();
    } }, label);
  return el("div", { class: "fontctl" }, el("span", { class: "muted" }, "اندازه‌ی متن"),
    btn("ا−", "کوچک‌تر", -1), btn("ا+", "بزرگ‌تر", 1));
}

function toggleMark() {
  const q = E.qs[E.idx], cur = E.answers[q.id] || { selected: null, marked: false };
  E.answers[q.id] = { selected: cur.selected, marked: !cur.marked };
  queue(q.id, { marked: !cur.marked }); renderExam();
}

/* ---------- کشیدن انگشت بین سوال‌ها (چیدمان راست‌به‌چپ: کشیدن به راست = بعدی) ---------- */
let touch = null;
root.addEventListener("touchstart", (e) => {
  touch = E && !E.finishing && e.touches.length === 1 ? { x: e.touches[0].clientX, y: e.touches[0].clientY } : null;
}, { passive: true });
root.addEventListener("touchend", (e) => {
  if (!touch || !E || E.finishing) return;
  const dx = e.changedTouches[0].clientX - touch.x, dy = e.changedTouches[0].clientY - touch.y;
  touch = null;
  if (Math.abs(dx) < 70 || Math.abs(dx) < 2 * Math.abs(dy)) return;
  const next = E.idx + (dx > 0 ? 1 : -1);
  if (next >= 0 && next < E.total) go(next);
}, { passive: true });

/* ---------- پنجره‌ی پایین‌کشویی ---------- */
function openSheet(content) {
  closeSheet();
  const s = el("div", { class: "sheet", id: "sheet", onclick: (e) => { if (e.target === s) closeSheet(); } }, el("div", {}, content));
  document.body.appendChild(s);
}
function closeSheet() { const s = document.getElementById("sheet"); if (s) s.remove(); }

function openNav() {
  const cells = E.qs.map((q, i) => {
    const a = E.answers[q.id] || {};
    const cls = "cell" + (a.selected !== null && a.selected !== undefined ? " ans" : "") + (a.marked ? " mk" : "") + (i === E.idx ? " cur" : "");
    return el("button", { class: cls, onclick: () => { closeSheet(); go(i); } }, fa(i + 1));
  });
  openSheet(el("div", {}, el("h2", {}, "مرور سوال‌ها"),
    el("div", { class: "muted" }, "رنگی = پاسخ‌داده • ★ = علامت‌دار"), el("div", { class: "grid" }, cells),
    el("button", { class: "btn block", onclick: () => { closeSheet(); confirmFinish(); } }, "پایان آزمون")));
}
function confirmFinish() {
  const blank = E.qs.filter((q) => { const a = E.answers[q.id]; return !a || a.selected === null || a.selected === undefined; }).length;
  const marked = E.qs.filter((q) => E.answers[q.id] && E.answers[q.id].marked).length;
  openSheet(el("div", {}, el("h2", {}, "پایان آزمون؟"),
    el("p", {}, blank ? "⚠️ " + fa(blank) + " سوال بی‌پاسخ مانده است." : "همه‌ی سوال‌ها پاسخ داده شده‌اند ✅",
      marked ? " (" + fa(marked) + " سوال علامت‌دار)" : ""),
    el("div", { class: "row" },
      el("button", { class: "btn ghost grow", onclick: closeSheet }, "بازگشت به آزمون"),
      el("button", { class: "btn grow", onclick: () => { closeSheet(); finishExam(false); } }, "پایان و ثبت"))));
}

/* ---------- پایان آزمون ---------- */
async function finishExam(auto) {
  if (!E || E.finishing) return;
  E.finishing = true;
  closeSheet();                            // پنجره‌ی باز روی کارنامه نماند
  clearInterval(E.timer); clearTimeout(E.flushT);
  const run = E, id = run.id;
  // فقط تغییرهای ذخیره‌نشده؛ فرستادن همه‌ی سوال‌ها پاسخ‌های ثبت‌شده از دستگاه دیگر را پاک می‌کرد
  const answers = [...run.pending].map(([qid, entry]) => ({ question_id: qid, ...entry.patch }));
  mount(el("div", { class: "center" }, el("h2", {}, auto ? "⏰ زمان تمام شد؛ در حال ثبت نتیجه…" : "در حال ثبت و تصحیح…")));
  try {
    const res = await api("POST", "/attempts/" + id + "/finish", { answers });
    if (E !== run) return;                 // کاربر در این فاصله خارج شده است
    cleanupExam(); haptic("ok"); resultFilter = "all"; renderResult(res);
  } catch (e) {
    if (E !== run) return;
    if (e.network || e.status >= 500 || e.status === 429) {   // خطای گذرا → دوباره تلاش
      toast("ارتباط برقرار نشد؛ تلاش مجدد…");
      setTimeout(() => { if (E === run) { run.finishing = false; finishExam(auto); } }, 3000);
    } else { cleanupExam(); toast(e.message); loadHome(); }
  }
}

/* =====================================================================
   کارنامه
   ===================================================================== */
async function openResult(id) {
  closeSheet();
  cleanupExam();
  resultFilter = "all";
  try { renderResult(await api("GET", "/attempts/" + id + "/result")); }
  catch (e) {
    if (e.code === "attempt_open") return resume(id);
    toast(e.message); loadHome();
  }
}
const reviewOptions = (options, selected, correct) => options.map((t, i) => {
  const isRight = i === correct, isMine = i === selected;
  return el("div", { class: "opt" + (isRight ? " right" : isMine ? " wrong" : "") },
    el("span", { class: "no" }, fa(i + 1)), el("span", { class: "grow" }, t),
    isRight && el("span", { class: "tag" }, isMine ? "پاسخ تو ✓" : "پاسخ درست"), !isRight && isMine && el("span", { class: "tag" }, "پاسخ تو"));
});
let resultFilter = "all";
function renderResult(res) {
  const a = res.attempt, pct = Math.round(a.score_percent);
  const color = pct >= 70 ? "var(--ok)" : pct >= 40 ? "var(--warn)" : "var(--bad)";
  const nodes = [
    el("div", { class: "row between" }, el("h2", {}, "📄 کارنامه"), el("button", { class: "iconbtn", onclick: loadHome }, "✕ بستن")),
    el("div", { class: "muted" }, a.title + (a.is_practice ? " • تمرین" : "") + (a.negative_marking ? " • با نمره‌ی منفی" : "") + (a.status === "expired" ? " • (زمان تمام شد)" : "")),
    el("div", { class: "ring", style: { "--p": pct, "--c": color } }, el("div", {}, fa(a.score_percent) + "٪")),
    el("div", { class: "kpis" },
      el("div", { class: "kpi ok" }, el("b", {}, fa(a.correct_count)), "درست"),
      el("div", { class: "kpi bad" }, el("b", {}, fa(a.wrong_count)), "غلط"),
      el("div", { class: "kpi" }, el("b", {}, fa(a.blank_count)), "نزده")),
    !a.is_practice && el("div", { class: "card row between" },
      el("span", {}, "⏱ زمان: " + mmss(a.time_spent_sec) + " از " + mmss(a.duration_sec)),
      el("span", {}, "🪙 +" + fa(a.coins_awarded))),
  ];
  nodes.push(el("div", { class: "row" },
    a.exam_id && !a.fixed && el("button", { class: "btn grow", onclick: () => start({ exam_id: a.exam_id, practice: a.is_practice, negative: a.negative_marking }) }, "تکرار این آزمون"),
    el("button", { class: "btn ghost grow", onclick: () => copySummary(a) }, "کپی خلاصه‌ی نتیجه")));
  // تحلیل همین آزمون به تفکیک مبحث (ضعیف‌ترین‌ها بالا)
  const topics = new Map();
  res.items.forEach((it) => {
    const key = chName(it.chapter_no) + (it.topic ? " • " + it.topic : "");
    const t = topics.get(key) || { ok: 0, all: 0 };
    t.all++; if (it.is_correct) t.ok++;
    topics.set(key, t);
  });
  if (topics.size > 1) {
    nodes.push(el("h3", {}, "تحلیل مبحثی"));
    nodes.push(el("div", { class: "card" }, [...topics].sort((x, y) => x[1].ok / x[1].all - y[1].ok / y[1].all)
      .map(([name, t]) => el("div", { class: "chstat" },
        el("div", { class: "row between" }, el("span", {}, name), el("span", { class: "muted" }, fa(t.ok) + " از " + fa(t.all) + " درست")),
        el("div", { class: "bar" }, el("i", { style: { width: (t.ok / t.all * 100) + "%" } }))))));
  }
  const flt = [["all", "همه"], ["wrong", "غلط"], ["blank", "نزده"], ["marked", "علامت‌دار"]];
  nodes.push(el("div", { class: "chips" }, flt.map(([k, l]) => chip(l, resultFilter === k, () => { resultFilter = k; rerender(() => renderResult(res)); }))));
  const ok = (it) => resultFilter === "all" || (resultFilter === "wrong" && it.is_correct === false) ||
    (resultFilter === "blank" && it.selected === null) || (resultFilter === "marked" && it.marked);
  nodes.push(fontControls(() => { const y = window.scrollY; renderResult(res); window.scrollTo(0, y); }));
  const items = res.items.filter(ok);
  if (!items.length) nodes.push(el("div", { class: "card muted" }, "موردی برای نمایش نیست."));
  items.forEach((it) => {
    const opts = reviewOptions(it.options, it.selected, it.correct);
    nodes.push(el("div", { class: "card review" },
      el("div", { class: "row between" }, el("b", {}, "سوال " + fa(it.position + 1) + (it.marked ? " ★" : "")),
        el("span", { class: "tag" }, chName(it.chapter_no) + (it.topic ? " • " + it.topic : ""))),
      el("div", { class: "qtext", style: { marginTop: "6px" } }, it.text), ...opts,
      it.selected === null && el("div", { class: "tag" }, "بدون پاسخ"),
      it.explanation && el("div", { class: "expl" }, "💡 " + it.explanation),
      el("button", { class: "iconbtn report", onclick: () => reportQuestion(it.question_id) }, "گزارش اشکال سوال")));
  });
  nodes.push(el("button", { class: "btn block", onclick: loadHome }, "بازگشت به مرکز آزمون"));
  mount(...nodes);
  if (tg) { tg.BackButton.show(); tg.BackButton.onClick(loadHome); }
}

/* ---------- کپی خلاصه‌ی کارنامه (بدون متن سوال‌ها و پاسخ‌ها) ---------- */
async function copySummary(a) {
  const text = "🧪 " + a.title + "\n📊 نمره: " + fa(a.score_percent) + "٪\n✅ " + fa(a.correct_count) +
    " درست • ❌ " + fa(a.wrong_count) + " غلط • ⚪ " + fa(a.blank_count) + " نزده" + (a.is_practice ? "\n📖 تمرین" : "\n⏱ " + mmss(a.time_spent_sec));
  let ok = false;
  try { await navigator.clipboard.writeText(text); ok = true; }
  catch (e) {                                   // برای وب‌ویوهایی که Clipboard API ندارند
    const t = el("textarea", {}, text);
    document.body.appendChild(t); t.select();
    try { ok = document.execCommand("copy"); } catch (x) {}
    t.remove();
  }
  toast(ok ? "خلاصه‌ی نتیجه کپی شد" : "کپی انجام نشد");
}

/* ---------- شروع برنامه ---------- */
(async function boot() {
  if (!tg || !tg.initData) return fatal("این صفحه فقط داخل تلگرام باز می‌شود. با فیلترشکن روشن، از دکمه‌ی «🧪 مرکز آزمون» در ربات وارد شوید.");
  tg.ready(); tg.expand();
  const dark = tg.colorScheme === "dark";
  document.documentElement.classList.toggle("dark", dark);
  try { const c = dark ? "#121a12" : "#f3eedf"; tg.setHeaderColor(c); tg.setBackgroundColor(c); } catch (e) {}
  const rid = new URLSearchParams(location.search).get("result");
  if (rid && /^\d+$/.test(rid)) return openResult(+rid);
  loadHome();
})();
