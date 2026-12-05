from django import forms
from django.contrib.auth import get_user_model

from .models import Project, Task, TaskUpdate

User = get_user_model()


class DateInput(forms.DateInput):
    input_type = "date"

    def __init__(self, **kwargs):
        super().__init__(format="%Y-%m-%d", **kwargs)


class TaskForm(forms.ModelForm):
    """نموذج إنشاء/تعديل المهمة — للمدير فقط."""

    class Meta:
        model = Task
        fields = [
            "title",
            "description",
            "assignees",
            "project",
            "priority",
            "start_date",
            "due_date",
            "status",
            "progress",
        ]
        widgets = {
            "description": forms.Textarea(attrs={"rows": 4}),
            "assignees": forms.CheckboxSelectMultiple,
            "start_date": DateInput(),
            "due_date": DateInput(),
            "progress": forms.NumberInput(attrs={"min": 0, "max": 100, "step": 5}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["assignees"].queryset = User.objects.filter(is_active=True)
        self.fields["assignees"].required = True
        self.fields["assignees"].label_from_instance = lambda u: u.display_name + (
            f" — {u.job_title}" if u.job_title else ""
        )
        project_qs = Project.objects.filter(is_active=True)
        if self.instance.pk and self.instance.project_id:
            project_qs = Project.objects.filter(pk=self.instance.project_id) | project_qs
        self.fields["project"].queryset = project_qs.distinct()
        self.fields["project"].empty_label = "— بدون مشروع —"
        for name, field in self.fields.items():
            if name == "assignees":
                continue
            css = "form-select" if isinstance(field.widget, forms.Select) else "form-control"
            field.widget.attrs.setdefault("class", css)


class TaskUpdateForm(forms.ModelForm):
    """نموذج تحديث الحالة ونسبة الإنجاز مع ملاحظة — للمسؤولين عن المهمة وللمدير."""

    status = forms.ChoiceField(label="الحالة")

    class Meta:
        model = TaskUpdate
        fields = ["status", "progress", "note"]
        widgets = {
            "note": forms.Textarea(attrs={"rows": 3, "placeholder": "ماذا تم إنجازه؟ هل هناك عوائق؟"}),
            "progress": forms.NumberInput(attrs={"min": 0, "max": 100, "step": 5}),
        }

    def __init__(self, *args, task, user, **kwargs):
        self.task = task
        self.user = user
        super().__init__(*args, **kwargs)
        choices = task.allowed_statuses(user)
        if task.status not in dict(choices):
            choices = [(task.status, task.get_status_display())] + choices
        self.fields["status"].choices = choices
        self.fields["status"].initial = task.status
        self.fields["progress"].initial = task.progress
        self.fields["progress"].required = False
        self.fields["status"].widget.attrs["class"] = "form-select"
        self.fields["progress"].widget.attrs["class"] = "form-control"
        self.fields["note"].widget.attrs["class"] = "form-control"

    def clean_progress(self):
        progress = self.cleaned_data.get("progress")
        if progress is None:
            return self.task.progress
        if not 0 <= progress <= 100:
            raise forms.ValidationError("النسبة يجب أن تكون بين 0 و 100.")
        return progress

    def clean(self):
        cleaned = super().clean()
        status = cleaned.get("status")
        progress = cleaned.get("progress")
        note = (cleaned.get("note") or "").strip()
        if status == self.task.status and progress == self.task.progress and not note:
            raise forms.ValidationError("لم يتم تغيير أي شيء. أضف ملاحظة أو غيّر الحالة/النسبة.")
        allowed = dict(self.task.allowed_statuses(self.user))
        if status != self.task.status and status not in allowed:
            raise forms.ValidationError("لا تملك صلاحية تعيين هذه الحالة.")
        return cleaned


class TaskFilterForm(forms.Form):
    q = forms.CharField(label="بحث", required=False)
    status = forms.ChoiceField(label="الحالة", required=False)
    priority = forms.ChoiceField(label="الأولوية", required=False)
    assignee = forms.ModelChoiceField(label="المسؤول", queryset=User.objects.none(), required=False)
    project = forms.ModelChoiceField(label="المشروع", queryset=Project.objects.all(), required=False)
    scope = forms.ChoiceField(
        label="العرض",
        required=False,
        choices=[
            ("", "المهام المفتوحة"),
            ("mine", "مهامي"),
            ("overdue", "المتأخرة"),
            ("due_soon", "تستحق خلال 7 أيام"),
            ("closed", "المغلقة"),
            ("all", "الكل"),
        ],
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["status"].choices = [("", "كل الحالات")] + list(Task.Status.choices)
        self.fields["priority"].choices = [("", "كل الأولويات")] + list(Task.Priority.choices)
        self.fields["assignee"].queryset = User.objects.filter(is_active=True)
        self.fields["assignee"].empty_label = "كل الفريق"
        self.fields["project"].empty_label = "كل المشاريع"
        for field in self.fields.values():
            css = "form-select form-select-sm" if isinstance(field.widget, forms.Select) else "form-control form-control-sm"
            field.widget.attrs["class"] = css
        self.fields["q"].widget.attrs["placeholder"] = "ابحث في العنوان أو التفاصيل"
