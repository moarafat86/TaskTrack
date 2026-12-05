from datetime import timedelta
from functools import wraps

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Case, Count, IntegerField, Prefetch, Q, Value, When
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from .forms import TaskFilterForm, TaskForm, TaskUpdateForm
from .models import Project, Task, TaskUpdate
from .notifications import notify_assigned, notify_task_updated

User = get_user_model()

PRIORITY_RANK = Case(
    When(priority=Task.Priority.URGENT, then=Value(0)),
    When(priority=Task.Priority.HIGH, then=Value(1)),
    When(priority=Task.Priority.MEDIUM, then=Value(2)),
    default=Value(3),
    output_field=IntegerField(),
)


def manager_required(view):
    @wraps(view)
    @login_required
    def wrapper(request, *args, **kwargs):
        if not request.user.is_manager:
            raise PermissionDenied("هذه الصفحة متاحة للمدير فقط.")
        return view(request, *args, **kwargs)

    return wrapper


def _base_queryset():
    return (
        Task.objects.select_related("project", "created_by")
        .prefetch_related("assignees")
        .annotate(priority_rank=PRIORITY_RANK)
    )


def _apply_filters(request, qs):
    form = TaskFilterForm(request.GET or None)
    if not form.is_valid():
        return form, qs.open()
    data = form.cleaned_data
    scope = data.get("scope")
    if scope == "mine":
        qs = qs.assigned_to(request.user).open()
    elif scope == "overdue":
        qs = qs.overdue()
    elif scope == "due_soon":
        qs = qs.due_soon()
    elif scope == "closed":
        qs = qs.closed()
    elif scope != "all":
        qs = qs.open()
    if data.get("q"):
        qs = qs.filter(Q(title__icontains=data["q"]) | Q(description__icontains=data["q"]))
    if data.get("status"):
        qs = qs.filter(status=data["status"])
    if data.get("priority"):
        qs = qs.filter(priority=data["priority"])
    if data.get("assignee"):
        qs = qs.filter(assignees=data["assignee"])
    if data.get("project"):
        qs = qs.filter(project=data["project"])
    return form, qs.distinct()


@login_required
def dashboard(request):
    today = timezone.localdate()
    tasks = Task.objects.all()
    open_tasks = tasks.open()

    status_counts = dict(tasks.values_list("status").annotate(n=Count("id")).values_list("status", "n"))
    stats = {
        "open": open_tasks.count(),
        "overdue": tasks.overdue().count(),
        "due_soon": tasks.due_soon().count(),
        "under_review": status_counts.get(Task.Status.UNDER_REVIEW, 0),
        "completed_30d": tasks.filter(
            status=Task.Status.COMPLETED, completed_at__gte=timezone.now() - timedelta(days=30)
        ).count(),
    }
    status_breakdown = [
        {"value": value, "label": label, "count": status_counts.get(value, 0)} for value, label in Task.Status.choices
    ]
    total = sum(item["count"] for item in status_breakdown) or 1
    for item in status_breakdown:
        item["percent"] = round(item["count"] * 100 / total)

    workload = (
        User.objects.filter(is_active=True)
        .annotate(
            open_count=Count("assigned_tasks", filter=~Q(assigned_tasks__status__in=Task.CLOSED_STATUSES)),
            overdue_count=Count(
                "assigned_tasks",
                filter=~Q(assigned_tasks__status__in=Task.CLOSED_STATUSES) & Q(assigned_tasks__due_date__lt=today),
            ),
            review_count=Count("assigned_tasks", filter=Q(assigned_tasks__status=Task.Status.UNDER_REVIEW)),
            done_count=Count("assigned_tasks", filter=Q(assigned_tasks__status=Task.Status.COMPLETED)),
        )
        .filter(Q(open_count__gt=0) | Q(done_count__gt=0) | Q(role=User.Role.MEMBER))
    )

    base = _base_queryset()
    context = {
        "stats": stats,
        "status_breakdown": status_breakdown,
        "workload": workload,
        "my_tasks": base.assigned_to(request.user).open().order_by("due_date", "priority_rank")[:8],
        "overdue_tasks": base.overdue().order_by("due_date")[:8],
        "review_tasks": base.filter(status=Task.Status.UNDER_REVIEW).order_by("due_date")[:8],
        "recent_updates": TaskUpdate.objects.select_related("task", "author")[:10],
    }
    return render(request, "tasks/dashboard.html", context)


@login_required
def task_list(request):
    form, qs = _apply_filters(request, _base_queryset())
    sort = request.GET.get("sort", "due_date")
    ordering = {
        "due_date": ["due_date", "priority_rank"],
        "priority": ["priority_rank", "due_date"],
        "start_date": ["start_date", "due_date"],
        "updated": ["-updated_at"],
        "progress": ["progress", "due_date"],
    }.get(sort, ["due_date", "priority_rank"])
    page = Paginator(qs.order_by(*ordering), 25).get_page(request.GET.get("page"))
    params = request.GET.copy()
    params.pop("page", None)
    return render(
        request,
        "tasks/task_list.html",
        {"filter_form": form, "page": page, "sort": sort, "querystring": params.urlencode()},
    )


@login_required
def task_board(request):
    params = request.GET.copy()
    params.setdefault("scope", "all")
    request.GET = params
    form, qs = _apply_filters(request, _base_queryset())
    recent_cutoff = timezone.now() - timedelta(days=30)
    qs = qs.exclude(status=Task.Status.CANCELLED).exclude(
        status=Task.Status.COMPLETED, completed_at__lt=recent_cutoff
    )
    tasks = list(qs.order_by("due_date", "priority_rank"))
    columns = [
        {"value": value, "label": label, "tasks": [t for t in tasks if t.status == value]}
        for value, label in Task.Status.choices
        if value != Task.Status.CANCELLED
    ]
    return render(request, "tasks/task_board.html", {"filter_form": form, "columns": columns})


@login_required
def task_detail(request, pk):
    task = get_object_or_404(
        Task.objects.select_related("project", "created_by").prefetch_related(
            "assignees", Prefetch("updates", queryset=TaskUpdate.objects.select_related("author"))
        ),
        pk=pk,
    )
    can_update = task.can_update(request.user)
    form = None
    if can_update:
        form = TaskUpdateForm(request.POST or None, task=task, user=request.user)
        if request.method == "POST" and form.is_valid():
            with transaction.atomic():
                update = form.save(commit=False)
                update.task = task
                update.author = request.user
                update.status_from = task.status
                update.status_to = form.cleaned_data["status"]
                progress = form.cleaned_data["progress"]
                if update.status_to == Task.Status.COMPLETED:
                    progress = 100
                update.progress = progress if progress != task.progress else None
                update.save()
                task.status = update.status_to
                task.progress = progress
                task.save()
            notify_task_updated(task, update)
            messages.success(request, "تم حفظ التحديث.")
            return redirect(task)
    elif request.method == "POST":
        raise PermissionDenied("لا تملك صلاحية تحديث هذه المهمة.")

    return render(
        request,
        "tasks/task_detail.html",
        {"task": task, "form": form, "can_update": can_update, "can_manage": task.can_manage(request.user)},
    )


def _describe_changes(form, old_assignees):
    """بناء وصف نصي للتغييرات التي أجراها المدير، ليظهر في سجل المهمة."""
    task = form.instance
    lines = []
    labels = {
        "title": "العنوان",
        "priority": "الأولوية",
        "start_date": "تاريخ البداية",
        "due_date": "تاريخ النهاية",
        "project": "المشروع",
        "progress": "نسبة الإنجاز",
    }
    for field, label in labels.items():
        if field not in form.changed_data:
            continue
        old = form.initial.get(field)
        new = getattr(task, field)
        if field == "priority":
            old = Task.Priority(old).label if old else "—"
            new = task.get_priority_display()
        elif field == "project":
            old = str(Project.objects.filter(pk=old).first() or "—")
            new = str(new or "—")
        elif field == "title":
            lines.append("تعديل العنوان")
            continue
        lines.append(f"{label}: {old} ← {new}")
    if "description" in form.changed_data:
        lines.append("تعديل التفاصيل")
    new_assignees = set(task.assignees.all())
    added = new_assignees - old_assignees
    removed = old_assignees - new_assignees
    if added:
        lines.append("إسناد إلى: " + "، ".join(u.display_name for u in added))
    if removed:
        lines.append("إزالة: " + "، ".join(u.display_name for u in removed))
    return lines, added


@manager_required
def task_create(request):
    initial = {"start_date": timezone.localdate()}
    if request.GET.get("assignee"):
        initial["assignees"] = [request.GET["assignee"]]
    form = TaskForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            task = form.save(commit=False)
            task.created_by = request.user
            task.save()
            form.save_m2m()
            TaskUpdate.objects.create(
                task=task,
                author=request.user,
                kind=TaskUpdate.Kind.SYSTEM,
                note="إنشاء المهمة وإسنادها إلى: " + "، ".join(u.display_name for u in task.assignees.all()),
                status_to=task.status,
            )
        notify_assigned(task, task.assignees.all(), request.user)
        messages.success(request, "تم إنشاء المهمة وإسنادها.")
        return redirect(task)
    return render(request, "tasks/task_form.html", {"form": form, "is_new": True})


@manager_required
def task_edit(request, pk):
    task = get_object_or_404(Task, pk=pk)
    old_status = task.status
    old_assignees = set(task.assignees.all())
    form = TaskForm(request.POST or None, instance=task)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            task = form.save()
            lines, added = _describe_changes(form, old_assignees)
            if lines or task.status != old_status:
                TaskUpdate.objects.create(
                    task=task,
                    author=request.user,
                    kind=TaskUpdate.Kind.SYSTEM,
                    note="\n".join(lines),
                    status_from=old_status,
                    status_to=task.status,
                )
        if added:
            notify_assigned(task, added, request.user)
        messages.success(request, "تم حفظ التعديلات.")
        return redirect(task)
    return render(request, "tasks/task_form.html", {"form": form, "task": task, "is_new": False})


@manager_required
def task_delete(request, pk):
    task = get_object_or_404(Task, pk=pk)
    if request.method == "POST":
        title = task.title
        task.delete()
        messages.success(request, f"تم حذف المهمة: {title}")
        return redirect("tasks:list")
    return render(request, "tasks/task_confirm_delete.html", {"task": task})


@require_POST
@manager_required
def task_quick_close(request, pk):
    """اعتماد سريع من المدير لمهمة بانتظار المراجعة (إغلاق كمكتملة) أو إعادتها للتنفيذ."""
    task = get_object_or_404(Task, pk=pk)
    action = request.POST.get("action")
    new_status = {"approve": Task.Status.COMPLETED, "return": Task.Status.IN_PROGRESS}.get(action)
    if not new_status:
        raise PermissionDenied
    note = (request.POST.get("note") or "").strip()
    with transaction.atomic():
        update = TaskUpdate.objects.create(
            task=task,
            author=request.user,
            note=note or ("اعتماد الإنجاز" if action == "approve" else "إعادة المهمة للتنفيذ"),
            status_from=task.status,
            status_to=new_status,
            progress=100 if new_status == Task.Status.COMPLETED else None,
        )
        task.status = new_status
        task.save()
    notify_task_updated(task, update)
    messages.success(request, "تم اعتماد المهمة." if action == "approve" else "تمت إعادة المهمة للتنفيذ.")
    next_url = request.POST.get("next")
    if next_url and url_has_allowed_host_and_scheme(next_url, {request.get_host()}, request.is_secure()):
        return redirect(next_url)
    return redirect(task)
