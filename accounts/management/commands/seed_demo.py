"""إنشاء بيانات تجريبية للتجربة المحلية فقط: مدير، أعضاء فريق، مشاريع ومهام."""
from datetime import timedelta

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from accounts.models import User
from tasks.models import Project, Task, TaskUpdate

DEMO_PASSWORD = "Demo@12345"

MEMBERS = [
    ("ahmed", "أحمد", "السالم", "محلل مشاريع"),
    ("sara", "سارة", "العتيبي", "أخصائية حوكمة"),
    ("khaled", "خالد", "الحربي", "منسق مشاريع"),
    ("noura", "نورة", "القحطاني", "محللة بيانات وتقارير"),
]


class Command(BaseCommand):
    help = "ينشئ بيانات تجريبية (للبيئة المحلية فقط). كلمة مرور كل الحسابات: " + DEMO_PASSWORD

    def add_arguments(self, parser):
        parser.add_argument("--force", action="store_true", help="التشغيل حتى لو كانت هناك مهام موجودة")

    @transaction.atomic
    def handle(self, *args, force=False, **options):
        if Task.objects.exists() and not force:
            raise CommandError("توجد مهام بالفعل. استخدم --force إن كنت متأكداً.")

        manager, _ = User.objects.get_or_create(
            username="manager",
            defaults=dict(
                first_name="محمد", last_name="المدير", role=User.Role.MANAGER,
                job_title="مدير مكتب إدارة المشاريع", is_staff=True, is_superuser=True,
            ),
        )
        manager.set_password(DEMO_PASSWORD)
        manager.save()

        members = []
        for username, first, last, title in MEMBERS:
            user, _ = User.objects.get_or_create(
                username=username, defaults=dict(first_name=first, last_name=last, job_title=title)
            )
            user.set_password(DEMO_PASSWORD)
            user.save()
            members.append(user)
        ahmed, sara, khaled, noura = members

        erp, _ = Project.objects.get_or_create(name="تطبيق نظام ERP", defaults={"code": "PRJ-01"})
        gov, _ = Project.objects.get_or_create(name="إطار حوكمة المشاريع", defaults={"code": "PRJ-02"})

        today = timezone.localdate()
        d = lambda n: today + timedelta(days=n)  # noqa: E731
        S, P = Task.Status, Task.Priority
        specs = [
            ("إعداد التقرير الشهري لأداء المحفظة", None, [noura], P.HIGH, S.IN_PROGRESS, 60, d(-10), d(3)),
            ("تحديث سجل المخاطر لمشروع ERP", erp, [ahmed], P.URGENT, S.IN_PROGRESS, 30, d(-14), d(-2)),
            ("مراجعة ميثاق مشروع ERP", erp, [ahmed, sara], P.MEDIUM, S.UNDER_REVIEW, 90, d(-20), d(1)),
            ("إعداد قوالب خطة المشروع الموحدة", gov, [sara], P.MEDIUM, S.NOT_STARTED, 0, d(2), d(16)),
            ("تحديث دليل سياسات الحوكمة", gov, [sara], P.HIGH, S.ON_HOLD, 40, d(-25), d(5)),
            ("جدولة اجتماع لجنة التوجيه", None, [khaled], P.HIGH, S.NOT_STARTED, 0, d(-3), d(-1)),
            ("متابعة طلبات التغيير المعلقة", erp, [khaled], P.MEDIUM, S.IN_PROGRESS, 50, d(-7), d(7)),
            ("بناء لوحة مؤشرات المشاريع", None, [noura, khaled], P.MEDIUM, S.IN_PROGRESS, 20, d(-15), d(10)),
            ("توثيق الدروس المستفادة لمشروع البوابة", None, [ahmed], P.LOW, S.COMPLETED, 100, d(-30), d(-12)),
            ("تحديث مصفوفة الصلاحيات RACI", gov, [sara, noura], P.LOW, S.COMPLETED, 100, d(-21), d(-5)),
        ]
        for title, project, assignees, priority, status, progress, start, due in specs:
            task = Task.objects.create(
                title=title, project=project, priority=priority, status=status, progress=progress,
                start_date=start, due_date=due, created_by=manager,
                description="مهمة تجريبية لأغراض العرض.",
            )
            task.assignees.set(assignees)
            TaskUpdate.objects.create(
                task=task, author=manager, kind=TaskUpdate.Kind.SYSTEM, status_to=S.NOT_STARTED,
                note="إنشاء المهمة وإسنادها إلى: " + "، ".join(u.display_name for u in assignees),
            )
            if status != S.NOT_STARTED:
                TaskUpdate.objects.create(
                    task=task, author=assignees[0], status_from=S.NOT_STARTED, status_to=status,
                    progress=progress, note="تحديث تجريبي على سير العمل.",
                )

        self.stdout.write(self.style.SUCCESS(
            f"تم إنشاء البيانات التجريبية. المستخدمون: manager, {', '.join(m[0] for m in MEMBERS)} "
            f"— كلمة المرور: {DEMO_PASSWORD}"
        ))
