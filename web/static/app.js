(() => {
  "use strict";

  const state = {
    boot: null,
    view: "dashboard",
    filters: {
      correspondence: { text: "", ctype: "", status: "", seen: "", overdue: false, favorites_only: false },
      signal: { text: "", ctype: "", status: "", seen: "", overdue: false, favorites_only: false },
    },
    lookupKind: "entity",
    pollTimer: null,
  };

  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

  function esc(v) {
    return String(v ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#39;");
  }

  function toast(msg, kind = "") {
    const el = document.createElement("div");
    el.className = `toast ${kind}`;
    el.textContent = msg;
    $("#toast-container").appendChild(el);
    setTimeout(() => el.remove(), 3500);
  }

  const TOKEN_KEY = "cs_session_token";
  function getToken() {
    try { return sessionStorage.getItem(TOKEN_KEY) || ""; } catch { return ""; }
  }
  function setToken(tok) {
    try { if (tok) sessionStorage.setItem(TOKEN_KEY, tok); else sessionStorage.removeItem(TOKEN_KEY); } catch {}
  }
  function authedUrl(url) {
    const tok = getToken();
    if (!tok) return url;
    return url + (url.includes("?") ? "&" : "?") + "token=" + encodeURIComponent(tok);
  }

  async function api(url, opts = {}) {
    const cfg = { credentials: "same-origin", ...opts };
    const tok = getToken();
    cfg.headers = { ...(cfg.headers || {}) };
    if (tok) cfg.headers["X-Session-Token"] = tok;
    if (cfg.body && !(cfg.body instanceof FormData) && typeof cfg.body === "object") {
      cfg.headers["Content-Type"] = "application/json";
      cfg.body = JSON.stringify(cfg.body);
    }
    const res = await fetch(url, cfg);
    if (res.status === 401 && !url.startsWith("/api/auth/")) {
      setToken("");
      await bootstrap();
      throw new Error("انتهت الجلسة. سجّل الدخول مرة أخرى.");
    }
    const ct = res.headers.get("content-type") || "";
    const data = ct.includes("application/json") ? await res.json() : await res.text();
    if (!res.ok) {
      const msg = (data && data.detail) ? data.detail : (typeof data === "string" ? data : "حدث خطأ غير متوقع.");
      throw new Error(msg);
    }
    return data;
  }

  function can(perm) {
    return Boolean(state.boot && state.boot.permissions && state.boot.permissions[perm]);
  }

  // Modal helpers
  const modal = $("#modal-dialog");
  $("#modal-close").addEventListener("click", () => modal.close());
  modal.addEventListener("click", (e) => { if (e.target === modal) modal.close(); });

  function openModal(title, html) {
    $("#modal-title").textContent = title;
    $("#modal-body").innerHTML = html;
    modal.showModal();
  }
  function closeModal() {
    if (modal.open) modal.close();
  }
  function confirmAction(message) {
    return new Promise((resolve) => {
      openModal("تأكيد الإجراء", `
        <div class="form-stack">
          <p style="margin:0">${esc(message)}</p>
          <div class="actions-row" style="justify-content:flex-end">
            <button type="button" id="confirm-no" class="btn btn-ghost">إلغاء</button>
            <button type="button" id="confirm-yes" class="btn btn-danger">تأكيد</button>
          </div>
        </div>
      `);
      const done = (val) => { closeModal(); resolve(val); };
      $("#confirm-yes", modal).addEventListener("click", () => done(true), { once: true });
      $("#confirm-no", modal).addEventListener("click", () => done(false), { once: true });
      modal.addEventListener("cancel", () => resolve(false), { once: true });
    });
  }

  // ---------------------------------------------------------------- Bootstrap & Auth
  async function bootstrap() {
    state.boot = await api("/api/bootstrap");
    if (!state.boot.authenticated) {
      if (state.pollTimer) { clearInterval(state.pollTimer); state.pollTimer = null; }
      $("#app-shell").classList.add("hidden");
      $("#auth-screen").classList.remove("hidden");
      if (state.boot.has_users) {
        $("#login-form").classList.remove("hidden");
        $("#firstrun-form").classList.add("hidden");
      } else {
        $("#firstrun-form").classList.remove("hidden");
        $("#login-form").classList.add("hidden");
      }
      return;
    }

    $("#auth-screen").classList.add("hidden");
    $("#app-shell").classList.remove("hidden");
    renderTopbar();
    applyNavPermissions();
    await loadView(state.view);

    if (!state.pollTimer) {
      state.pollTimer = setInterval(async () => {
        try {
          const b = await api("/api/bootstrap");
          if (b.authenticated) {
            state.boot.unread_notifications = b.unread_notifications;
            updateNotifBadge();
          }
        } catch (_) { /* ignore transient */ }
      }, 30000);
    }
  }

  function updateNotifBadge() {
    const n = state.boot?.unread_notifications || 0;
    const badge = $("#notif-badge");
    badge.textContent = String(n);
    badge.classList.toggle("hidden", n <= 0);
  }

  async function renderTopbar() {
    const u = state.boot.user;
    $("#top-user-name").textContent = u.full_name || u.username;
    $("#top-user-role").textContent = u.role_label;
    $("#btn-scope-mine").classList.toggle("active", state.boot.view_mode === "mine");
    $("#btn-scope-all").classList.toggle("active", state.boot.view_mode === "all");
    updateNotifBadge();

    const warns = state.boot.account_info?.warnings || [];
    const wb = $("#account-warnings");
    if (warns.length && state.boot.view_mode === "mine") {
      wb.textContent = warns.join(" • ");
      wb.classList.remove("hidden");
    } else {
      wb.classList.add("hidden");
    }

    const vaWrap = $("#view-as-wrap");
    if (can("manage_users")) {
      vaWrap.classList.remove("hidden");
      try {
        const { accounts } = await api("/api/scope/accounts");
        const sel = $("#view-as-select");
        const cur = state.boot.view_as ? String(state.boot.view_as.id) : "";
        sel.innerHTML = `<option value="">👤 عرض حساب شخص (افتراضي)</option>` +
          accounts.map((a) => `<option value="${a.id}" ${String(a.id) === cur ? "selected" : ""}>${esc(a.label)} (${esc(a.role_label)})</option>`).join("");
      } catch (_) {}
    } else {
      vaWrap.classList.add("hidden");
    }
  }

  function applyNavPermissions() {
    $$("#main-nav .nav-item").forEach((btn) => {
      const p = btn.dataset.perm;
      btn.classList.toggle("hidden", Boolean(p && !can(p)));
    });
  }

  $("#login-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const err = $("#login-error");
    err.classList.add("hidden");
    const fd = new FormData(e.target);
    try {
      const res = await api("/api/auth/login", { method: "POST", body: Object.fromEntries(fd.entries()) });
      if (res && res.token) setToken(res.token);
      e.target.reset();
      await bootstrap();
    } catch (ex) {
      err.textContent = ex.message;
      err.classList.remove("hidden");
    }
  });

  $("#firstrun-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const err = $("#firstrun-error");
    err.classList.add("hidden");
    const fd = new FormData(e.target);
    try {
      const res = await api("/api/auth/first-run", { method: "POST", body: Object.fromEntries(fd.entries()) });
      if (res && res.token) setToken(res.token);
      e.target.reset();
      await bootstrap();
    } catch (ex) {
      err.textContent = ex.message;
      err.classList.remove("hidden");
    }
  });

  $("#btn-logout").addEventListener("click", async () => {
    await api("/api/auth/logout", { method: "POST" });
    setToken("");
    await bootstrap();
  });

  $("#btn-scope-mine").addEventListener("click", async () => {
    await api("/api/scope/mode", { method: "POST", body: { mode: "mine" } });
    await bootstrap();
  });
  $("#btn-scope-all").addEventListener("click", async () => {
    await api("/api/scope/mode", { method: "POST", body: { mode: "all" } });
    await bootstrap();
  });

  $("#view-as-select").addEventListener("change", async (e) => {
    const val = e.target.value ? Number(e.target.value) : null;
    await api("/api/scope/view-as", { method: "POST", body: { user_id: val } });
    toast(val ? "تم تفعيل وضع عرض حساب الشخص (للمتابعة والتوزيعات)." : "تم إلغاء وضع عرض حساب الشخص.");
    await bootstrap();
  });

  $("#btn-change-pass").addEventListener("click", () => {
    openModal("تغيير كلمة المرور", `
      <form id="chg-pass-form" class="form-stack">
        <label class="field"><span>كلمة المرور الحالية</span><input type="password" name="old_password" required /></label>
        <label class="field"><span>كلمة المرور الجديدة (6 أحرف فأكثر)</span><input type="password" name="new_password" required minlength="6" /></label>
        <button class="btn btn-primary" type="submit">حفظ كلمة المرور</button>
      </form>
    `);
    $("#chg-pass-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        await api("/api/auth/password", { method: "POST", body: Object.fromEntries(new FormData(e.target).entries()) });
        toast("تم تغيير كلمة المرور بنجاح.", "success");
        closeModal();
      } catch (ex) { toast(ex.message, "error"); }
    });
  });

  $("#btn-notifications").addEventListener("click", async () => {
    try {
      const data = await api("/api/notifications?limit=80");
      const rows = data.items || [];
      openModal(`الإشعارات (${data.unread} غير مقروء)`, `
        <div class="actions-row" style="margin-bottom:12px">
          <button id="btn-read-all-notifs" class="btn btn-secondary btn-sm">✔ تعليم الكل كمقروء</button>
        </div>
        <div class="form-stack">
          ${rows.length ? rows.map((n) => `
            <div class="att-item" style="${n.unread ? "border-right:4px solid var(--primary);background:#eff6ff" : ""}">
              <div>
                <div><strong>${esc(n.icon)} ${esc(n.text)}</strong></div>
                <div class="muted" style="font-size:12px">${esc(n.who)} • ${esc(n.when)}</div>
              </div>
              ${n.unread ? `<button class="btn btn-sm btn-ghost mark-notif-btn" data-id="${n.id}">تمت القراءة</button>` : ""}
            </div>
          `).join("") : `<div class="muted" style="text-align:center;padding:20px">لا توجد إشعارات حالياً.</div>`}
        </div>
      `);
      $("#btn-read-all-notifs").addEventListener("click", async () => {
        await api("/api/notifications/read-all", { method: "POST" });
        state.boot.unread_notifications = 0;
        updateNotifBadge();
        closeModal();
        toast("تم تعليم كل الإشعارات كمقروءة.", "success");
      });
      $$(".mark-notif-btn", modal).forEach((b) => b.addEventListener("click", async () => {
        const res = await api(`/api/notifications/${b.dataset.id}/read`, { method: "POST" });
        state.boot.unread_notifications = res.unread;
        updateNotifBadge();
        b.remove();
      }));
    } catch (ex) { toast(ex.message, "error"); }
  });

  // Navigation
  $$("#main-nav .nav-item").forEach((btn) => {
    btn.addEventListener("click", () => loadView(btn.dataset.view));
  });

  async function loadView(view) {
    state.view = view;
    $$("#main-nav .nav-item").forEach((b) => b.classList.toggle("active", b.dataset.view === view));
    const root = $("#view-container");
    root.innerHTML = `<div class="card muted">جارٍ التحميل...</div>`;
    try {
      if (view === "dashboard") await renderDashboard(root);
      else if (view === "correspondence" || view === "signal") await renderRecords(root, view);
      else if (view === "followup") await renderFollowup(root);
      else if (view === "distribution") await renderDistribution(root);
      else if (view === "visits") await renderVisits(root);
      else if (view === "voyages") await renderVoyages(root);
      else if (view === "lookups") await renderLookups(root);
      else if (view === "admin") await renderAdmin(root);
    } catch (ex) {
      root.innerHTML = `<div class="alert alert-danger">${esc(ex.message)}</div>`;
    }
  }

  // ---------------------------------------------------------------- 1. Dashboard
  async function renderDashboard(root) {
    const data = await api("/api/dashboard");
    const d = data.dashboard || {};
    const vs = data.visits_summary || {};
    const vo = data.voyages_summary || {};
    root.innerHTML = `
      <div class="page-header">
        <h2>لوحة المؤشرات</h2>
        <div class="actions-row">
          <a class="btn btn-secondary btn-sm" href="${authedUrl("/api/followup/report-html")}" target="_blank">🖨️ تقرير المتابعة (PDF / طباعة)</a>
          <a class="btn btn-secondary btn-sm" href="${authedUrl("/api/followup/report-word")}">📝 تقرير المتابعة (Word)</a>
        </div>
      </div>

      <div class="kpi-grid">
        <div class="kpi-card" data-jump="correspondence">
          <div class="kpi-label">إجمالي المكاتبات والإشارات</div>
          <div class="kpi-value">${esc(d.total ?? 0)}</div>
        </div>
        <div class="kpi-card" data-jump="correspondence:in">
          <div class="kpi-label">الوارد</div>
          <div class="kpi-value">${esc(d.incoming ?? 0)}</div>
        </div>
        <div class="kpi-card" data-jump="correspondence:out">
          <div class="kpi-label">الصادر</div>
          <div class="kpi-value">${esc(d.outgoing ?? 0)}</div>
        </div>
        <div class="kpi-card danger" data-jump="correspondence:overdue">
          <div class="kpi-label">المتأخرات</div>
          <div class="kpi-value">${esc(d.overdue ?? 0)}</div>
        </div>
        <div class="kpi-card warning" data-jump="followup">
          <div class="kpi-label">ردود معلّقة</div>
          <div class="kpi-value">${esc(d.pending_responses ?? d.response_pending ?? 0)}</div>
        </div>
        <div class="kpi-card warning" data-jump="visits">
          <div class="kpi-label">زيارات تحتاج تقرير نجاح</div>
          <div class="kpi-value">${esc(vs.needs_report ?? 0)}</div>
        </div>
        <div class="kpi-card warning" data-jump="voyages">
          <div class="kpi-label">طلعات تحتاج استكمال</div>
          <div class="kpi-value">${esc(vo.needs_completion ?? 0)}</div>
        </div>
        <div class="kpi-card success" data-jump="voyages">
          <div class="kpi-label">إجمالي ساعات الإبحار / الأميال</div>
          <div class="kpi-value" style="font-size:20px">${esc(vo.hours ?? 0)} س • ${esc(vo.miles ?? 0)} ميل</div>
        </div>
      </div>
    `;
    $$(".kpi-card", root).forEach((card) => {
      card.addEventListener("click", () => {
        const j = card.dataset.jump;
        if (j === "correspondence:in") { state.filters.correspondence.ctype = "وارد"; state.filters.correspondence.overdue = false; loadView("correspondence"); }
        else if (j === "correspondence:out") { state.filters.correspondence.ctype = "صادر"; state.filters.correspondence.overdue = false; loadView("correspondence"); }
        else if (j === "correspondence:overdue") { state.filters.correspondence.overdue = true; state.filters.correspondence.ctype = ""; loadView("correspondence"); }
        else loadView(j);
      });
    });
  }

  // ---------------------------------------------------------------- 2. Correspondence & Signals
  async function renderRecords(root, kind) {
    const label = kind === "signal" ? "الإشارات" : "المكاتبات";
    const f = state.filters[kind];
    const params = new URLSearchParams();
    if (f.text) params.set("text", f.text);
    if (f.ctype) params.set("ctype", f.ctype);
    if (f.status) params.set("status", f.status);
    if (f.seen) params.set("seen", f.seen);
    if (f.overdue) params.set("overdue", "true");
    if (f.favorites_only) params.set("favorites_only", "true");

    const data = await api(`/api/records/${kind}?${params.toString()}`);
    root.innerHTML = `
      <div class="page-header">
        <h2>${label} <span class="badge badge-neutral">${data.total}</span></h2>
        <div class="actions-row">
          ${can("create") ? `<button id="btn-add-rec" class="btn btn-primary">+ إضافة ${kind === "signal" ? "إشارة" : "مكاتبة"}</button>` : ""}
          ${can("export") ? `<a class="btn btn-secondary" href="${authedUrl(`/api/records/${kind}/export-excel?${params.toString()}`)}">📊 تصدير Excel</a>` : ""}
        </div>
      </div>

      <form id="rec-filter-form" class="filter-bar">
        <input type="search" name="text" value="${esc(f.text)}" placeholder="بحث بالرقم أو العنوان أو الجهة..." />
        <select name="ctype">
          <option value="">كل الأنواع</option>
          <option value="وارد" ${f.ctype === "وارد" ? "selected" : ""}>وارد</option>
          <option value="صادر" ${f.ctype === "صادر" ? "selected" : ""}>صادر</option>
        </select>
        <select name="status">
          <option value="">كل الحالات</option>
          ${(state.boot.statuses || []).map((s) => `<option value="${esc(s)}" ${f.status === s ? "selected" : ""}>${esc(s)}</option>`).join("")}
        </select>
        <select name="seen">
          <option value="">الاطلاع (الكل)</option>
          <option value="unseen" ${f.seen === "unseen" ? "selected" : ""}>جديد (لم يُشاهد)</option>
          <option value="seen" ${f.seen === "seen" ? "selected" : ""}>شاهدها القائد</option>
        </select>
        <label class="check-field"><input type="checkbox" name="overdue" ${f.overdue ? "checked" : ""} /> متأخرة فقط</label>
        <label class="check-field"><input type="checkbox" name="favorites_only" ${f.favorites_only ? "checked" : ""} /> ⭐ المهمة فقط</label>
        <button type="submit" class="btn btn-primary btn-sm">بحث</button>
        <button type="button" id="btn-reset-filters" class="btn btn-ghost btn-sm">مسح</button>
      </form>

      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>⭐</th>
              <th>النوع</th>
              <th>الرقم</th>
              <th>العنوان</th>
              <th>التاريخ</th>
              <th>الجهة</th>
              <th>الحالة</th>
              <th>المرفقات</th>
              <th>إجراءات</th>
            </tr>
          </thead>
          <tbody>
            ${data.rows.length ? data.rows.map((r) => `
              <tr>
                <td>
                  <button class="btn btn-ghost btn-sm fav-btn" data-id="${r.id}" title="تمييز كمهمة">${r.favorites.length ? "⭐" : "☆"}</button>
                </td>
                <td><span class="badge ${r.type === "وارد" ? "badge-info" : "badge-neutral"}">${esc(r.type)}</span></td>
                <td><strong>${esc(r.number)}</strong></td>
                <td>
                  <div>${esc(r.title)}</div>
                  ${r.wf?.responsible_with_replies ? `<div class="muted" style="font-size:11px">${esc(r.wf.responsible_with_replies)}</div>` : ""}
                </td>
                <td>${esc(r.correspondence_date || "—")}</td>
                <td>${esc(r.party || "—")}</td>
                <td>
                  <span class="badge ${r.status === "مغلق" ? "badge-success" : "badge-warning"}">${esc(r.status)}</span>
                  ${r.seen_by_co ? `<span class="badge badge-info" title="شاهدها القائد">👁</span>` : ""}
                </td>
                <td>${r.attachments.length ? `<span class="badge badge-neutral">📎 ${r.attachments.length}</span>` : "—"}</td>
                <td>
                  <div class="actions-row">
                    <button class="btn btn-sm btn-secondary view-rec-btn" data-id="${r.id}">تفاصيل</button>
                    ${can("edit") ? `<button class="btn btn-sm btn-ghost edit-rec-btn" data-id="${r.id}">تعديل</button>` : ""}
                    ${can("delete") ? `<button class="btn btn-sm btn-danger-outline del-rec-btn" data-id="${r.id}">حذف</button>` : ""}
                  </div>
                </td>
              </tr>
            `).join("") : `<tr><td colspan="9" class="empty-cell">لا توجد سجلات مطابقة.</td></tr>`}
          </tbody>
        </table>
      </div>
    `;

    $("#rec-filter-form").addEventListener("submit", (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      f.text = String(fd.get("text") || "").trim();
      f.ctype = String(fd.get("ctype") || "");
      f.status = String(fd.get("status") || "");
      f.seen = String(fd.get("seen") || "");
      f.overdue = fd.get("overdue") === "on";
      f.favorites_only = fd.get("favorites_only") === "on";
      renderRecords(root, kind);
    });
    $("#btn-reset-filters").addEventListener("click", () => {
      Object.assign(f, { text: "", ctype: "", status: "", seen: "", overdue: false, favorites_only: false });
      renderRecords(root, kind);
    });
    const addBtn = $("#btn-add-rec");
    if (addBtn) addBtn.addEventListener("click", () => openRecordForm(kind, null, () => renderRecords(root, kind)));

    $$(".fav-btn", root).forEach((b) => b.addEventListener("click", async () => {
      await api(`/api/records/${kind}/${b.dataset.id}/favorite`, { method: "POST" });
      renderRecords(root, kind);
    }));
    $$(".view-rec-btn", root).forEach((b) => b.addEventListener("click", () => openRecordDetails(kind, Number(b.dataset.id), () => renderRecords(root, kind))));
    $$(".edit-rec-btn", root).forEach((b) => b.addEventListener("click", () => openRecordForm(kind, Number(b.dataset.id), () => renderRecords(root, kind))));
    $$(".del-rec-btn", root).forEach((b) => b.addEventListener("click", async () => {
      if (!(await confirmAction("هل تريد حذف هذا السجل؟"))) return;
      try {
        await api(`/api/records/${kind}/${b.dataset.id}`, { method: "DELETE" });
        toast("تم حذف السجل.", "success");
        renderRecords(root, kind);
      } catch (ex) { toast(ex.message, "error"); }
    }));
  }

  async function openRecordDetails(kind, cid, onRefresh) {
    const r = await api(`/api/records/${kind}/${cid}`);
    const canSeen = can("mark_seen") || state.boot.is_commander;
    openModal(`${kind === "signal" ? "إشارة" : "مكاتبة"} رقم ${r.number}`, `
      <div class="form-stack">
        <div class="form-grid">
          <div><span class="muted">النوع:</span> <strong>${esc(r.type)}</strong></div>
          <div><span class="muted">التاريخ:</span> <strong>${esc(r.correspondence_date || "—")}</strong></div>
          <div><span class="muted">الجهة:</span> <strong>${esc(r.party || "—")}</strong></div>
          <div><span class="muted">الحالة:</span> <strong>${esc(r.status)}</strong></div>
        </div>
        <div><span class="muted">العنوان:</span> <strong>${esc(r.title)}</strong></div>
        ${r.notes ? `<div><span class="muted">ملاحظات:</span><div>${esc(r.notes)}</div></div>` : ""}

        <div class="actions-row">
          ${canSeen && !r.seen_by_co ? `<button id="btn-mark-seen-one" class="btn btn-primary btn-sm">👁 تعليم (شاهدها القائد)</button>` : ""}
        </div>

        <div>
          <h4 style="margin:8px 0">المرفقات (${r.attachments.length})</h4>
          <div class="form-stack">
            ${r.attachments.length ? r.attachments.map((a) => `
              <div class="att-item">
                <div>
                  <div><strong>📎 ${esc(a.file_name || a.display_path)}</strong></div>
                  <div class="muted" style="font-size:11px;word-break:break-all">${esc(a.display_path)}</div>
                </div>
                <div class="actions-row">
                  <a class="btn btn-sm btn-primary" href="${authedUrl(`/api/attachments/${kind}/${a.id}/file`)}" target="_blank">معاينة</a>
                  <a class="btn btn-sm btn-secondary" href="${authedUrl(`/api/attachments/${kind}/${a.id}/file?download=true`)}">تنزيل</a>
                  <button class="btn btn-sm btn-ghost open-local-btn" data-id="${a.id}" title="فتح الملف على جهازك المحلي">فتح على الجهاز</button>
                </div>
              </div>
            `).join("") : `<div class="muted">لا توجد مرفقات.</div>`}
          </div>
        </div>
      </div>
    `);
    const seenBtn = $("#btn-mark-seen-one", modal);
    if (seenBtn) {
      seenBtn.addEventListener("click", async () => {
        try {
          await api(`/api/records/${kind}/mark-seen`, { method: "POST", body: { ids: [cid] } });
          toast("تم التعليم كـ شاهدها القائد.", "success");
          closeModal();
          onRefresh();
        } catch (ex) { toast(ex.message, "error"); }
      });
    }
    $$(".open-local-btn", modal).forEach((b) => b.addEventListener("click", async () => {
      try {
        await api(`/api/attachments/${kind}/${b.dataset.id}/open-local`, { method: "POST" });
        toast("تم فتح الملف على جهازك.", "success");
      } catch (ex) { toast(ex.message, "error"); }
    }));
  }

  async function openRecordForm(kind, cid, onSaved) {
    const [entitiesRes, existing] = await Promise.all([
      api("/api/lookups/entity?active_only=true"),
      cid ? api(`/api/records/${kind}/${cid}`) : Promise.resolve(null),
    ]);
    const entities = entitiesRes.rows || [];
    const r = existing || { type: "وارد", status: "قيد المتابعة", correspondence_date: new Date().toISOString().slice(0, 10) };
    const stagedLinks = [];

    openModal(cid ? "تعديل سجل" : `إضافة ${kind === "signal" ? "إشارة" : "مكاتبة"} جديدة`, `
      <form id="rec-edit-form" class="form-stack">
        <div class="form-grid">
          <label class="field">
            <span>النوع</span>
            <select name="type">
              <option value="وارد" ${r.type === "وارد" ? "selected" : ""}>وارد</option>
              <option value="صادر" ${r.type === "صادر" ? "selected" : ""}>صادر</option>
            </select>
          </label>
          <label class="field">
            <span>الرقم</span>
            <input name="number" required value="${esc(r.number || "")}" />
          </label>
          <label class="field">
            <span>التاريخ</span>
            <input name="correspondence_date" type="date" required value="${esc(r.correspondence_date || "")}" />
          </label>
          <label class="field">
            <span>الحالة</span>
            <select name="status">
              ${(state.boot.statuses || []).map((s) => `<option value="${esc(s)}" ${r.status === s ? "selected" : ""}>${esc(s)}</option>`).join("")}
            </select>
          </label>
        </div>
        <label class="field">
          <span>العنوان / الموضوع</span>
          <input name="title" required value="${esc(r.title || "")}" />
        </label>
        <div class="form-grid">
          <label class="field">
            <span>الجهة (المرسِلة للوارد / المستلِمة للصادر)</span>
            <select name="party_entity_id">
              <option value="">— اختر جهة —</option>
              ${entities.map((e) => {
                const selId = r.type === "وارد" ? r.origin_entity_id : r.recipient_entity_id;
                return `<option value="${e.id}" ${selId === e.id ? "selected" : ""}>${esc(e.name)}</option>`;
              }).join("")}
            </select>
          </label>
          <label class="field">
            <span>تاريخ الاستلام (للوارد)</span>
            <input name="received_at" type="date" value="${esc(r.received_at || "")}" />
          </label>
        </div>
        <label class="field">
          <span>ملاحظات</span>
          <textarea name="notes">${esc(r.notes || "")}</textarea>
        </label>

        <div class="card" style="background:var(--surface-alt)">
          <div style="font-weight:700;margin-bottom:8px">إضافة مرفق (اختياري)</div>
          <div class="form-grid">
            <label class="field">
              <span>رفع ملف من جهازك</span>
              <input id="rec-file-upload" type="file" />
            </label>
            <label class="field">
              <span>أو مسار/رابط مباشر</span>
              <input id="rec-link-input" type="text" placeholder="مثال: Z:\\ملفات\\file.pdf" />
            </label>
          </div>
          <div id="staged-links-list" class="muted" style="font-size:12px;margin-top:6px"></div>
        </div>

        <div class="actions-row" style="justify-content:flex-end">
          <button type="button" class="btn btn-ghost" id="btn-cancel-rec">إلغاء</button>
          <button type="submit" class="btn btn-primary">حفظ</button>
        </div>
      </form>
    `);

    $("#btn-cancel-rec", modal).addEventListener("click", closeModal);
    $("#rec-file-upload", modal).addEventListener("change", async (e) => {
      const file = e.target.files?.[0];
      if (!file) return;
      const fd = new FormData();
      fd.append("file", file);
      try {
        const up = await api(`/api/attachments/upload?kind=${kind}`, { method: "POST", body: fd });
        stagedLinks.push({ name: up.name, link: up.link, description: "" });
        $("#staged-links-list", modal).textContent = `مرفقات جاهزة للحفظ: ${stagedLinks.map((x) => x.name).join("، ")}`;
        toast("تم تجهيز المرفق.", "success");
      } catch (ex) { toast(ex.message, "error"); }
    });

    $("#rec-edit-form", modal).addEventListener("submit", async (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      const ctype = String(fd.get("type") || "وارد");
      const partyId = fd.get("party_entity_id") ? Number(fd.get("party_entity_id")) : null;
      const manualLink = $("#rec-link-input", modal).value.trim();
      const newLinks = [...stagedLinks];
      if (manualLink) newLinks.push({ name: "", link: manualLink, description: "" });

      const payload = {
        type: ctype,
        number: String(fd.get("number") || "").trim(),
        title: String(fd.get("title") || "").trim(),
        correspondence_date: String(fd.get("correspondence_date") || ""),
        status: String(fd.get("status") || "قيد المتابعة"),
        notes: String(fd.get("notes") || "").trim(),
        received_at: ctype === "وارد" ? (String(fd.get("received_at") || "") || null) : null,
        origin_entity_id: ctype === "وارد" ? partyId : null,
        recipient_entity_id: ctype === "صادر" ? partyId : null,
        new_links: newLinks,
        removed_ids: [],
      };
      try {
        await api(cid ? `/api/records/${kind}/${cid}` : `/api/records/${kind}`, {
          method: cid ? "PUT" : "POST",
          body: payload,
        });
        toast("تم الحفظ بنجاح.", "success");
        closeModal();
        onSaved();
      } catch (ex) { toast(ex.message, "error"); }
    });
  }

  // ---------------------------------------------------------------- 3. Follow-up Center
  async function renderFollowup(root) {
    const data = await api("/api/followup");
    const pending = data.pending || [];
    const done = data.done || [];
    root.innerHTML = `
      <div class="page-header">
        <h2>مركز المتابعة <span class="badge badge-warning">${pending.length} معلّق</span></h2>
        <div class="actions-row">
          <a class="btn btn-primary btn-sm" href="${authedUrl("/api/followup/report-html")}" target="_blank">🖨️ طباعة / حفظ PDF</a>
          <a class="btn btn-secondary btn-sm" href="${authedUrl("/api/followup/report-word")}">📝 تصدير Word</a>
        </div>
      </div>

      <div class="card">
        <h3>الأعمال المعلّقة (${pending.length})</h3>
        <div class="table-wrap">
          <table>
            <thead>
              <tr><th>النوع</th><th>الرقم</th><th>العنوان</th><th>المهمة</th><th>الموعد</th><th>الحالة</th><th>إجراء</th></tr>
            </thead>
            <tbody>
              ${pending.length ? pending.map((p) => `
                <tr>
                  <td>${esc(p.kind === "signal" ? "إشارة" : "مكاتبة")}</td>
                  <td><strong>${esc(p.number)}</strong></td>
                  <td>${esc(p.title)}</td>
                  <td>${esc(p.task_label || p.label || "—")}</td>
                  <td>${esc(p.deadline || "—")}</td>
                  <td><span class="badge ${p.overdue ? "badge-danger" : "badge-warning"}">${p.overdue ? "متأخر" : "قيد المتابعة"}</span></td>
                  <td>
                    ${p.presentation_id && can("complete_response")
                      ? `<button class="btn btn-sm btn-success complete-pres-btn" data-id="${p.presentation_id}">✔ إنجاز</button>`
                      : "—"}
                  </td>
                </tr>
              `).join("") : `<tr><td colspan="7" class="empty-cell">لا توجد مهام معلّقة 🎉</td></tr>`}
            </tbody>
          </table>
        </div>
      </div>

      <div class="card">
        <h3>المكتملة حديثاً (${done.length})</h3>
        <div class="table-wrap">
          <table>
            <thead><tr><th>النوع</th><th>الرقم</th><th>العنوان</th><th>التفاصيل</th></tr></thead>
            <tbody>
              ${done.slice(0, 50).map((d) => `
                <tr>
                  <td>${esc(d.kind === "signal" ? "إشارة" : "مكاتبة")}</td>
                  <td><strong>${esc(d.number)}</strong></td>
                  <td>${esc(d.title)}</td>
                  <td>${esc(d.task_label || d.label || "مكتمل")}</td>
                </tr>
              `).join("") || `<tr><td colspan="4" class="empty-cell">لا توجد عناصر.</td></tr>`}
            </tbody>
          </table>
        </div>
      </div>
    `;

    $$(".complete-pres-btn", root).forEach((b) => b.addEventListener("click", () => {
      openModal("إنجاز المهمة", `
        <form id="complete-pres-form" class="form-stack">
          <label class="field">
            <span>ملاحظة الإنجاز / سبب الإغلاق بدون صادر</span>
            <input name="no_outgoing_note" required placeholder="مثال: تم التنفيذ والمتابعة" />
          </label>
          <button class="btn btn-success" type="submit">تأكيد الإنجاز</button>
        </form>
      `);
      $("#complete-pres-form", modal).addEventListener("submit", async (e) => {
        e.preventDefault();
        try {
          await api(`/api/presentations/${b.dataset.id}/complete`, {
            method: "POST",
            body: { no_outgoing_note: new FormData(e.target).get("no_outgoing_note") },
          });
          toast("تم تسجيل الإنجاز.", "success");
          closeModal();
          renderFollowup(root);
        } catch (ex) { toast(ex.message, "error"); }
      });
    }));
  }

  // ---------------------------------------------------------------- 4. Electronic Distribution
  async function renderDistribution(root) {
    const data = await api("/api/distribution?status=all");
    const rows = data.rows || [];
    root.innerHTML = `
      <div class="page-header">
        <h2>التوزيع الإلكتروني <span class="badge badge-info">${rows.length}</span></h2>
      </div>
      <div class="table-wrap">
        <table>
          <thead><tr><th>النوع</th><th>الرقم</th><th>العنوان</th><th>الجهة المستلمة</th><th>الحالة</th><th>إجراء</th></tr></thead>
          <tbody>
            ${rows.length ? rows.map((r) => `
              <tr>
                <td>${esc(r.kind === "signal" ? "إشارة" : "مكاتبة")}</td>
                <td><strong>${esc(r.number || "")}</strong></td>
                <td>${esc(r.title || "")}</td>
                <td>${esc(r.target_name || "—")}</td>
                <td><span class="badge ${r.confirmed_at ? "badge-success" : "badge-warning"}">${r.confirmed_at ? "تم الاطلاع" : "بانتظار التأكيد"}</span></td>
                <td>
                  ${!r.confirmed_at && r.can_confirm ? `
                    <button class="btn btn-sm btn-primary confirm-dist-btn"
                      data-kind="${esc(r.kind)}" data-rid="${r.record_id}"
                      data-tt="${esc(r.target_type)}" data-tid="${r.target_id}">✔ تأكيد الاطلاع</button>
                  ` : "—"}
                </td>
              </tr>
            `).join("") : `<tr><td colspan="6" class="empty-cell">لا توجد توزيعات حالياً.</td></tr>`}
          </tbody>
        </table>
      </div>
    `;
    $$(".confirm-dist-btn", root).forEach((b) => b.addEventListener("click", async () => {
      try {
        await api("/api/distribution/confirm", {
          method: "POST",
          body: {
            kind: b.dataset.kind,
            record_id: Number(b.dataset.rid),
            target_type: b.dataset.tt,
            target_id: Number(b.dataset.tid),
          },
        });
        toast("تم تأكيد الاطلاع بنجاح.", "success");
        renderDistribution(root);
      } catch (ex) { toast(ex.message, "error"); }
    }));
  }

  // ---------------------------------------------------------------- 5. Visits
  async function renderVisits(root) {
    const data = await api("/api/visits");
    const rows = data.rows || [];
    root.innerHTML = `
      <div class="page-header">
        <h2>الزيارات <span class="badge badge-neutral">${rows.length}</span></h2>
        ${can("create") ? `<button id="btn-add-visit" class="btn btn-primary">+ إضافة زيارة</button>` : ""}
      </div>
      <div class="table-wrap">
        <table>
          <thead><tr><th>الشركة</th><th>النوع</th><th>من</th><th>إلى</th><th>المسؤول</th><th>الحالة</th><th>إجراءات</th></tr></thead>
          <tbody>
            ${rows.length ? rows.map((v) => `
              <tr>
                <td><strong>${esc(v.company_name || "—")}</strong></td>
                <td>${esc(v.visit_type_name || "—")}</td>
                <td>${esc(v.start_date)}</td>
                <td>${esc(v.end_date)}</td>
                <td>${esc(v.responsible_name || "—")}</td>
                <td><span class="badge ${v.state.key === "completed" ? "badge-success" : v.state.key === "needs_report" ? "badge-danger" : "badge-info"}">${esc(v.state.label)}</span></td>
                <td>
                  ${can("delete") ? `<button class="btn btn-sm btn-danger-outline del-visit-btn" data-id="${v.id}">حذف</button>` : "—"}
                </td>
              </tr>
            `).join("") : `<tr><td colspan="7" class="empty-cell">لا توجد زيارات مسجلة.</td></tr>`}
          </tbody>
        </table>
      </div>
    `;
    const addBtn = $("#btn-add-visit");
    if (addBtn) addBtn.addEventListener("click", () => openVisitForm(() => renderVisits(root)));
    $$(".del-visit-btn", root).forEach((b) => b.addEventListener("click", async () => {
      if (!(await confirmAction("حذف هذه الزيارة؟"))) return;
      try {
        await api(`/api/visits/${b.dataset.id}`, { method: "DELETE" });
        toast("تم حذف الزيارة.", "success");
        renderVisits(root);
      } catch (ex) { toast(ex.message, "error"); }
    }));
  }

  async function openVisitForm(onSaved) {
    const [companies, types, persons] = await Promise.all([
      api("/api/lookups/company?active_only=true"),
      api("/api/lookups/visit_type?active_only=true"),
      api("/api/lookups/person?active_only=true"),
    ]);
    const today = new Date().toISOString().slice(0, 10);
    openModal("إضافة زيارة جديدة", `
      <form id="visit-form" class="form-stack">
        <div class="form-grid">
          <label class="field"><span>الشركة</span>
            <select name="company_id" required>
              <option value="">— اختر شركة —</option>
              ${(companies.rows || []).map((c) => `<option value="${c.id}">${esc(c.name)}</option>`).join("")}
            </select>
          </label>
          <label class="field"><span>نوع الزيارة</span>
            <select name="visit_type_id" required>
              <option value="">— اختر النوع —</option>
              ${(types.rows || []).map((t) => `<option value="${t.id}">${esc(t.name)}</option>`).join("")}
            </select>
          </label>
          <label class="field"><span>تاريخ البداية</span><input name="start_date" type="date" required value="${today}" /></label>
          <label class="field"><span>تاريخ النهاية</span><input name="end_date" type="date" required value="${today}" /></label>
        </div>
        <label class="field"><span>المسؤول</span>
          <select name="responsible_person_id">
            <option value="">— اختياري —</option>
            ${(persons.rows || []).map((p) => `<option value="${p.id}">${esc(p.label || p.name)}</option>`).join("")}
          </select>
        </label>
        <label class="field"><span>ملاحظات</span><textarea name="notes"></textarea></label>
        <button class="btn btn-primary" type="submit">حفظ الزيارة</button>
      </form>
    `);
    $("#visit-form", modal).addEventListener("submit", async (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      try {
        await api("/api/visits", {
          method: "POST",
          body: {
            company_id: Number(fd.get("company_id")),
            visit_type_id: Number(fd.get("visit_type_id")),
            start_date: fd.get("start_date"),
            end_date: fd.get("end_date"),
            responsible_person_id: fd.get("responsible_person_id") ? Number(fd.get("responsible_person_id")) : null,
            notes: fd.get("notes"),
          },
        });
        toast("تمت إضافة الزيارة.", "success");
        closeModal();
        onSaved();
      } catch (ex) { toast(ex.message, "error"); }
    });
  }

  // ---------------------------------------------------------------- 6. Voyages & Crew Reports
  async function renderVoyages(root) {
    const data = await api("/api/voyages");
    const rows = data.rows || [];
    const sum = data.summary || {};
    root.innerHTML = `
      <div class="page-header">
        <h2>طلعات الإبحار <span class="badge badge-neutral">${sum.count ?? rows.length} طلعة • ${sum.hours ?? 0} س • ${sum.miles ?? 0} ميل</span></h2>
        <div class="actions-row">
          ${can("create") ? `<button id="btn-add-voyage" class="btn btn-primary">+ إضافة طلعة</button>` : ""}
          <a class="btn btn-secondary btn-sm" href="${authedUrl("/api/crew-report/html?kind=totals")}" target="_blank">🖨️ تقرير الطاقم (PDF / طباعة)</a>
          <a class="btn btn-secondary btn-sm" href="${authedUrl("/api/crew-report/word?kind=totals")}">📝 تقرير الطاقم (Word)</a>
        </div>
      </div>
      <div class="table-wrap">
        <table>
          <thead><tr><th>الاسم</th><th>البند</th><th>الموضوع</th><th>البداية</th><th>النهاية</th><th>الساعات / الأميال</th><th>الحالة</th><th>إجراءات</th></tr></thead>
          <tbody>
            ${rows.length ? rows.map((v) => `
              <tr>
                <td><strong>${esc(v.name)}</strong></td>
                <td>${esc(v.category_name || "—")}</td>
                <td>${esc(v.topic || "—")}</td>
                <td>${esc(v.start_at)}</td>
                <td>${esc(v.end_at)}</td>
                <td>${esc(v.sea_hours ?? "—")} س / ${esc(v.nautical_miles ?? "—")} ميل</td>
                <td><span class="badge ${v.state.key === "completed" ? "badge-success" : v.state.key === "needs_completion" ? "badge-danger" : "badge-info"}">${esc(v.state.label)}</span></td>
                <td>
                  ${can("delete") ? `<button class="btn btn-sm btn-danger-outline del-voyage-btn" data-id="${v.id}">حذف</button>` : "—"}
                </td>
              </tr>
            `).join("") : `<tr><td colspan="8" class="empty-cell">لا توجد طلعات مسجلة.</td></tr>`}
          </tbody>
        </table>
      </div>
    `;
    const addBtn = $("#btn-add-voyage");
    if (addBtn) addBtn.addEventListener("click", () => openVoyageForm(() => renderVoyages(root)));
    $$(".del-voyage-btn", root).forEach((b) => b.addEventListener("click", async () => {
      if (!(await confirmAction("حذف هذه الطلعة؟"))) return;
      try {
        await api(`/api/voyages/${b.dataset.id}`, { method: "DELETE" });
        toast("تم حذف الطلعة.", "success");
        renderVoyages(root);
      } catch (ex) { toast(ex.message, "error"); }
    }));
  }

  async function openVoyageForm(onSaved) {
    const cats = await api("/api/lookups/voyage_category?active_only=true");
    openModal("إضافة طلعة إبحار", `
      <form id="voyage-form" class="form-stack">
        <div class="form-grid">
          <label class="field"><span>اسم الطلعة</span><input name="name" required /></label>
          <label class="field"><span>البند</span>
            <select name="category_id" required>
              <option value="">— اختر بنداً —</option>
              ${(cats.rows || []).map((c) => `<option value="${c.id}">${esc(c.name)}</option>`).join("")}
            </select>
          </label>
          <label class="field"><span>البداية</span><input name="start_at" type="datetime-local" required /></label>
          <label class="field"><span>النهاية</span><input name="end_at" type="datetime-local" required /></label>
          <label class="field"><span>ساعات الإبحار</span><input name="sea_hours" type="number" step="0.1" min="0" /></label>
          <label class="field"><span>الأميال البحرية</span><input name="nautical_miles" type="number" step="0.1" min="0" /></label>
        </div>
        <label class="field"><span>الموضوع</span><input name="topic" required /></label>
        <label class="field"><span>ملاحظات</span><textarea name="notes"></textarea></label>
        <button class="btn btn-primary" type="submit">حفظ الطلعة</button>
      </form>
    `);
    $("#voyage-form", modal).addEventListener("submit", async (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      try {
        await api("/api/voyages", {
          method: "POST",
          body: {
            name: fd.get("name"),
            topic: fd.get("topic"),
            category_id: Number(fd.get("category_id")),
            start_at: fd.get("start_at"),
            end_at: fd.get("end_at"),
            sea_hours: fd.get("sea_hours") || null,
            nautical_miles: fd.get("nautical_miles") || null,
            notes: fd.get("notes"),
          },
        });
        toast("تمت إضافة الطلعة.", "success");
        closeModal();
        onSaved();
      } catch (ex) { toast(ex.message, "error"); }
    });
  }

  // ---------------------------------------------------------------- 7. Lookups
  const LOOKUP_TABS = [
    ["entity", "الجهات"],
    ["branch", "الأفرع"],
    ["department", "الأقسام"],
    ["person", "الأفراد والضباط"],
    ["position", "الأعمال الإضافية"],
    ["company", "الشركات"],
    ["visit_type", "أنواع الزيارات"],
    ["voyage_category", "بنود الطلعات"],
    ["voyage_crew", "طاقم الطلعات"],
  ];

  async function renderLookups(root) {
    const kind = state.lookupKind;
    const data = await api(`/api/lookups/${kind}?active_only=false`);
    const rows = data.rows || [];
    root.innerHTML = `
      <div class="page-header"><h2>إدارة القوائم</h2></div>
      <div class="tabs">
        ${LOOKUP_TABS.map(([k, lbl]) => `<button class="tab-btn ${k === kind ? "active" : ""}" data-kind="${k}">${lbl}</button>`).join("")}
      </div>
      <form id="lookup-add-form" class="filter-bar">
        <input name="name" type="text" required placeholder="أضف عنصراً جديداً في القائمة..." />
        <button class="btn btn-primary btn-sm" type="submit">+ إضافة</button>
      </form>
      <div class="table-wrap">
        <table>
          <thead><tr><th>الاسم</th><th>الحالة</th><th>إجراءات</th></tr></thead>
          <tbody>
            ${rows.length ? rows.map((r) => `
              <tr>
                <td><strong>${esc(r.label || r.name)}</strong></td>
                <td><span class="badge ${r.is_active ? "badge-success" : "badge-neutral"}">${r.is_active ? "نشط" : "معطّل"}</span></td>
                <td>
                  <div class="actions-row">
                    <button class="btn btn-sm btn-secondary toggle-lk-btn" data-id="${r.id}" data-active="${r.is_active ? "0" : "1"}">${r.is_active ? "تعطيل" : "تفعيل"}</button>
                    <button class="btn btn-sm btn-danger-outline del-lk-btn" data-id="${r.id}">حذف</button>
                  </div>
                </td>
              </tr>
            `).join("") : `<tr><td colspan="3" class="empty-cell">القائمة فارغة.</td></tr>`}
          </tbody>
        </table>
      </div>
    `;
    $$(".tab-btn", root).forEach((b) => b.addEventListener("click", () => {
      state.lookupKind = b.dataset.kind;
      renderLookups(root);
    }));
    $("#lookup-add-form", root).addEventListener("submit", async (e) => {
      e.preventDefault();
      const name = String(new FormData(e.target).get("name") || "").trim();
      try {
        await api(`/api/lookups/${kind}`, { method: "POST", body: { name } });
        toast("تمت الإضافة.", "success");
        renderLookups(root);
      } catch (ex) { toast(ex.message, "error"); }
    });
    $$(".toggle-lk-btn", root).forEach((b) => b.addEventListener("click", async () => {
      try {
        await api(`/api/lookups/${kind}/${b.dataset.id}/active`, { method: "POST", body: { active: b.dataset.active === "1" } });
        renderLookups(root);
      } catch (ex) { toast(ex.message, "error"); }
    }));
    $$(".del-lk-btn", root).forEach((b) => b.addEventListener("click", async () => {
      if (!(await confirmAction("حذف العنصر؟"))) return;
      try {
        await api(`/api/lookups/${kind}/${b.dataset.id}`, { method: "DELETE" });
        toast("تم الحذف.", "success");
        renderLookups(root);
      } catch (ex) { toast(ex.message, "error"); }
    }));
  }

  // ---------------------------------------------------------------- 8. Admin (Users, Audit, Backup)
  async function renderAdmin(root) {
    const [usersData, auditData] = await Promise.all([
      api("/api/users"),
      api("/api/audit?limit=100"),
    ]);
    root.innerHTML = `
      <div class="page-header">
        <h2>الإدارة والنسخ الاحتياطي</h2>
        <div class="actions-row">
          <button id="btn-new-user" class="btn btn-primary btn-sm">+ مستخدم جديد</button>
          <button id="btn-quick-backup" class="btn btn-secondary btn-sm">💾 تنزيل نسخة احتياطية (ZIP)</button>
          <label class="btn btn-danger-outline btn-sm" style="cursor:pointer">
            ♻️ استعادة نسخة (ZIP)
            <input id="input-restore-zip" type="file" accept=".zip" class="hidden" />
          </label>
        </div>
      </div>

      <div class="card">
        <h3>المستخدمون (${usersData.rows.length})</h3>
        <div class="table-wrap">
          <table>
            <thead><tr><th>المستخدم</th><th>الاسم الكامل</th><th>الدور</th><th>الحالة</th><th>إجراء</th></tr></thead>
            <tbody>
              ${usersData.rows.map((u) => `
                <tr>
                  <td><strong>${esc(u.username)}</strong> ${u.is_commander ? `<span class="badge badge-info">القائد</span>` : ""}</td>
                  <td>${esc(u.full_name)}</td>
                  <td>${esc(u.role_label)}</td>
                  <td><span class="badge ${u.is_active ? "badge-success" : "badge-neutral"}">${u.is_active ? "نشط" : "معطّل"}</span></td>
                  <td>
                    <button class="btn btn-sm btn-secondary toggle-user-btn" data-id="${u.id}" data-active="${u.is_active ? "0" : "1"}">${u.is_active ? "تعطيل" : "تفعيل"}</button>
                  </td>
                </tr>
              `).join("")}
            </tbody>
          </table>
        </div>
      </div>

      <div class="card">
        <h3>سجل العمليات (آخر ${auditData.rows.length})</h3>
        <div class="table-wrap">
          <table>
            <thead><tr><th>الوقت</th><th>المستخدم</th><th>الإجراء</th><th>النوع</th><th>التفاصيل</th></tr></thead>
            <tbody>
              ${auditData.rows.map((a) => `
                <tr>
                  <td>${esc(a.timestamp)}</td>
                  <td>${esc(a.username)}</td>
                  <td><span class="badge badge-neutral">${esc(a.action)}</span></td>
                  <td>${esc(a.entity)} #${esc(a.entity_id ?? "")}</td>
                  <td style="max-width:360px;overflow:hidden;text-overflow:ellipsis">${esc(a.details)}</td>
                </tr>
              `).join("")}
            </tbody>
          </table>
        </div>
      </div>
    `;

    $("#btn-new-user", root).addEventListener("click", () => {
      openModal("إضافة مستخدم جديد", `
        <form id="new-user-form" class="form-stack">
          <label class="field"><span>اسم المستخدم</span><input name="username" required /></label>
          <label class="field"><span>الاسم الكامل</span><input name="full_name" required /></label>
          <label class="field"><span>كلمة المرور</span><input name="password" type="password" required minlength="6" /></label>
          <label class="field"><span>الدور</span>
            <select name="role">
              <option value="viewer">مشاهد</option>
              <option value="editor">محرر</option>
              <option value="admin">مدير النظام</option>
            </select>
          </label>
          <button class="btn btn-primary" type="submit">إنشاء المستخدم</button>
        </form>
      `);
      $("#new-user-form", modal).addEventListener("submit", async (e) => {
        e.preventDefault();
        try {
          await api("/api/users", { method: "POST", body: Object.fromEntries(new FormData(e.target).entries()) });
          toast("تم إنشاء المستخدم.", "success");
          closeModal();
          renderAdmin(root);
        } catch (ex) { toast(ex.message, "error"); }
      });
    });

    $$(".toggle-user-btn", root).forEach((b) => b.addEventListener("click", async () => {
      try {
        await api(`/api/users/${b.dataset.id}`, { method: "PUT", body: { is_active: b.dataset.active === "1" } });
        renderAdmin(root);
      } catch (ex) { toast(ex.message, "error"); }
    }));

    $("#btn-quick-backup", root).addEventListener("click", async () => {
      try {
        const tok = getToken();
        const headers = tok ? { "X-Session-Token": tok } : {};
        const res = await fetch("/api/backup/quick", { method: "POST", credentials: "same-origin", headers });
        if (!res.ok) throw new Error("تعذّر إنشاء النسخة الاحتياطية.");
        const blob = await res.blob();
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = `backup_${new Date().toISOString().slice(0, 10)}.zip`;
        a.click();
        URL.revokeObjectURL(url);
        toast("تم تنزيل النسخة الاحتياطية.", "success");
      } catch (ex) { toast(ex.message, "error"); }
    });

    $("#input-restore-zip", root).addEventListener("change", async (e) => {
      const file = e.target.files?.[0];
      if (!file) return;
      if (!(await confirmAction("تحذير: استعادة النسخة الاحتياطية ستستبدل البيانات الحالية بالكامل. هل تريد المتابعة؟"))) return;
      const fd = new FormData();
      fd.append("file", file);
      try {
        await api("/api/backup/restore", { method: "POST", body: fd });
        toast("تمت استعادة النسخة الاحتياطية بنجاح.", "success");
        await bootstrap();
      } catch (ex) { toast(ex.message, "error"); }
    });
  }

  bootstrap().catch((ex) => toast(ex.message, "error"));
})();
