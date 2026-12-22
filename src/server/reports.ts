import * as XLSX from 'xlsx';
import type { RecordKind, User } from './store.ts';
import { store } from './store.ts';
import { escapeHtml, nowIso, sanitizeSpreadsheetCell, todayIso } from './textutil.ts';

export function buildDashboard(user: User, kindFilter = '') {
  store.require(user, 'view');
  const scopeUser = store.effectiveTargetUser(user, null, false);

  const recs = store.data.records.filter(
    (r) => !r.is_deleted && (!kindFilter || r.kind === kindFilter) && store.recordMatchesScope(r, scopeUser)
  );
  const incoming = recs.filter((r) => r.type === 'وارد').length;
  const outgoing = recs.filter((r) => r.type === 'صادر').length;
  const overdue = recs.filter((r) => store.isRecordOverdue(r)).length;
  const pendingResponses = recs.filter((r) => r.response_required && r.response_status !== 'done').length;

  const visits = store.data.visits
    .filter((v) => !v.is_deleted && store.visitMatchesScope(v, scopeUser))
    .map((v) => ({ ...v, state: store.visitState(v) }));

  const voyages = store.data.voyages
    .filter((v) => !v.is_deleted && store.voyageMatchesScope(v, scopeUser))
    .map((v) => ({ ...v, state: store.voyageState(v) }));

  const totalHours = Number(
    voyages.reduce((acc, v) => acc + (typeof v.sea_hours === 'number' ? v.sea_hours : 0), 0).toFixed(1)
  );
  const totalMiles = Number(
    voyages.reduce((acc, v) => acc + (typeof v.nautical_miles === 'number' ? v.nautical_miles : 0), 0).toFixed(1)
  );

  return {
    dashboard: {
      total: recs.length,
      incoming,
      outgoing,
      overdue,
      pending_responses: pendingResponses,
      response_pending: pendingResponses,
    },
    visits_summary: {
      total: visits.length,
      needs_report: visits.filter((v) => v.state.key === 'needs_report').length,
      ongoing: visits.filter((v) => v.state.key === 'today' || v.state.key === 'ongoing').length,
      upcoming: visits.filter((v) => v.state.key === 'upcoming').length,
    },
    voyages_summary: {
      count: voyages.length,
      hours: totalHours,
      miles: totalMiles,
      needs_completion: voyages.filter((v) => v.state.key === 'needs_completion').length,
      ongoing: voyages.filter((v) => v.state.key === 'ongoing').length,
    },
    unread_notifications: store.notificationCount(user),
  };
}

export function buildFollowupData(user: User, viewAsId: number | null) {
  store.require(user, 'view');
  const scopeUser = store.effectiveTargetUser(user, viewAsId, true);
  const now = nowIso();

  const pending: Record<string, unknown>[] = [];
  const done: Record<string, unknown>[] = [];

  for (const p of store.data.presentations) {
    const rec = store.data.records.find((r) => r.kind === p.kind && r.id === p.record_id && !r.is_deleted);
    if (!rec) continue;
    if (scopeUser && !store.recordMatchesScope(rec, scopeUser) && !store.userMatchesTarget(scopeUser, p.target_type, p.target_id)) {
      continue;
    }
    const isOverdue = !p.completed_at && (p.immediate || (p.deadline ? p.deadline < now : false));
    const item = {
      presentation_id: p.id,
      kind: rec.kind,
      record_id: rec.id,
      type: rec.type,
      number: rec.number,
      title: rec.title,
      party: rec.party,
      purpose: p.purpose,
      task_label: p.purpose === 'response' ? `رد مطلوب (${p.target_name || rec.party || '—'})` : `عرض (${p.target_name || '—'})`,
      label: p.completed_at ? `مكتمل — ${p.no_outgoing_note || 'تم الإنجاز'}` : p.purpose === 'response' ? 'رد مطلوب' : 'عرض مطلوب',
      deadline: p.immediate ? 'فوراً' : p.deadline || '—',
      overdue: isOverdue,
      completed_at: p.completed_at,
    };
    if (p.completed_at) done.push(item);
    else pending.push(item);
  }

  // Also include open records with status === 'قيد المتابعة' that have response_required without an explicit presentation row
  for (const rec of store.data.records) {
    if (rec.is_deleted || !store.recordMatchesScope(rec, scopeUser)) continue;
    if (rec.status === 'قيد المتابعة' && (rec.response_required || rec.presentation_required)) {
      const exists = store.data.presentations.some((p) => p.kind === rec.kind && p.record_id === rec.id);
      if (!exists) {
        pending.push({
          presentation_id: null,
          kind: rec.kind,
          record_id: rec.id,
          type: rec.type,
          number: rec.number,
          title: rec.title,
          party: rec.party,
          purpose: rec.response_required ? 'response' : 'present',
          task_label: rec.response_required ? 'مطلوب الرد' : 'مطلوب العرض',
          label: rec.response_required ? 'مطلوب الرد' : 'مطلوب العرض',
          deadline: rec.response_deadline || rec.presentation_deadline || '—',
          overdue: store.isRecordOverdue(rec),
          completed_at: null,
        });
      }
    }
  }

  return { pending, done };
}

export function printableHtmlWrapper(innerHtml: string, title: string, forWord = false): string {
  const toolbar = forWord
    ? ''
    : `<div class="no-print" style="position:sticky;top:0;z-index:99;background:#0f172a;color:#fff;padding:10px 18px;display:flex;gap:10px;align-items:center;justify-content:space-between;font-family:Cairo,Tahoma,sans-serif;direction:rtl">
        <strong>${escapeHtml(title)}</strong>
        <div style="display:flex;gap:8px">
          <button onclick="window.print()" style="background:#2563eb;color:#fff;border:0;border-radius:8px;padding:8px 16px;font-weight:700;cursor:pointer;font-family:inherit">🖨️ طباعة / حفظ PDF</button>
          <button onclick="window.close()" style="background:#334155;color:#fff;border:0;border-radius:8px;padding:8px 14px;cursor:pointer;font-family:inherit">إغلاق</button>
        </div>
      </div>`;

  return `<!doctype html>
<html lang="ar" dir="rtl">
<head>
<meta charset="utf-8" />
<title>${escapeHtml(title)}</title>
<style>
  body { font-family: "Cairo", "Segoe UI", Tahoma, sans-serif; direction: rtl; color: #0f172a; margin: 0; background: #fff; }
  .sheet { padding: 24px; max-width: 1050px; margin: 0 auto; }
  h1 { margin: 0 0 6px; font-size: 20px; color: #0f2942; }
  .meta { color: #64748b; font-size: 13px; margin-bottom: 18px; }
  table { width: 100%; border-collapse: collapse; margin-bottom: 20px; font-size: 13px; }
  th, td { border: 1px solid #cbd5e1; padding: 8px 10px; text-align: right; }
  th { background: #f1f5f9; color: #0f2942; font-weight: 700; }
  h2 { font-size: 15px; color: #1e3a5f; margin: 18px 0 8px; }
  @media print { .no-print { display: none !important; } }
</style>
</head>
<body>
${toolbar}
<div class="sheet">${innerHtml}</div>
</body>
</html>`;
}

export function buildFollowupReportHtml(user: User, viewAsId: number | null, forWord = false): string {
  const { pending } = buildFollowupData(user, viewAsId);
  const scopeUser = store.effectiveTargetUser(user, viewAsId, true);

  const overdueVisits = store.data.visits
    .filter((v) => !v.is_deleted && store.visitMatchesScope(v, scopeUser))
    .map((v) => ({ ...v, state: store.visitState(v) }))
    .filter((v) => v.state.key === 'needs_report');

  const incompleteVoyages = store.data.voyages
    .filter((v) => !v.is_deleted && store.voyageMatchesScope(v, scopeUser))
    .map((v) => ({ ...v, state: store.voyageState(v) }))
    .filter((v) => v.state.key === 'needs_completion');

  const pendingDists = store.data.distributions.filter((d) => !d.confirmed_at);

  const sections: string[] = [
    `<h1>تقرير المتابعة الشامل</h1>`,
    `<div class="meta">تاريخ الإصدار: ${escapeHtml(nowIso())} • المستخدم: ${escapeHtml(user.full_name || user.username)}</div>`,
  ];

  sections.push(`<h2>1. المكاتبات والإشارات المعلّقة (${pending.length})</h2>`);
  if (pending.length) {
    sections.push(`<table><thead><tr><th>م</th><th>النوع</th><th>الرقم</th><th>الموضوع</th><th>الجهة</th><th>المطلوب</th><th>الموعد</th></tr></thead><tbody>
      ${pending
        .map(
          (p, i) => `<tr>
          <td>${i + 1}</td>
          <td>${p.kind === 'signal' ? 'إشارة' : 'مكاتبة'}</td>
          <td>${escapeHtml(p.number)}</td>
          <td>${escapeHtml(p.title)}</td>
          <td>${escapeHtml(p.party || '—')}</td>
          <td>${escapeHtml(p.task_label)}</td>
          <td>${escapeHtml(p.deadline)}</td>
        </tr>`
        )
        .join('')}
    </tbody></table>`);
  } else {
    sections.push(`<p>لا توجد مكاتبات أو إشارات معلّقة.</p>`);
  }

  sections.push(`<h2>2. التوزيعات بانتظار تأكيد الاطلاع (${pendingDists.length})</h2>`);
  if (pendingDists.length) {
    sections.push(`<table><thead><tr><th>م</th><th>السجل</th><th>الجهة المستلمة</th><th>تاريخ التوزيع</th></tr></thead><tbody>
      ${pendingDists
        .map((d, i) => {
          const rec = store.data.records.find((r) => r.kind === d.kind && r.id === d.record_id);
          return `<tr><td>${i + 1}</td><td>${escapeHtml(rec ? `${rec.number} — ${rec.title}` : `#${d.record_id}`)}</td><td>${escapeHtml(d.target_name)}</td><td>${escapeHtml(d.distributed_at)}</td></tr>`;
        })
        .join('')}
    </tbody></table>`);
  } else {
    sections.push(`<p>لا توجد توزيعات متأخرة.</p>`);
  }

  sections.push(`<h2>3. الزيارات التي تحتاج تقرير نجاح (${overdueVisits.length})</h2>`);
  if (overdueVisits.length) {
    sections.push(`<table><thead><tr><th>م</th><th>الشركة</th><th>نوع الزيارة</th><th>من</th><th>إلى</th><th>الحالة</th></tr></thead><tbody>
      ${overdueVisits
        .map(
          (v, i) => `<tr><td>${i + 1}</td><td>${escapeHtml(store.getLookupName('company', v.company_id) || '—')}</td><td>${escapeHtml(store.getLookupName('visit_type', v.visit_type_id) || v.subject)}</td><td>${escapeHtml(v.start_date)}</td><td>${escapeHtml(v.end_date)}</td><td>${escapeHtml(v.state.label)}</td></tr>`
        )
        .join('')}
    </tbody></table>`);
  } else {
    sections.push(`<p>لا توجد زيارات تنتظر تقريراً.</p>`);
  }

  sections.push(`<h2>4. طلعات الإبحار غير المكتملة (${incompleteVoyages.length})</h2>`);
  if (incompleteVoyages.length) {
    sections.push(`<table><thead><tr><th>م</th><th>اسم الطلعة</th><th>البند</th><th>البداية</th><th>النهاية</th><th>الحالة</th></tr></thead><tbody>
      ${incompleteVoyages
        .map(
          (v, i) => `<tr><td>${i + 1}</td><td>${escapeHtml(v.name)}</td><td>${escapeHtml(store.getLookupName('voyage_category', v.category_id) || '—')}</td><td>${escapeHtml(v.start_at)}</td><td>${escapeHtml(v.end_at)}</td><td>${escapeHtml(v.state.label)}</td></tr>`
        )
        .join('')}
    </tbody></table>`);
  } else {
    sections.push(`<p>لا توجد طلعات غير مكتملة.</p>`);
  }

  return printableHtmlWrapper(sections.join('\n'), 'تقرير المتابعة الشامل', forWord);
}

export function buildCrewReportHtml(user: User, period = 'all', forWord = false): string {
  store.require(user, 'view');
  const voyages = store.data.voyages.filter((v) => !v.is_deleted);
  const totalHours = Number(
    voyages.reduce((acc, v) => acc + (typeof v.sea_hours === 'number' ? v.sea_hours : 0), 0).toFixed(1)
  );
  const totalMiles = Number(
    voyages.reduce((acc, v) => acc + (typeof v.nautical_miles === 'number' ? v.nautical_miles : 0), 0).toFixed(1)
  );

  const persons = store.data.lookups.filter((l) => l.kind === 'person' && l.is_active);
  const personRows = persons.map((p) => {
    const participated = voyages.filter((v) => (v.member_ids || []).includes(p.id));
    const hrs = Number(
      participated.reduce((acc, v) => acc + (typeof v.sea_hours === 'number' ? v.sea_hours : 0), 0).toFixed(1)
    );
    const miles = Number(
      participated.reduce((acc, v) => acc + (typeof v.nautical_miles === 'number' ? v.nautical_miles : 0), 0).toFixed(1)
    );
    return {
      label: store.getLookupName('person', p.id) || p.name,
      voyages: participated.length,
      hours: hrs,
      miles,
    };
  });

  const inner = `
    <h1>تقرير إحصائيات طلعات الإبحار والطاقم</h1>
    <div class="meta">الفترة: ${escapeHtml(period)} • تاريخ الإصدار: ${escapeHtml(todayIso())}</div>
    <table>
      <thead><tr><th>إجمالي الطلعات</th><th>إجمالي ساعات الإبحار</th><th>إجمالي الأميال البحرية</th></tr></thead>
      <tbody><tr><td><strong>${voyages.length}</strong></td><td><strong>${totalHours}</strong></td><td><strong>${totalMiles}</strong></td></tr></tbody>
    </table>
    <h2>تفاصيل الطلعات (${voyages.length})</h2>
    <table>
      <thead><tr><th>م</th><th>اسم الطلعة</th><th>البند</th><th>الموضوع</th><th>البداية</th><th>النهاية</th><th>الساعات</th><th>الأميال</th></tr></thead>
      <tbody>
        ${
          voyages.length
            ? voyages
                .map(
                  (v, i) => `<tr>
              <td>${i + 1}</td>
              <td>${escapeHtml(v.name)}</td>
              <td>${escapeHtml(store.getLookupName('voyage_category', v.category_id) || '—')}</td>
              <td>${escapeHtml(v.topic)}</td>
              <td>${escapeHtml(v.start_at)}</td>
              <td>${escapeHtml(v.end_at)}</td>
              <td>${escapeHtml(v.sea_hours ?? '—')}</td>
              <td>${escapeHtml(v.nautical_miles ?? '—')}</td>
            </tr>`
                )
                .join('')
            : `<tr><td colspan="8" style="text-align:center">لا توجد طلعات مسجلة.</td></tr>`
        }
      </tbody>
    </table>
    <h2>إحصائيات الأفراد والضباط (${personRows.length})</h2>
    <table>
      <thead><tr><th>م</th><th>الاسم</th><th>عدد الطلعات</th><th>الساعات</th><th>الأميال</th></tr></thead>
      <tbody>
        ${
          personRows.length
            ? personRows
                .map(
                  (r, i) => `<tr><td>${i + 1}</td><td>${escapeHtml(r.label)}</td><td>${r.voyages}</td><td>${r.hours}</td><td>${r.miles}</td></tr>`
                )
                .join('')
            : `<tr><td colspan="5" style="text-align:center">لا يوجد أفراد مسجلون في القائمة.</td></tr>`
        }
      </tbody>
    </table>
  `;

  return printableHtmlWrapper(inner, 'تقرير إحصائيات طلعات الإبحار والطاقم', forWord);
}

export function buildRecordsExcelBuffer(rows: Record<string, unknown>[], kind: RecordKind): Buffer {
  const sheetRows = rows.map((r) => ({
    النوع: sanitizeSpreadsheetCell(r.type),
    الرقم: sanitizeSpreadsheetCell(r.number),
    العنوان: sanitizeSpreadsheetCell(r.title),
    التاريخ: sanitizeSpreadsheetCell(r.correspondence_date || ''),
    الجهة: sanitizeSpreadsheetCell(r.party || ''),
    الحالة: sanitizeSpreadsheetCell(r.status || ''),
    'شاهدها القائد': r.seen_by_co ? 'نعم' : 'لا',
    ملاحظات: sanitizeSpreadsheetCell(r.notes || ''),
  }));
  const ws = XLSX.utils.json_to_sheet(sheetRows.length ? sheetRows : [{ ملاحظة: 'لا توجد سجلات' }]);
  const wb = XLSX.utils.book_new();
  XLSX.utils.book_append_sheet(wb, ws, kind === 'signal' ? 'الإشارات' : 'المكاتبات');
  return XLSX.write(wb, { type: 'buffer', bookType: 'xlsx' }) as Buffer;
}
