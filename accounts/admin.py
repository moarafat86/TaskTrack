from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from .models import User


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    list_display = ("username", "get_full_name", "email", "role", "job_title", "is_active")
    list_filter = ("role", "is_active", "is_staff")
    fieldsets = BaseUserAdmin.fieldsets + (("بيانات TaskTrack", {"fields": ("role", "job_title")}),)
    add_fieldsets = BaseUserAdmin.add_fieldsets + (
        ("بيانات TaskTrack", {"fields": ("first_name", "last_name", "email", "role", "job_title")}),
    )
