from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    """مستخدم النظام. الدور يحدد الصلاحيات: المدير يُنشئ ويُسند المهام، وعضو الفريق يُحدّث حالتها."""

    class Role(models.TextChoices):
        MANAGER = "manager", "مدير"
        MEMBER = "member", "عضو فريق"

    role = models.CharField("الدور", max_length=20, choices=Role.choices, default=Role.MEMBER)
    job_title = models.CharField("المسمى الوظيفي", max_length=150, blank=True)

    class Meta:
        verbose_name = "مستخدم"
        verbose_name_plural = "المستخدمون"
        ordering = ["first_name", "last_name", "username"]

    def __str__(self):
        return self.display_name

    @property
    def display_name(self):
        return self.get_full_name() or self.username

    @property
    def is_manager(self):
        # مدير النظام (superuser) يملك صلاحيات المدير تلقائياً
        return self.role == self.Role.MANAGER or self.is_superuser
