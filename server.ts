import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import cookieParser from 'cookie-parser';
import express from 'express';
import type { NextFunction, Request, Response } from 'express';
import multer from 'multer';
import {
  buildCrewReportHtml,
  buildDashboard,
  buildFollowupData,
  buildFollowupReportHtml,
  buildRecordsExcelBuffer,
} from './src/server/reports.ts';
import type { LookupKind, RecordKind, User } from './src/server/store.ts';
import {
  ATTACH_DIR,
  AppError,
  LOOKUP_KINDS,
  PERMISSIONS,
  PermissionDenied,
  ROLES,
  STATUSES,
  VIEW_MODE_LABELS,
  hashPassword,
  store,
  validatePassword,
  verifyPassword,
} from './src/server/store.ts';
import {
  checkSafeAttachment,
  isUrl,
  normalizeArabic,
  nowIso,
  safeFilename,
  todayIso,
} from './src/server/textutil.ts';

const PORT = Number(process.env.PORT || 3000);
const COOKIE_NAME = 'cs_local_session';
const PUBLIC_DIR = path.resolve(process.cwd(), 'public');
const STATIC_DIR = path.join(PUBLIC_DIR, 'static');
const RESOURCES_DIR = path.join(PUBLIC_DIR, 'resources');

interface SessionEntry {
  userId: number;
  viewAs: number | null;
}

const sessions = new Map<string, SessionEntry>();

interface AuthedState {
  sessionToken: string | null;
  currentUser: User | null;
  viewAs: number | null;
}

const requestAuth = new WeakMap<object, AuthedState>();

function getAuth(req: object): AuthedState {
  return requestAuth.get(req) ?? { sessionToken: null, currentUser: null, viewAs: null };
}

function createSession(user: User): string {
  const tok = crypto.randomBytes(24).toString('base64url');
  sessions.set(tok, { userId: user.id, viewAs: null });
  return tok;
}

function setSessionCookie(req: Request, res: Response, token: string): void {
  const isHttps = req.secure || req.headers['x-forwarded-proto'] === 'https';
  res.cookie(COOKIE_NAME, token, {
    httpOnly: true,
    sameSite: isHttps ? 'none' : 'lax',
    secure: isHttps,
    path: '/',
  });
}

function clearSessionCookie(req: Request, res: Response): void {
  const isHttps = req.secure || req.headers['x-forwarded-proto'] === 'https';
  res.clearCookie(COOKIE_NAME, {
    path: '/',
    sameSite: isHttps ? 'none' : 'lax',
    secure: isHttps,
  });
}

function parseKind(raw: string): RecordKind {
  if (raw !== 'correspondence' && raw !== 'signal') {
    throw new AppError('نوع السجل غير معروف.');
  }
  return raw;
}

function parseLookupKind(raw: string): LookupKind {
  if (!LOOKUP_KINDS.includes(raw as LookupKind)) {
    throw new AppError('نوع القائمة غير معروف.');
  }
  return raw as LookupKind;
}

const app = express();
app.set('trust proxy', 1);
app.use(express.json({ limit: '10mb' }));
app.use(cookieParser());

const uploadMem = multer({ storage: multer.memoryStorage(), limits: { fileSize: 25 * 1024 * 1024 } });

// Session middleware (supports both HttpOnly cookie and X-Session-Token header for cross-origin iframes)
app.use((req: Request, res: Response, next: NextFunction) => {
  const headerTok = typeof req.headers['x-session-token'] === 'string' ? req.headers['x-session-token'].trim() : '';
  const cookieTok = typeof req.cookies?.[COOKIE_NAME] === 'string' ? req.cookies[COOKIE_NAME] : '';
  const queryTok = typeof req.query.token === 'string' ? req.query.token.trim() : '';
  const tok = cookieTok || headerTok || queryTok || null;

  const state: AuthedState = { sessionToken: tok, currentUser: null, viewAs: null };

  if (tok) {
    const entry = sessions.get(tok);
    if (entry) {
      const user = store.data.users.find((u) => u.id === entry.userId && u.is_active) || null;
      if (user) {
        state.currentUser = user;
        state.viewAs = entry.viewAs;
      } else {
        sessions.delete(tok);
      }
    }
  }
  requestAuth.set(req, state);

  if (req.path.startsWith('/api/')) {
    res.setHeader('Cache-Control', 'no-store');
  }
  res.setHeader('X-Content-Type-Options', 'nosniff');
  next();
});

// Static assets
if (fs.existsSync(STATIC_DIR)) {
  app.use('/static', express.static(STATIC_DIR));
}
if (fs.existsSync(RESOURCES_DIR)) {
  app.use('/resources', express.static(RESOURCES_DIR));
}

app.get('/', (_req, res) => {
  const indexPath = path.join(STATIC_DIR, 'index.html');
  if (!fs.existsSync(indexPath)) {
    res.status(500).send('<h1>واجهة النظام غير موجودة</h1>');
    return;
  }
  res.sendFile(indexPath);
});

app.get('/api/health', (_req, res) => {
  res.json({ status: 'ok', mode: 'web' });
});

// ---------------------------------------------------------------- Auth & Scope
app.get('/api/bootstrap', (req, res) => {
  const aReq = getAuth(req);
  const hasUsers = store.data.users.length > 0;
  const me = aReq.currentUser;
  if (!me) {
    res.json({
      has_users: hasUsers,
      authenticated: false,
      user: null,
      roles: ROLES,
      statuses: STATUSES,
    });
    return;
  }

  const perms: Record<string, boolean> = {};
  for (const k of Object.keys(PERMISSIONS)) {
    perms[k] = store.can(me, k);
  }

  const viewAsUser =
    aReq.viewAs && store.can(me, 'manage_users')
      ? store.data.users.find((u) => u.id === aReq.viewAs && u.is_active) || null
      : null;

  res.json({
    has_users: hasUsers,
    authenticated: true,
    user: {
      id: me.id,
      username: me.username,
      full_name: me.full_name,
      role: me.role,
      role_label: ROLES[me.role] || me.role,
      person_id: me.person_id,
      branch_id: me.branch_id,
    },
    permissions: perms,
    is_commander: store.data.commander_user_id === me.id,
    view_mode: me.view_mode,
    view_mode_labels: VIEW_MODE_LABELS,
    account_info: store.accountInfo(me),
    view_as: viewAsUser ? store.accountRow(viewAsUser) : null,
    unread_notifications: store.notificationCount(me),
    roles: ROLES,
    statuses: STATUSES,
  });
});

app.post('/api/auth/first-run', (req, res) => {
  if (store.data.users.length > 0) {
    throw new AppError('تم إعداد النظام مسبقاً. يرجى تسجيل الدخول.');
  }
  const username = String(req.body?.username || '').trim();
  const fullName = String(req.body?.full_name || '').trim();
  const password = String(req.body?.password || '');
  if (!username) throw new AppError('أدخل اسم المستخدم.');
  if (!fullName) throw new AppError('أدخل الاسم الكامل.');
  validatePassword(password);

  const admin: User = {
    id: store.nextId(),
    username,
    full_name: fullName,
    password_hash: hashPassword(password),
    role: 'admin',
    is_active: true,
    person_id: null,
    branch_id: null,
    view_mode: 'all',
  };
  store.data.users.push(admin);
  store.data.commander_user_id = admin.id;
  store.audit(admin, 'init', 'user', admin.id, `إنشاء حساب المدير الأول: ${username}`);
  store.save();

  const tok = createSession(admin);
  setSessionCookie(req, res, tok);
  res.json({ ok: true, username: admin.username, token: tok });
});

app.post('/api/auth/login', (req, res) => {
  const username = String(req.body?.username || '').trim();
  const password = String(req.body?.password || '');
  const user = store.data.users.find((u) => u.username.toLowerCase() === username.toLowerCase());
  if (!user || !user.is_active || !verifyPassword(password, user.password_hash)) {
    res.status(401).json({ detail: 'اسم المستخدم أو كلمة المرور غير صحيحة.' });
    return;
  }
  const tok = createSession(user);
  setSessionCookie(req, res, tok);
  res.json({ ok: true, username: user.username, role: user.role, token: tok });
});

app.post('/api/auth/logout', (req, res) => {
  const aReq = getAuth(req);
  if (aReq.sessionToken) sessions.delete(aReq.sessionToken);
  clearSessionCookie(req, res);
  res.json({ ok: true });
});

app.post('/api/auth/password', (req, res) => {
  const me = store.require(getAuth(req).currentUser, 'self_service');
  const oldPass = String(req.body?.old_password || '');
  const newPass = String(req.body?.new_password || '');
  if (!verifyPassword(oldPass, me.password_hash)) {
    throw new AppError('كلمة المرور الحالية غير صحيحة.');
  }
  validatePassword(newPass);
  me.password_hash = hashPassword(newPass);
  store.audit(me, 'change_password', 'user', me.id, 'تغيير كلمة المرور');
  store.save();
  res.json({ ok: true });
});

app.post('/api/scope/mode', (req, res) => {
  const aReq = getAuth(req);
  const me = store.require(aReq.currentUser, 'view');
  const mode = String(req.body?.mode || '');
  if (mode !== 'mine' && mode !== 'all') throw new AppError('نطاق عرض غير معروف.');
  me.view_mode = mode;
  if (aReq.sessionToken && sessions.has(aReq.sessionToken)) {
    sessions.get(aReq.sessionToken)!.viewAs = null;
  }
  store.save();
  res.json({ mode });
});

app.get('/api/scope/accounts', (req, res) => {
  store.require(getAuth(req).currentUser, 'manage_users');
  const accounts = store.data.users
    .filter((u) => u.is_active)
    .map((u) => store.accountRow(u));
  res.json({ accounts });
});

app.post('/api/scope/view-as', (req, res) => {
  const aReq = getAuth(req);
  store.require(aReq.currentUser, 'manage_users');
  const uid = req.body?.user_id ? Number(req.body.user_id) : null;
  if (!uid) {
    if (aReq.sessionToken && sessions.has(aReq.sessionToken)) {
      sessions.get(aReq.sessionToken)!.viewAs = null;
    }
    res.json({ view_as: null });
    return;
  }
  const target = store.data.users.find((u) => u.id === uid && u.is_active);
  if (!target) throw new AppError('الحساب المختار غير موجود أو غير مفعّل.');
  if (aReq.sessionToken && sessions.has(aReq.sessionToken)) {
    sessions.get(aReq.sessionToken)!.viewAs = uid;
  }
  res.json({ view_as: store.accountRow(target) });
});

// ---------------------------------------------------------------- Dashboard & Notifications
app.get('/api/dashboard', (req, res) => {
  const me = store.require(getAuth(req).currentUser, 'view');
  const kind = String(req.query.kind || '');
  res.json(buildDashboard(me, kind));
});

app.get('/api/notifications', (req, res) => {
  const me = store.require(getAuth(req).currentUser, 'view');
  const limit = Math.min(500, Math.max(1, Number(req.query.limit || 100)));
  res.json(store.notificationItems(me, limit));
});

app.post('/api/notifications/:audit_id/read', (req, res) => {
  const me = store.require(getAuth(req).currentUser, 'view');
  const unread = store.markNotificationRead(me, Number(req.params.audit_id));
  res.json({ ok: true, unread });
});

app.post('/api/notifications/read-all', (req, res) => {
  const me = store.require(getAuth(req).currentUser, 'view');
  store.markAllNotificationsRead(me);
  res.json({ ok: true, unread: 0 });
});

// ---------------------------------------------------------------- Records
app.get('/api/records/:kind', (req, res) => {
  const me = store.require(getAuth(req).currentUser, 'view');
  const kind = parseKind(req.params.kind);
  res.json(
    store.listRecords(me, kind, {
      text: String(req.query.text || ''),
      ctype: String(req.query.ctype || ''),
      status: String(req.query.status || ''),
      seen: String(req.query.seen || ''),
      overdue: req.query.overdue === 'true' || req.query.overdue === '1',
      favorites_only: req.query.favorites_only === 'true' || req.query.favorites_only === '1',
      date_from: req.query.date_from ? String(req.query.date_from) : undefined,
      date_to: req.query.date_to ? String(req.query.date_to) : undefined,
      sort: String(req.query.sort || 'date_desc'),
      limit: Number(req.query.limit || 100),
      offset: Number(req.query.offset || 0),
    })
  );
});

app.get('/api/records/:kind/export-excel', (req, res) => {
  const me = store.require(getAuth(req).currentUser, 'export');
  const kind = parseKind(req.params.kind);
  const listed = store.listRecords(me, kind, {
    text: String(req.query.text || ''),
    ctype: String(req.query.ctype || ''),
    status: String(req.query.status || ''),
    seen: String(req.query.seen || ''),
    overdue: req.query.overdue === 'true' || req.query.overdue === '1',
    favorites_only: req.query.favorites_only === 'true' || req.query.favorites_only === '1',
    date_from: req.query.date_from ? String(req.query.date_from) : undefined,
    date_to: req.query.date_to ? String(req.query.date_to) : undefined,
    limit: 10000,
    offset: 0,
  });
  const buf = buildRecordsExcelBuffer(listed.rows, kind);
  const fname = `${kind}_${todayIso()}.xlsx`;
  res.setHeader('Content-Type', 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet');
  res.setHeader('Content-Disposition', `attachment; filename="${fname}"`);
  res.send(buf);
});

app.get('/api/records/:kind/:cid', (req, res) => {
  const me = store.require(getAuth(req).currentUser, 'view');
  const kind = parseKind(req.params.kind);
  const cid = Number(req.params.cid);
  const rec = store.data.records.find((r) => r.kind === kind && r.id === cid && !r.is_deleted);
  if (!rec) throw new AppError('السجل غير موجود.', 404);
  res.json(store.recordDict(rec, me));
});

app.post('/api/records/:kind', (req, res) => {
  const me = store.require(getAuth(req).currentUser, 'create');
  const kind = parseKind(req.params.kind);
  const id = store.saveRecord(me, kind, null, req.body || {});
  res.json({ id });
});

app.put('/api/records/:kind/:cid', (req, res) => {
  const me = store.require(getAuth(req).currentUser, 'edit');
  const kind = parseKind(req.params.kind);
  const cid = Number(req.params.cid);
  store.saveRecord(me, kind, cid, req.body || {});
  res.json({ id: cid });
});

app.delete('/api/records/:kind/:cid', (req, res) => {
  const me = store.require(getAuth(req).currentUser, 'delete');
  const kind = parseKind(req.params.kind);
  const cid = Number(req.params.cid);
  const rec = store.data.records.find((r) => r.kind === kind && r.id === cid && !r.is_deleted);
  if (!rec) throw new AppError('السجل غير موجود.', 404);
  rec.is_deleted = true;
  store.audit(me, 'delete', kind, rec.id, `حذف ${kind === 'signal' ? 'إشارة' : 'مكاتبة'} رقم ${rec.number}`);
  store.save();
  res.json({ ok: true });
});

app.post('/api/records/:kind/:cid/favorite', (req, res) => {
  const me = store.require(getAuth(req).currentUser, 'view');
  const kind = parseKind(req.params.kind);
  const cid = Number(req.params.cid);
  const idx = store.data.favorites.findIndex((f) => f.user_id === me.id && f.kind === kind && f.record_id === cid);
  let on = false;
  if (idx >= 0) {
    store.data.favorites.splice(idx, 1);
  } else {
    store.data.favorites.push({ user_id: me.id, kind, record_id: cid });
    on = true;
  }
  store.save();
  res.json({ favorite: on });
});

app.post('/api/records/:kind/mark-seen', (req, res) => {
  const me = getAuth(req).currentUser;
  if (!me) throw new PermissionDenied('يجب تسجيل الدخول أولًا.', 401);
  if (!store.can(me, 'mark_seen') && store.data.commander_user_id !== me.id) {
    throw new PermissionDenied();
  }
  const kind = parseKind(req.params.kind);
  const ids = Array.isArray(req.body?.ids) ? req.body.ids.map(Number) : [];
  const now = nowIso();
  let updated = 0;
  for (const id of ids) {
    const rec = store.data.records.find((r) => r.kind === kind && r.id === id && !r.is_deleted);
    if (rec && !rec.seen_by_co) {
      rec.seen_by_co = true;
      rec.seen_at = now;
      updated += 1;
    }
  }
  if (updated > 0) {
    store.audit(me, 'mark_seen', kind, ids[0] || null, `تعليم ${updated} سجل (شاهدها القائد)`);
    store.save();
  }
  res.json({ updated });
});

// ---------------------------------------------------------------- Attachments
app.post('/api/attachments/upload', uploadMem.single('file'), (req, res) => {
  store.require(getAuth(req).currentUser, 'create');
  const kind = parseKind(String(req.query.kind || 'correspondence'));
  const file = req.file;
  if (!file) throw new AppError('لم يتم اختيار ملف.');
  const origName = safeFilename(file.originalname || 'attachment');
  checkSafeAttachment(origName);

  const month = todayIso().slice(0, 7);
  const dir = path.join(ATTACH_DIR, kind, month);
  fs.mkdirSync(dir, { recursive: true });
  const dest = path.join(dir, `${crypto.randomBytes(4).toString('hex')}_${origName}`);
  fs.writeFileSync(dest, file.buffer);
  res.json({ name: origName, link: dest });
});

app.get('/api/attachments/:kind/:att_id/file', (req, res) => {
  store.require(getAuth(req).currentUser, 'view');
  const kind = parseKind(req.params.kind);
  const attId = Number(req.params.att_id);
  const att = store.data.attachments.find((a) => a.kind === kind && a.id === attId);
  if (!att) throw new AppError('المرفق غير موجود.', 404);
  checkSafeAttachment(att.storage_path);
  if (isUrl(att.storage_path)) {
    res.redirect(att.storage_path);
    return;
  }
  const resolved = path.resolve(att.storage_path);
  if (!resolved.startsWith(ATTACH_DIR) || !fs.existsSync(resolved)) {
    throw new AppError(`تعذّر فتح المرفق: الملف غير موجود على الخادم (${att.file_name}).`, 404);
  }
  const download = req.query.download === 'true' || req.query.download === '1';
  if (download) {
    res.download(resolved, att.file_name);
  } else {
    res.sendFile(resolved);
  }
});

app.post('/api/attachments/:kind/:att_id/open-local', (req, res) => {
  store.require(getAuth(req).currentUser, 'view');
  res.json({ ok: true, note: 'استخدم زر معاينة أو تنزيل لفتح الملف من المتصفح.' });
});

// ---------------------------------------------------------------- Follow-up & Distribution
app.get('/api/followup', (req, res) => {
  const aReq = getAuth(req);
  const me = store.require(aReq.currentUser, 'view');
  res.json(buildFollowupData(me, aReq.viewAs));
});

app.post('/api/presentations/:pid/complete', (req, res) => {
  const me = store.require(getAuth(req).currentUser, 'complete_response');
  const pid = Number(req.params.pid);
  const pres = store.data.presentations.find((p) => p.id === pid);
  if (!pres) throw new AppError('المهمة غير موجودة.', 404);
  pres.completed_at = nowIso();
  pres.completed_by = me.username;
  pres.reply_id = req.body?.reply_id ? Number(req.body.reply_id) : null;
  pres.no_outgoing_note = String(req.body?.no_outgoing_note || '').trim();
  const rec = store.data.records.find((r) => r.kind === pres.kind && r.id === pres.record_id);
  if (rec && pres.purpose === 'response') {
    rec.response_status = 'done';
  }
  store.audit(me, 'complete', pres.kind, pres.record_id, `إنجاز متابعة: ${pres.no_outgoing_note || 'تم الإنجاز'}`);
  store.save();
  res.json({ ok: true });
});

app.get('/api/followup/report-html', (req, res) => {
  const aReq = getAuth(req);
  const me = store.require(aReq.currentUser, 'view');
  res.type('html').send(buildFollowupReportHtml(me, aReq.viewAs, false));
});

app.get('/api/followup/report-word', (req, res) => {
  const aReq = getAuth(req);
  const me = store.require(aReq.currentUser, 'view');
  const html = buildFollowupReportHtml(me, aReq.viewAs, true);
  res.setHeader('Content-Type', 'application/msword; charset=utf-8');
  res.setHeader('Content-Disposition', `attachment; filename="followup_report_${todayIso()}.doc"`);
  res.send(html);
});

app.get('/api/distribution', (req, res) => {
  const aReq = getAuth(req);
  const me = store.require(aReq.currentUser, 'view');
  const scopeUser = store.effectiveTargetUser(me, aReq.viewAs, true);
  const statusFilter = String(req.query.status || 'all');
  const kindFilter = String(req.query.kind || '');
  const textFilter = normalizeArabic(String(req.query.text || ''));

  const rows = store.data.distributions
    .map((d) => {
      const rec = store.data.records.find((r) => r.kind === d.kind && r.id === d.record_id && !r.is_deleted);
      if (!rec) return null;
      if (kindFilter && d.kind !== kindFilter) return null;
      if (statusFilter === 'pending' && d.confirmed_at) return null;
      if (statusFilter === 'confirmed' && !d.confirmed_at) return null;
      if (scopeUser && !store.userMatchesTarget(scopeUser, d.target_type, d.target_id)) return null;
      if (textFilter) {
        const blob = normalizeArabic(`${rec.number} ${rec.title} ${d.target_name}`);
        if (!blob.includes(textFilter)) return null;
      }
      const canConfirm =
        !d.confirmed_at &&
        (me.role === 'admin' || store.userMatchesTarget(me, d.target_type, d.target_id));
      return {
        id: d.id,
        kind: d.kind,
        record_id: d.record_id,
        number: rec.number,
        title: rec.title,
        target_type: d.target_type,
        target_id: d.target_id,
        target_name: d.target_name,
        distributed_at: d.distributed_at,
        opened_at: d.opened_at,
        confirmed_at: d.confirmed_at,
        confirmed_by: d.confirmed_by,
        can_confirm: canConfirm,
      };
    })
    .filter(Boolean);

  res.json({ rows });
});

app.post('/api/distribution/confirm', (req, res) => {
  const me = store.require(getAuth(req).currentUser, 'distribution_receive');
  const kind = parseKind(String(req.body?.kind || 'correspondence'));
  const recordId = Number(req.body?.record_id);
  const targetType = String(req.body?.target_type || '');
  const targetId = Number(req.body?.target_id);
  const dist = store.data.distributions.find(
    (d) => d.kind === kind && d.record_id === recordId && d.target_type === targetType && d.target_id === targetId
  );
  if (!dist) throw new AppError('التوزيعة غير موجودة.', 404);
  if (me.role !== 'admin' && !store.userMatchesTarget(me, targetType, targetId)) {
    throw new PermissionDenied('لا يمكنك تأكيد الاطلاع نيابةً عن جهة أخرى.');
  }
  dist.confirmed_at = nowIso();
  dist.confirmed_by = me.username;
  store.audit(me, 'confirm_dist', kind, recordId, `تأكيد اطلاع (${dist.target_name})`);
  store.save();
  res.json({ ok: true, confirmed_at: dist.confirmed_at });
});

// ---------------------------------------------------------------- Visits
app.get('/api/visits', (req, res) => {
  const me = store.require(getAuth(req).currentUser, 'view');
  const scopeUser = store.effectiveTargetUser(me, null, false);
  const q = normalizeArabic(String(req.query.text || ''));
  const rows = store.data.visits
    .filter((v) => !v.is_deleted && store.visitMatchesScope(v, scopeUser))
    .map((v) => {
      const companyName = store.getLookupName('company', v.company_id);
      const visitTypeName = store.getLookupName('visit_type', v.visit_type_id);
      const responsibleName = store.getLookupName('person', v.responsible_person_id);
      return {
        ...v,
        company_name: companyName,
        visit_type_name: visitTypeName,
        responsible_name: responsibleName,
        state: store.visitState(v),
      };
    })
    .filter((v) => !q || normalizeArabic(`${v.company_name} ${v.visit_type_name} ${v.subject} ${v.responsible_name} ${v.notes}`).includes(q))
    .sort((a, b) => b.start_date.localeCompare(a.start_date));

  res.json({ rows });
});

app.get('/api/visits/:vid', (req, res) => {
  store.require(getAuth(req).currentUser, 'view');
  const v = store.data.visits.find((x) => x.id === Number(req.params.vid) && !x.is_deleted);
  if (!v) throw new AppError('الزيارة غير موجودة.', 404);
  res.json({
    ...v,
    company_name: store.getLookupName('company', v.company_id),
    visit_type_name: store.getLookupName('visit_type', v.visit_type_id),
    responsible_name: store.getLookupName('person', v.responsible_person_id),
    state: store.visitState(v),
  });
});

app.post('/api/visits', (req, res) => {
  const me = store.require(getAuth(req).currentUser, 'create');
  const companyId = Number(req.body?.company_id || 0);
  const visitTypeId = req.body?.visit_type_id ? Number(req.body.visit_type_id) : null;
  const startDate = String(req.body?.start_date || '').slice(0, 10);
  const endDate = String(req.body?.end_date || startDate).slice(0, 10);
  if (!companyId) throw new AppError('اختر الشركة.');
  if (!startDate) throw new AppError('حدد تاريخ البداية.');
  if (endDate < startDate) throw new AppError('تاريخ نهاية الزيارة قبل بدايتها.');

  const visitTypeName = store.getLookupName('visit_type', visitTypeId);
  const subject = String(req.body?.subject || '').trim() || visitTypeName || 'زيارة';
  const v = {
    id: store.nextId(),
    company_id: companyId,
    visit_type_id: visitTypeId,
    subject,
    start_date: startDate,
    end_date: endDate,
    responsible_person_id: req.body?.responsible_person_id ? Number(req.body.responsible_person_id) : null,
    report_owner_type: req.body?.report_owner_type ? String(req.body.report_owner_type) : null,
    report_owner_id: req.body?.report_owner_id ? Number(req.body.report_owner_id) : null,
    is_general: req.body?.targets ? false : true,
    targets: (req.body?.targets || {}) as Record<string, number[]>,
    has_success_report: false,
    notes: String(req.body?.notes || '').trim(),
    created_by: me.username,
    created_at: nowIso(),
    is_deleted: false,
  };
  store.data.visits.push(v);
  store.audit(me, 'visit_add', 'visit', v.id, `إضافة زيارة: ${store.getLookupName('company', companyId)} (${subject})`);
  store.save();
  res.json({ id: v.id });
});

app.put('/api/visits/:vid', (req, res) => {
  const me = store.require(getAuth(req).currentUser, 'edit');
  const v = store.data.visits.find((x) => x.id === Number(req.params.vid) && !x.is_deleted);
  if (!v) throw new AppError('الزيارة غير موجودة.', 404);
  if (req.body?.company_id) v.company_id = Number(req.body.company_id);
  if (req.body?.visit_type_id !== undefined) v.visit_type_id = req.body.visit_type_id ? Number(req.body.visit_type_id) : null;
  if (req.body?.start_date) v.start_date = String(req.body.start_date).slice(0, 10);
  if (req.body?.end_date) v.end_date = String(req.body.end_date).slice(0, 10);
  if (v.end_date < v.start_date) throw new AppError('تاريخ نهاية الزيارة قبل بدايتها.');
  if (req.body?.responsible_person_id !== undefined) {
    v.responsible_person_id = req.body.responsible_person_id ? Number(req.body.responsible_person_id) : null;
  }
  if (req.body?.notes !== undefined) v.notes = String(req.body.notes || '').trim();
  if (req.body?.has_success_report !== undefined) v.has_success_report = Boolean(req.body.has_success_report);
  store.audit(me, 'visit_update', 'visit', v.id, `تعديل زيارة #${v.id}`);
  store.save();
  res.json({ id: v.id });
});

app.delete('/api/visits/:vid', (req, res) => {
  const me = store.require(getAuth(req).currentUser, 'delete');
  const v = store.data.visits.find((x) => x.id === Number(req.params.vid) && !x.is_deleted);
  if (!v) throw new AppError('الزيارة غير موجودة.', 404);
  v.is_deleted = true;
  store.audit(me, 'visit_delete', 'visit', v.id, `حذف زيارة #${v.id}`);
  store.save();
  res.json({ ok: true });
});

// ---------------------------------------------------------------- Voyages & Crew Reports
app.get('/api/voyages', (req, res) => {
  const me = store.require(getAuth(req).currentUser, 'view');
  const scopeUser = store.effectiveTargetUser(me, null, false);
  const q = normalizeArabic(String(req.query.text || ''));
  const stateFilter = String(req.query.state || '');
  const catFilter = req.query.category_id ? Number(req.query.category_id) : null;

  const rows = store.data.voyages
    .filter((v) => !v.is_deleted && store.voyageMatchesScope(v, scopeUser))
    .filter((v) => !catFilter || v.category_id === catFilter)
    .map((v) => ({
      ...v,
      category_name: store.getLookupName('voyage_category', v.category_id),
      requirements: store.voyageRequirements(v),
      state: store.voyageState(v),
    }))
    .filter((v) => !stateFilter || v.state.key === stateFilter)
    .filter((v) => !q || normalizeArabic(`${v.name} ${v.topic} ${v.category_name} ${v.notes}`).includes(q))
    .sort((a, b) => b.start_at.localeCompare(a.start_at));

  const hours = Number(
    rows.reduce((acc, v) => acc + (typeof v.sea_hours === 'number' ? v.sea_hours : 0), 0).toFixed(1)
  );
  const miles = Number(
    rows.reduce((acc, v) => acc + (typeof v.nautical_miles === 'number' ? v.nautical_miles : 0), 0).toFixed(1)
  );

  res.json({ rows, summary: { count: rows.length, hours, miles } });
});

app.get('/api/voyages/stats', (req, res) => {
  store.require(getAuth(req).currentUser, 'view');
  const voyages = store.data.voyages.filter((v) => !v.is_deleted);
  const hours = Number(
    voyages.reduce((acc, v) => acc + (typeof v.sea_hours === 'number' ? v.sea_hours : 0), 0).toFixed(1)
  );
  const miles = Number(
    voyages.reduce((acc, v) => acc + (typeof v.nautical_miles === 'number' ? v.nautical_miles : 0), 0).toFixed(1)
  );
  res.json({ ship: { count: voyages.length, hours, miles }, persons: [] });
});

app.get('/api/voyages/:vid', (req, res) => {
  store.require(getAuth(req).currentUser, 'view');
  const v = store.data.voyages.find((x) => x.id === Number(req.params.vid) && !x.is_deleted);
  if (!v) throw new AppError('الطلعة غير موجودة.', 404);
  res.json({
    ...v,
    category_name: store.getLookupName('voyage_category', v.category_id),
    requirements: store.voyageRequirements(v),
    state: store.voyageState(v),
  });
});

function parseOptionalNumber(val: unknown, label: string): number | null {
  if (val === null || val === undefined || String(val).trim() === '') return null;
  const n = Number(String(val).replace(',', '.').replace('،', '.'));
  if (!Number.isFinite(n) || n < 0) throw new AppError(`${label}: أدخل رقمًا صحيحًا غير سالب.`);
  return n;
}

app.post('/api/voyages', (req, res) => {
  const me = store.require(getAuth(req).currentUser, 'create');
  const name = String(req.body?.name || '').trim();
  const topic = String(req.body?.topic || '').trim();
  const categoryId = Number(req.body?.category_id || 0);
  const startAt = String(req.body?.start_at || '').replace('T', ' ').slice(0, 16);
  const endAt = String(req.body?.end_at || '').replace('T', ' ').slice(0, 16);
  if (!name) throw new AppError('اكتب اسم الطلعة.');
  if (!topic) throw new AppError('اكتب موضوع الطلعة.');
  if (!categoryId) throw new AppError('اختر بند الطلعة.');
  if (!startAt || !endAt || endAt <= startAt) {
    throw new AppError('تاريخ ووقت النهاية يجب أن يكون بعد تاريخ ووقت البداية.');
  }

  const v = {
    id: store.nextId(),
    name,
    topic,
    item_number: String(req.body?.item_number || '').trim(),
    category_id: categoryId,
    start_at: startAt,
    end_at: endAt,
    sea_hours: parseOptionalNumber(req.body?.sea_hours, 'ساعات الإبحار'),
    nautical_miles: parseOptionalNumber(req.body?.nautical_miles, 'الأميال البحرية'),
    crew_list_link: String(req.body?.crew_list_link || '').trim(),
    success_report_id: req.body?.success_report_id ? Number(req.body.success_report_id) : null,
    member_ids: Array.isArray(req.body?.member_ids) ? req.body.member_ids.map(Number) : [],
    notes: String(req.body?.notes || '').trim(),
    created_by: me.username,
    created_at: nowIso(),
    is_deleted: false,
  };
  store.data.voyages.push(v);
  store.audit(me, 'voyage_add', 'voyage', v.id, `إضافة طلعة إبحار: ${name}`);
  store.save();
  res.json({ id: v.id });
});

app.put('/api/voyages/:vid', (req, res) => {
  const me = store.require(getAuth(req).currentUser, 'edit');
  const v = store.data.voyages.find((x) => x.id === Number(req.params.vid) && !x.is_deleted);
  if (!v) throw new AppError('الطلعة غير موجودة.', 404);
  if (req.body?.name) v.name = String(req.body.name).trim();
  if (req.body?.topic) v.topic = String(req.body.topic).trim();
  if (req.body?.category_id) v.category_id = Number(req.body.category_id);
  if (req.body?.start_at) v.start_at = String(req.body.start_at).replace('T', ' ').slice(0, 16);
  if (req.body?.end_at) v.end_at = String(req.body.end_at).replace('T', ' ').slice(0, 16);
  if (req.body?.sea_hours !== undefined) v.sea_hours = parseOptionalNumber(req.body.sea_hours, 'ساعات الإبحار');
  if (req.body?.nautical_miles !== undefined) v.nautical_miles = parseOptionalNumber(req.body.nautical_miles, 'الأميال البحرية');
  if (req.body?.crew_list_link !== undefined) v.crew_list_link = String(req.body.crew_list_link || '').trim();
  if (req.body?.notes !== undefined) v.notes = String(req.body.notes || '').trim();
  store.audit(me, 'voyage_update', 'voyage', v.id, `تعديل طلعة إبحار: ${v.name}`);
  store.save();
  res.json({ id: v.id });
});

app.delete('/api/voyages/:vid', (req, res) => {
  const me = store.require(getAuth(req).currentUser, 'delete');
  const v = store.data.voyages.find((x) => x.id === Number(req.params.vid) && !x.is_deleted);
  if (!v) throw new AppError('الطلعة غير موجودة.', 404);
  v.is_deleted = true;
  store.audit(me, 'voyage_delete', 'voyage', v.id, `حذف طلعة إبحار: ${v.name}`);
  store.save();
  res.json({ ok: true });
});

app.get('/api/crew-report/html', (req, res) => {
  const me = store.require(getAuth(req).currentUser, 'view');
  res.type('html').send(buildCrewReportHtml(me, String(req.query.period || 'all'), false));
});

app.get('/api/crew-report/word', (req, res) => {
  const me = store.require(getAuth(req).currentUser, 'view');
  const html = buildCrewReportHtml(me, String(req.query.period || 'all'), true);
  res.setHeader('Content-Type', 'application/msword; charset=utf-8');
  res.setHeader('Content-Disposition', `attachment; filename="crew_report_${todayIso()}.doc"`);
  res.send(html);
});

// ---------------------------------------------------------------- Lookups
app.get('/api/lookups/:kind', (req, res) => {
  store.require(getAuth(req).currentUser, 'view');
  const kind = parseLookupKind(req.params.kind);
  const activeOnly = req.query.active_only !== 'false' && req.query.active_only !== '0';
  const q = normalizeArabic(String(req.query.text || ''));
  const rows = store.data.lookups
    .filter((l) => l.kind === kind && (!activeOnly || l.is_active))
    .filter((l) => !q || normalizeArabic(`${l.rank || ''} ${l.name}`).includes(q))
    .sort((a, b) => a.sort_order - b.sort_order || a.name.localeCompare(b.name, 'ar'))
    .map((l) => store.lookupRow(l));
  res.json({ rows });
});

app.post('/api/lookups/:kind', (req, res) => {
  const me = store.require(getAuth(req).currentUser, 'manage_lists');
  const kind = parseLookupKind(req.params.kind);
  const name = String(req.body?.name || '').trim();
  if (!name) throw new AppError('أدخل الاسم.');
  const dup = store.data.lookups.find(
    (l) => l.kind === kind && normalizeArabic(l.name) === normalizeArabic(name)
  );
  if (dup) throw new AppError('هذا العنصر موجود بالفعل في القائمة.');
  const item = {
    id: store.nextId(),
    kind,
    name,
    is_active: true,
    sort_order: store.data.lookups.filter((l) => l.kind === kind).length + 1,
    rank: req.body?.rank ? String(req.body.rank).trim() : '',
    crew_category: req.body?.crew_category ? String(req.body.crew_category) : 'other',
    branch_id: req.body?.branch_id ? Number(req.body.branch_id) : null,
    department_id: req.body?.department_id ? Number(req.body.department_id) : null,
    pool: req.body?.pool ? String(req.body.pool) : '',
  };
  store.data.lookups.push(item);
  store.audit(me, 'lookup_add', kind, item.id, `إضافة إلى قائمة (${kind}): ${name}`);
  store.save();
  res.json({ id: item.id });
});

app.put('/api/lookups/:kind/:item_id', (req, res) => {
  const me = store.require(getAuth(req).currentUser, 'manage_lists');
  const kind = parseLookupKind(req.params.kind);
  const item = store.data.lookups.find((l) => l.kind === kind && l.id === Number(req.params.item_id));
  if (!item) throw new AppError('العنصر غير موجود.', 404);
  const name = String(req.body?.name || '').trim();
  if (name) item.name = name;
  if (req.body?.rank !== undefined) item.rank = String(req.body.rank || '').trim();
  if (req.body?.branch_id !== undefined) item.branch_id = req.body.branch_id ? Number(req.body.branch_id) : null;
  if (req.body?.department_id !== undefined) item.department_id = req.body.department_id ? Number(req.body.department_id) : null;
  store.audit(me, 'lookup_update', kind, item.id, `تعديل عنصر قائمة (${kind}): ${item.name}`);
  store.save();
  res.json({ ok: true });
});

app.post('/api/lookups/:kind/:item_id/active', (req, res) => {
  const me = store.require(getAuth(req).currentUser, 'manage_lists');
  const kind = parseLookupKind(req.params.kind);
  const item = store.data.lookups.find((l) => l.kind === kind && l.id === Number(req.params.item_id));
  if (!item) throw new AppError('العنصر غير موجود.', 404);
  item.is_active = Boolean(req.body?.active);
  store.audit(me, 'lookup_active', kind, item.id, `${item.is_active ? 'تفعيل' : 'تعطيل'} ${item.name}`);
  store.save();
  res.json({ ok: true });
});

app.delete('/api/lookups/:kind/:item_id', (req, res) => {
  const me = store.require(getAuth(req).currentUser, 'manage_lists');
  const kind = parseLookupKind(req.params.kind);
  const idx = store.data.lookups.findIndex((l) => l.kind === kind && l.id === Number(req.params.item_id));
  if (idx < 0) throw new AppError('العنصر غير موجود.', 404);
  const [removed] = store.data.lookups.splice(idx, 1);
  store.audit(me, 'lookup_delete', kind, removed.id, `حذف من قائمة (${kind}): ${removed.name}`);
  store.save();
  res.json({ ok: true });
});

// ---------------------------------------------------------------- Admin: Users, Audit, Backup
app.get('/api/users', (req, res) => {
  store.require(getAuth(req).currentUser, 'manage_users');
  const coId = store.data.commander_user_id;
  res.json({
    commander_user_id: coId,
    rows: store.data.users.map((u) => ({
      id: u.id,
      username: u.username,
      full_name: u.full_name,
      role: u.role,
      role_label: ROLES[u.role] || u.role,
      is_active: u.is_active,
      is_commander: u.id === coId,
      person_id: u.person_id,
      branch_id: u.branch_id,
    })),
  });
});

app.post('/api/users', (req, res) => {
  const me = store.require(getAuth(req).currentUser, 'manage_users');
  const username = String(req.body?.username || '').trim();
  const fullName = String(req.body?.full_name || '').trim();
  const password = String(req.body?.password || '');
  const role = String(req.body?.role || 'viewer');
  if (!username) throw new AppError('أدخل اسم المستخدم.');
  if (!ROLES[role]) throw new AppError('الدور غير صحيح.');
  validatePassword(password);
  if (store.data.users.some((u) => u.username.toLowerCase() === username.toLowerCase())) {
    throw new AppError('اسم المستخدم مستخدم بالفعل.');
  }

  const u: User = {
    id: store.nextId(),
    username,
    full_name: fullName || username,
    password_hash: hashPassword(password),
    role,
    is_active: true,
    person_id: req.body?.person_id ? Number(req.body.person_id) : null,
    branch_id: req.body?.branch_id ? Number(req.body.branch_id) : null,
    view_mode: role === 'admin' ? 'all' : 'mine',
  };
  store.data.users.push(u);
  store.audit(me, 'user_add', 'user', u.id, `إضافة مستخدم: ${username} (${ROLES[role]})`);
  store.save();
  res.json({ ok: true, id: u.id });
});

app.put('/api/users/:uid', (req, res) => {
  const me = store.require(getAuth(req).currentUser, 'manage_users');
  const uid = Number(req.params.uid);
  const u = store.data.users.find((x) => x.id === uid);
  if (!u) throw new AppError('المستخدم غير موجود.', 404);

  if (req.body?.is_active === false && u.id === me.id) {
    throw new AppError('لا يمكنك تعطيل حسابك الحالي.');
  }
  if (req.body?.username) u.username = String(req.body.username).trim();
  if (req.body?.full_name !== undefined) u.full_name = String(req.body.full_name).trim();
  if (req.body?.role && ROLES[String(req.body.role)]) u.role = String(req.body.role);
  if (req.body?.is_active !== undefined) u.is_active = Boolean(req.body.is_active);
  if (req.body?.person_id !== undefined) u.person_id = req.body.person_id ? Number(req.body.person_id) : null;
  if (req.body?.branch_id !== undefined) u.branch_id = req.body.branch_id ? Number(req.body.branch_id) : null;
  if (req.body?.new_password) {
    validatePassword(String(req.body.new_password));
    u.password_hash = hashPassword(String(req.body.new_password));
  }
  if (req.body?.is_commander) store.data.commander_user_id = u.id;

  store.audit(me, 'user_update', 'user', u.id, `تحديث حساب المستخدم: ${u.username}`);
  store.save();
  res.json({ ok: true });
});

app.get('/api/audit', (req, res) => {
  store.require(getAuth(req).currentUser, 'view_audit');
  const q = normalizeArabic(String(req.query.text || ''));
  const limit = Math.min(1000, Math.max(1, Number(req.query.limit || 200)));
  const rows = store.data.audit
    .filter((a) => !q || normalizeArabic(`${a.username} ${a.action} ${a.entity} ${a.details}`).includes(q))
    .slice(0, limit);
  res.json({ rows });
});

app.post('/api/backup/quick', (req, res) => {
  const me = store.require(getAuth(req).currentUser, 'backup');
  const includeFiles = req.query.include_files !== 'false';
  const buf = store.createQuickBackupZip(me, includeFiles);
  res.setHeader('Content-Type', 'application/zip');
  res.setHeader('Content-Disposition', `attachment; filename="backup_${todayIso()}.zip"`);
  res.send(buf);
});

app.post('/api/backup/restore', uploadMem.single('file'), (req, res) => {
  const me = store.require(getAuth(req).currentUser, 'restore');
  if (!req.file) throw new AppError('لم يتم اختيار ملف النسخة الاحتياطية.');
  const result = store.restoreFromBackupZip(me, req.file.buffer);
  res.json({ ok: true, result });
});

// Error handler
app.use((err: unknown, _req: Request, res: Response, _next: NextFunction) => {
  if (err instanceof AppError) {
    res.status(err.status).json({ detail: err.message });
    return;
  }
  const msg = err instanceof Error ? err.message : 'حدث خطأ غير متوقع في الخادم.';
  console.error('[server error]', err);
  res.status(500).json({ detail: msg });
});

app.listen(PORT, '0.0.0.0', () => {
  console.log(`CorrespondenceSystem web server running at http://0.0.0.0:${PORT}`);
});
