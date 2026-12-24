# AGENTS.md — إرشادات العمل التلقائية للوكلاء على هذا المشروع

> هذا الملف يُقرأ تلقائياً من أي وكيل (Antigravity / AI Agent) يفتح هذا المستودع من أي حساب.

## 1. قبل البدء في أي مهمة
- **اقرأ ملف [`HANDOFF.md`](./HANDOFF.md) أولاً** لمعرفة آخر حالة وصل إليها المشروع، ما تم إنجازه، وما هي الخطوة التالية.
- تواصل مع المستخدم باللغة العربية (واضحة ومختصرة).

## 2. القواعد الإلزامية للمشروع
1. **العمل بدون إنترنت (100% Offline)**:
   - يُمنع إضافة أي روابط CDN خارجية (خطوط، أيقونات، مكتبات JS/CSS) داخل `web/static/`.
   - اختبار `tests/test_web_localhost.py::test_01_offline_assets_and_localhost_guard` يفرض ذلك.
2. **التطابق التام بين الخادمين (`web/server.py` و `server.ts`)**:
   - أي مسار API جديد أو تعديل في `web/server.py` (Python FastAPI) **يجب** عكسه بنفس الشكل في `server.ts` + `src/server/` (Node/Express لـ AI Studio).
   - تأكد دائماً أن عدد المسارات متطابق 100% بينهما.
3. **الأمان الحكومي (Gov Security Hardening)**:
   - لا تُعطّل أياً من طبقات الأمان المضافة: قفل تسجيل الدخول، انتهاء الجلسة بالخمول، منع `?token=` خارج iframe، ترويسات CSP/HSTS، العلامة المائية (DLP Watermark)، تشفير النسخ الاحتياطية AES-256-GCM (`.csbak`)، وسلسلة التحقق من سلامة سجل التدقيق (`audit_chain`).
   - الافتراضي في `run_web.py` هو الاستماع على `127.0.0.1` فقط (`--lan` و `--https` اختياريان).
4. **نظافة المستودع (Git Hygiene)**:
   - لا ترفع أبداً ملفات بيانات حقيقية أو مؤقتة: `.data/`, `data/`, `logs/`, `storage.json`, `package-lock.json`.
   - لا تعدّل مستودع الديسكتوب القديم (`AshramGitHub/Hossam-app`) — كل العمل موحّد هنا في `AshramGitHub/Hossam-app-web`.

## 3. التحقق قبل كل Commit / Push
شغّل هذه الأوامر وتأكد من نجاحها جميعاً:
```bash
node --check web/static/app.js
npm run lint
python3 -m unittest tests.test_web_localhost tests.test_security_hardening tests.test_phase9_notifications_backup tests.test_phase10_tables_ordering -v
```

## 4. قاعدة التحديث المستمر (مهم جداً!)
- **قبل إنهاء أي مهمة وعمل `git push`**: حدّث ملف [`HANDOFF.md`](./HANDOFF.md) بآخر التعديلات، رقم الـ commit، حالة الاختبارات، والخطوة التالية — حتى يتمكن أي حساب آخر من استكمال العمل فوراً بدون أي فقدان للسياق.
