from django.contrib import admin

from .models import Project, Task, TaskUpdate


@admin.register(Project)
class ProjectAdmin(admin.ModelAdmin):
    list_display = ("name", "code", "is_active", "created_at")
    list_filter = ("is_active",)
    search_fields = ("name", "code")


class TaskUpdateInline(admin.TabularInline):
    model = TaskUpdate
    extra = 0
    readonly_fields = ("author", "kind", "note", "status_from", "status_to", "progress", "created_at")
    can_delete = False


@admin.register(Task)
class TaskAdmin(admin.ModelAdmin):
    list_display = ("title", "project", "status", "priority", "progress", "start_date", "due_date")
    list_filter = ("status", "priority", "project", "assignees")
    search_fields = ("title", "description")
    filter_horizontal = ("assignees",)
    date_hierarchy = "due_date"
    inlines = [TaskUpdateInline]
