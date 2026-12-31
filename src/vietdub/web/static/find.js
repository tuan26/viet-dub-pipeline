// Topic page: AI ideas, then a search in every place at once. Text from other sites is only ever set as text.
(() => {
  const root = document.getElementById("find"), csrf = root.dataset.csrf, canAdd = root.dataset.add === "1";
  const places = JSON.parse(root.dataset.places), $ = (id) => document.getElementById(id);
  let turn = 0;
  const el = (tag, text, cls) => { const e = document.createElement(tag); if (text) e.textContent = text; if (cls) e.className = cls; return e; };
  const say = (where, text, bad) => { where.textContent = text; where.className = bad ? "small bad" : "small muted"; };
  const post = async (url, body) => {
    const r = await fetch(url, { method: "POST", body: JSON.stringify(body), headers: { "Content-Type": "application/json", "X-CSRF": csrf, Accept: "application/json" } });
    const data = (r.headers.get("content-type") || "").includes("json") ? await r.json() : { error: "Phiên làm việc hết hạn. Hãy tải lại trang." };
    if (!r.ok || data.error) throw new Error(data.error || "Có lỗi xảy ra.");
    return data;
  };
  const form = (url, fields, label, primary) => {
    const f = el("form", "", "inline"); f.method = "post"; f.action = url;
    for (const [k, v] of Object.entries({ csrf, ...fields })) { const i = el("input"); i.type = "hidden"; i.name = k; i.value = v; f.append(i); }
    f.append(el("button", label, primary ? "primary" : "")); return f;
  };
  const make = (topic, article) => {
    const f = form("/video/create", { topic, article: article || "", minutes: "" }, "Tự tạo video");
    f.onsubmit = () => { f.elements.minutes.value = $("minutes").value; }; return f;
  };
  const row = (r) => {
    const tr = el("tr"), name = el("td"), a = el("a", r.title), act = el("td", "", "actions");
    if (/^https?:/.test(r.url)) a.href = r.url;
    a.target = "_blank"; a.rel = "noopener noreferrer";
    name.append(a, el("br"), el("small", [r.author, r.language, r.seconds ? `${Math.floor(r.seconds / 60)}:${String(Math.round(r.seconds % 60)).padStart(2, "0")}` : ""].filter(Boolean).join(" · "), "muted"));
    if (r.known) { const k = el("a", "đã có"); k.href = "/video?id=" + encodeURIComponent(r.id); act.append(k); }
    else if (canAdd) act.append(form("/find/add", { id: r.id }, "Lấy video này"));
    tr.append(name, el("td", r.license), act); return tr;
  };
  const search = async (topic, query) => {
    const mine = ++turn, box = $("results"), status = $("status");
    box.replaceChildren();
    if (!topic.trim()) return say(status, "Hãy nhập chủ đề.", true);
    $("topic").value = topic;
    if (!query) {
      say(status, "AI đang đổi chủ đề thành từ khoá tiếng Anh…");
      try { query = (await post("/find/keywords", { topic })).query; } catch (e) { if (mine === turn) say(status, e.message, true); return; }
      if (mine !== turn) return;
    }
    say(status, "");
    const card = el("section", "", "card"), head = el("form", "", "row"), input = el("input");
    input.value = query; input.maxLength = 100; input.setAttribute("aria-label", "Từ khoá tìm");
    head.append(el("span", "Từ khoá tìm:"), input, el("button", "Tìm lại"));
    head.onsubmit = (e) => { e.preventDefault(); search(topic, input.value); };
    card.append(el("h2", `Video dùng lại được về “${topic}”`), head);
    box.append(card);
    for (const [place, label] of Object.entries(places)) {
      const note = el("p"), table = el("table"), wrap = el("div", "", "scroll");
      say(note, place === "youtube" ? "Đang tìm, có thể mất 1–2 phút…" : "Đang tìm…");
      wrap.append(table); card.append(el("h3", label), note, wrap);
      post("/find/search", { place, query }).then((d) => {
        say(note, d.videos.length ? "" : "Không thấy video có giấy phép dùng lại.");
        table.replaceChildren(...d.videos.map(row));
      }).catch((e) => say(note, e.message, true));
    }
    const last = el("p", "", "row");
    last.append(el("span", "Không có video hợp ý?"), make(topic));
    if (canAdd) last.append(form("/find/watch", { topic, query }, "Tự tìm chủ đề này mỗi ngày"));
    card.append(last);
  };
  if ($("picked")) {
    const boxes = (from) => [...from.querySelectorAll("input[name=story]")];
    const tell = () => { const n = boxes($("plan")).filter((x) => x.checked).length; say($("picked"), n ? `Đã chọn ${n} phim.` : "Chưa chọn phim nào."); };
    $("plan").addEventListener("change", tell);
    $("plan").querySelectorAll("button[data-pick]").forEach((b) => { b.onclick = () => {
      const n = Number(b.dataset.pick);
      boxes(b.closest("details")).forEach((x, i) => { x.checked = n === 0 || i < n; });
      tell();
    }; });
  }
  $("bytopic").onsubmit = (e) => { e.preventDefault(); search($("topic").value, ""); };
  $("bymake").onclick = () => { const t = $("topic").value.trim(); if (!t) return say($("status"), "Hãy nhập chủ đề, hoặc bấm AI gợi ý chủ đề.", true); const f = make(t); document.body.append(f); f.requestSubmit(); };
  $("ask").onsubmit = async (e) => {
    e.preventDefault();
    const button = e.submitter || $("ask").querySelector("button"), status = $("ideastatus");
    button.disabled = true; say(status, "AI đang nghĩ chủ đề, chờ khoảng 10–30 giây…");
    try {
      const { topics } = await post("/find/suggest", { field: $("field").value });
      say(status, "Chủ đề chưa làm lần nào. Bấm lại để có gợi ý khác.");
      $("ideas").replaceChildren(...topics.map((t) => {
        const tr = el("tr"), name = el("td"), act = el("td", "", "actions"), find = el("button", "Tìm video");
        name.append(el("b", t.title), el("br"), el("small", `Dựa trên bài Wikipedia: ${t.wiki}`, "muted"));
        find.type = "button"; find.onclick = () => { search(t.title, t.search); $("results").scrollIntoView({ behavior: "smooth" }); };
        act.append(find, make(t.title, t.wiki)); tr.append(name, act); return tr;
      }));
    } catch (err) { say(status, err.message, true); } finally { button.disabled = false; }
  };
})();
