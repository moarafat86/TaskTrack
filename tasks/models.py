from datetime import timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.urls import reverse
from django.utils import timezone


class Project(models.Model):
    """مشروع/مبادرة يمكن ربط المهام بها (اختياري)."""

    name = models.CharField("اسم المشروع", max_length=200)
    code = models.CharField("الرمز", max_length=30, blank=True)
    description = models.TextField("الوصف", blank=True)
    is_active = models.BooleanField("نشط", default=True)
    created_at = models.DateTimeField("تاريخ الإنشاء", auto_now_add=True)

    class Meta:
        verbose_name = "مشروع"
        verbose_name_plural = "المشاريع"
        ordering = ["name"]

    def __str__(self):
        return f"{self.code} — {self.name}" if self.code else self.name


class TaskQuerySet(models.QuerySet):
    def open(self):
        return self.exclude(status__in=Task.CLOSED_STATUSES)

    def closed(self):
        return self.filter(status__in=Task.CLOSED_STATUSES)

    def overdue(self):
        return self.open().filter(due_date__lt=timezone.localdate())

    def due_soon(self, days=7):
        today = timezone.localdate()
        return self.open().filter(due_date__gte=today, due_date__lte=today + timedelta(days=days))

    def assigned_to(self, user):
        return self.filter(assignees=user)


class Task(models.Model):
    class Status(models.TextChoices):
        NOT_STARTED = "not_started", "لم تبدأ"
        IN_PROGRESS = "in_progress", "قيد التنفيذ"
        ON_HOLD = "on_hold", "متوقفة"
        UNDER_REVIEW = "under_review", "بانتظار المراجعة"
        COMPLETED = "completed", "مكتملة"
        CANCELLED = "cancelled", "ملغاة"

    class Priority(models.TextChoices):
        LOW = "low", "منخفضة"
        MEDIUM = "medium", "متوسطة"
        HIGH = "high", "عالية"
        URGENT = "urgent", "عاجلة"

    CLOSED_STATUSES = (Status.COMPLETED, Status.CANCELLED)
    # الحالات التي يحق لعضو الفريق اختيارها؛ الإغلاق (مكتملة/ملغاة) يكون من المدير بعد المراجعة
    MEMBER_STATUSES = (Status.NOT_STARTED, Status.IN_PROGRESS, Status.ON_HOLD, Status.UNDER_REVIEW)

    title = models.CharField("عنوان المهمة", max_length=250)
    description = models.TextField("التفاصيل", blank=True)
    project = models.ForeignKey(
        Project, verbose_name="المشروع", on_delete=models.SET_NULL, null=True, blank=True, related_name="tasks"
    )
    assignees = models.ManyToManyField(
        settings.AUTH_USER_MODEL, verbose_name="المسؤولون", related_name="assigned_tasks", blank=True
    )
    priority = models.CharField("الأولوية", max_length=20, choices=Priority.choices, default=Priority.MEDIUM)
    status = models.CharField("الحالة", max_length=20, choices=Status.choices, default=Status.NOT_STARTED)
    progress = models.PositiveSmallIntegerField(
        "نسبة الإنجاز %", default=0, validators=[MinValueValidator(0), MaxValueValidator(100)]
    )
    start_date = models.DateField("تاريخ البداية")
    due_date = models.DateField("تاريخ النهاية")
    completed_at = models.DateTimeField("تاريخ الإغلاق", null=True, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="أنشأها",
        on_delete=models.SET_NULL,
        null=True,
        related_name="created_tasks",
    )
    created_at = models.DateTimeField("تاريخ الإنشاء", auto_now_add=True)
    updated_at = models.DateTimeField("آخر تحديث", auto_now=True)

    objects = TaskQuerySet.as_manager()

    class Meta:
        verbose_name = "مهمة"
        verbose_name_plural = "المهام"
        ordering = ["due_date", "id"]
        indexes = [models.Index(fields=["status", "due_date"])]

    def __str__(self):
        return self.title

    def get_absolute_url(self):
        return reverse("tasks:detail", args=[self.pk])

    def clean(self):
        if self.start_date and self.due_date and self.due_date < self.start_date:
            raise ValidationError({"due_date": "تاريخ النهاية يجب أن يكون بعد تاريخ البداية أو مساوياً له."})

    def save(self, *args, **kwargs):
        if self.status == self.Status.COMPLETED:
            self.progress = 100
            if not self.completed_at:
                self.completed_at = timezone.now()
        elif self.status != self.Status.CANCELLED:
            self.completed_at = None
        super().save(*args, **kwargs)

    # ---- خصائص مساعدة للعرض ----
    @property
    def is_closed(self):
        return self.status in self.CLOSED_STATUSES

    @property
    def is_overdue(self):
        return not self.is_closed and self.due_date < timezone.localdate()

    @property
    def days_remaining(self):
        return (self.due_date - timezone.localdate()).days

    @property
    def duration_days(self):
        return (self.due_date - self.start_date).days + 1

    @property
    def expected_progress(self):
        """النسبة المتوقعة حسب الوقت المنقضي من مدة المهمة، لمقارنتها بالإنجاز الفعلي."""
        today = timezone.localdate()
        if today < self.start_date:
            return 0
        if today >= self.due_date:
            return 100
        elapsed = (today - self.start_date).days + 1
        return round(elapsed * 100 / self.duration_days)

    @property
    def is_behind_schedule(self):
        """متأخرة عن الجدول: الإنجاز الفعلي أقل من المتوقع بأكثر من 20 نقطة."""
        return not self.is_closed and (self.expected_progress - self.progress) > 20

    # ---- الصلاحيات ----
    def can_manage(self, user):
        return user.is_authenticated and user.is_manager

    def can_update(self, user):
        if not user.is_authenticated:
            return False
        if user.is_manager:
            return True
        return not self.is_closed and self.assignees.filter(pk=user.pk).exists()

    def allowed_statuses(self, user):
        if user.is_manager:
            return list(self.Status.choices)
        return [(value, label) for value, label in self.Status.choices if value in self.MEMBER_STATUSES]


class TaskUpdate(models.Model):
    """سجل تحديثات المهمة: تعليق، تغيير حالة/نسبة إنجاز، أو حدث نظام (تعديل تواريخ، إعادة إسناد...)."""

    class Kind(models.TextChoices):
        UPDATE = "update", "تحديث"
        SYSTEM = "system", "حدث نظام"

    task = models.ForeignKey(Task, verbose_name="المهمة", on_delete=models.CASCADE, related_name="updates")
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name="بواسطة", on_delete=models.SET_NULL, null=True, related_name="+"
    )
    kind = models.CharField("النوع", max_length=20, choices=Kind.choices, default=Kind.UPDATE)
    note = models.TextField("الملاحظة", blank=True)
    status_from = models.CharField("الحالة السابقة", max_length=20, choices=Task.Status.choices, blank=True)
    status_to = models.CharField("الحالة الجديدة", max_length=20, choices=Task.Status.choices, blank=True)
    progress = models.PositiveSmallIntegerField("نسبة الإنجاز %", null=True, blank=True)
    created_at = models.DateTimeField("التاريخ", auto_now_add=True)

    class Meta:
        verbose_name = "تحديث مهمة"
        verbose_name_plural = "تحديثات المهام"
        ordering = ["-created_at", "-id"]

    def __str__(self):
        return f"{self.task} — {self.created_at:%Y-%m-%d}"

    @property
    def status_changed(self):
        return bool(self.status_to) and self.status_from != self.status_to
