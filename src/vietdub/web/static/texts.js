// "AI viết" buttons: fill the title, description and tags for a person to check. Nothing is saved here.
(() => {
  const csrf = document.currentScript.dataset.csrf;
  document.querySelectorAll("[data-texts]").forEach((box) => {
    const button = box.querySelector("[data-write]"), status = box.querySelector("[data-status]"), titles = box.querySelector("[data-titles]");
    const field = (name) => box.querySelector(`[data-field="${name}"]`);
    if (!button) return;
    const offer = (list) => {
      titles.replaceChildren();
      if (!list.length) return;
      titles.append("Gợi ý tiêu đề:");
      list.forEach((text) => {
        const b = document.createElement("button");
        b.type = "button"; b.textContent = text;
        b.onclick = () => { field("title").value = text; };
        titles.append(b);
      });
    };
    offer(JSON.parse(titles.dataset.titles || "[]"));
    button.onclick = async () => {
      const before = ["title", "description", "tags"].map((n) => [n, field(n).value]);
      button.disabled = true; status.className = "small muted"; status.textContent = "AI đang viết, chờ khoảng 10–30 giây…";
      try {
        const r = await fetch(button.dataset.write, { method: "POST", body: button.dataset.body,
          headers: { "Content-Type": "application/json", "X-CSRF": csrf, Accept: "application/json" } });
        const data = r.headers.get("content-type").includes("json") ? await r.json() : { error: "Phiên làm việc hết hạn. Hãy tải lại trang." };
        if (!r.ok || data.error) throw new Error(data.error || "Có lỗi xảy ra.");
        field("title").value = data.titles[0]; field("description").value = data.description; field("tags").value = data.tags.join(", ");
        offer(data.titles);
        status.textContent = (data.basis === "description" ? "AI viết lại từ tiêu đề và mô tả cũ, vì không có lời thoại của video này. " : "") + "Đã điền, chưa lưu. Hãy đọc lại rồi mới bấm nút bên dưới. ";
        const undo = document.createElement("button");
        undo.type = "button"; undo.textContent = "Lấy lại nội dung cũ";
        undo.onclick = () => { before.forEach(([n, v]) => { field(n).value = v; }); status.textContent = "Đã lấy lại nội dung cũ."; };
        status.append(undo);
      } catch (e) {
        status.className = "small bad"; status.textContent = e.message;
      } finally { button.disabled = false; }
    };
  });
})();
