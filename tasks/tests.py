from datetime import timedelta

from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import User

from .models import Task, TaskUpdate


@override_settings(TASKTRACK_SEND_EMAILS=True, EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class TaskTrackTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.manager = User.objects.create_user("mgr", "mgr@example.com", "pw", role=User.Role.MANAGER)
        cls.member = User.objects.create_user("mem", "mem@example.com", "pw")
        cls.other = User.objects.create_user("oth", "oth@example.com", "pw")
        today = timezone.localdate()
        cls.task = Task.objects.create(
            title="مهمة", start_date=today - timedelta(days=5), due_date=today + timedelta(days=5),
            created_by=cls.manager,
        )
        cls.task.assignees.add(cls.member)

    def _create_payload(self, **overrides):
        today = timezone.localdate()
        data = {
            "title": "مهمة جديدة", "description": "", "project": "", "assignees": [self.member.pk],
            "priority": "high", "start_date": today.isoformat(),
            "due_date": (today + timedelta(days=3)).isoformat(), "status": "not_started", "progress": 0,
        }
        data.update(overrides)
        return data

    # ---- صلاحيات الإنشاء ----
    def test_manager_can_create_and_assign(self):
        self.client.force_login(self.manager)
        resp = self.client.post(reverse("tasks:create"), self._create_payload())
        task = Task.objects.get(title="مهمة جديدة")
        self.assertRedirects(resp, task.get_absolute_url())
        self.assertEqual(list(task.assignees.all()), [self.member])
        self.assertEqual(task.created_by, self.manager)
        self.assertEqual(task.updates.count(), 1)
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn(self.member.email, mail.outbox[0].to)

    def test_member_cannot_create_or_edit(self):
        self.client.force_login(self.member)
        self.assertEqual(self.client.get(reverse("tasks:create")).status_code, 403)
        self.assertEqual(self.client.post(reverse("tasks:create"), self._create_payload()).status_code, 403)
        self.assertEqual(self.client.get(reverse("tasks:edit", args=[self.task.pk])).status_code, 403)
        self.assertEqual(self.client.post(reverse("tasks:delete", args=[self.task.pk])).status_code, 403)

    def test_due_date_must_not_precede_start(self):
        self.client.force_login(self.manager)
        today = timezone.localdate()
        resp = self.client.post(
            reverse("tasks:create"),
            self._create_payload(due_date=(today - timedelta(days=1)).isoformat()),
        )
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(Task.objects.filter(title="مهمة جديدة").exists())

    def test_assignee_required(self):
        self.client.force_login(self.manager)
        resp = self.client.post(reverse("tasks:create"), self._create_payload(assignees=[]))
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(Task.objects.filter(title="مهمة جديدة").exists())

    # ---- تحديث الحالة ----
    def test_assignee_can_update_status(self):
        self.client.force_login(self.member)
        url = self.task.get_absolute_url()
        resp = self.client.post(url, {"status": "in_progress", "progress": 40, "note": "بدأت"})
        self.assertRedirects(resp, url)
        self.task.refresh_from_db()
        self.assertEqual(self.task.status, Task.Status.IN_PROGRESS)
        self.assertEqual(self.task.progress, 40)
        update = self.task.updates.first()
        self.assertEqual((update.status_from, update.status_to, update.author), ("not_started", "in_progress", self.member))
        self.assertEqual(len(mail.outbox), 1)  # إشعار للمدير
        self.assertIn(self.manager.email, mail.outbox[0].to)

    def test_member_cannot_close_task(self):
        self.client.force_login(self.member)
        self.client.post(self.task.get_absolute_url(), {"status": "completed", "progress": 100, "note": "x"})
        self.task.refresh_from_db()
        self.assertEqual(self.task.status, Task.Status.NOT_STARTED)

    def test_non_assignee_cannot_update(self):
        self.client.force_login(self.other)
        resp = self.client.post(self.task.get_absolute_url(), {"status": "in_progress", "note": "x"})
        self.assertEqual(resp.status_code, 403)
        # لكنه يستطيع رؤية المهمة
        self.assertEqual(self.client.get(self.task.get_absolute_url()).status_code, 200)

    def test_empty_update_rejected(self):
        self.client.force_login(self.member)
        resp = self.client.post(self.task.get_absolute_url(), {"status": "not_started", "progress": 0, "note": ""})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(self.task.updates.count(), 0)

    # ---- المراجعة والاعتماد ----
    def test_manager_approves_review(self):
        self.task.status = Task.Status.UNDER_REVIEW
        self.task.save()
        self.client.force_login(self.manager)
        self.client.post(reverse("tasks:review", args=[self.task.pk]), {"action": "approve"})
        self.task.refresh_from_db()
        self.assertEqual(self.task.status, Task.Status.COMPLETED)
        self.assertEqual(self.task.progress, 100)
        self.assertIsNotNone(self.task.completed_at)

    def test_review_rejects_external_next(self):
        self.client.force_login(self.manager)
        resp = self.client.post(
            reverse("tasks:review", args=[self.task.pk]), {"action": "return", "next": "https://evil.example"}
        )
        self.assertRedirects(resp, self.task.get_absolute_url())

    # ---- تعديل المدير يُسجَّل ----
    def test_edit_logs_date_and_assignee_changes(self):
        self.client.force_login(self.manager)
        new_due = self.task.due_date + timedelta(days=7)
        payload = self._create_payload(
            title=self.task.title, start_date=self.task.start_date.isoformat(), due_date=new_due.isoformat(),
            assignees=[self.member.pk, self.other.pk], priority=self.task.priority,
        )
        self.client.post(reverse("tasks:edit", args=[self.task.pk]), payload)
        log = self.task.updates.get(kind=TaskUpdate.Kind.SYSTEM)
        self.assertIn("تاريخ النهاية", log.note)
        self.assertIn(self.other.display_name, log.note)
        self.assertEqual([m.to for m in mail.outbox], [[self.other.email]])

    # ---- الصفحات والاستعلامات ----
    def test_pages_render(self):
        self.client.force_login(self.member)
        for name in ["tasks:dashboard", "tasks:list", "tasks:board"]:
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)
        for scope in ["mine", "overdue", "due_soon", "closed", "all"]:
            self.assertEqual(self.client.get(reverse("tasks:list"), {"scope": scope}).status_code, 200)

    def test_login_required(self):
        resp = self.client.get(reverse("tasks:dashboard"))
        self.assertEqual(resp.status_code, 302)
        self.assertIn(reverse("login"), resp["Location"])

    def test_overdue_queryset(self):
        today = timezone.localdate()
        late = Task.objects.create(title="متأخرة", start_date=today - timedelta(days=9), due_date=today - timedelta(days=1))
        done = Task.objects.create(
            title="منجزة", start_date=today - timedelta(days=9), due_date=today - timedelta(days=1),
            status=Task.Status.COMPLETED,
        )
        overdue = set(Task.objects.overdue())
        self.assertIn(late, overdue)
        self.assertNotIn(done, overdue)
        self.assertNotIn(self.task, overdue)
        self.assertTrue(late.is_overdue)
