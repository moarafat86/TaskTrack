"""إشعارات البريد الإلكتروني. لا تُفشل الطلب أبداً إن تعذر الإرسال."""
import logging

from django.conf import settings
from django.core.mail import send_mail

logger = logging.getLogger(__name__)


def _task_url(task):
    return settings.TASKTRACK_SITE_URL.rstrip("/") + task.get_absolute_url()


def _send(subject, body, recipients):
    recipients = sorted({r for r in recipients if r})
    if not settings.TASKTRACK_SEND_EMAILS or not recipients:
        return
    try:
        send_mail(subject, body, settings.DEFAULT_FROM_EMAIL, recipients, fail_silently=False)
    except Exception:  # noqa: BLE001 - الإشعار ثانوي ولا يجب أن يعطل العمل
        logger.exception("تعذر إرسال إشعار البريد: %s", subject)


def notify_assigned(task, users, by):
    """إشعار أعضاء الفريق الذين أُسندت إليهم المهمة حديثاً."""
    users = [u for u in users if u != by]
    if not users:
        return
    body = (
        f"تم إسناد مهمة جديدة إليك بواسطة {by.display_name}:\n\n"
        f"{task.title}\n"
        f"الأولوية: {task.get_priority_display()}\n"
        f"من {task.start_date:%Y-%m-%d} إلى {task.due_date:%Y-%m-%d}\n\n"
        f"{_task_url(task)}"
    )
    _send(f"[TaskTrack] مهمة جديدة: {task.title}", body, [u.email for u in users])


def notify_task_updated(task, update):
    """إشعار منشئ المهمة (المدير) عندما يحدّث أحد أعضاء الفريق المهمة."""
    if not task.created_by or task.created_by == update.author:
        return
    lines = [f"قام {update.author.display_name} بتحديث المهمة: {task.title}"]
    if update.status_changed:
        lines.append(f"الحالة: {update.get_status_from_display()} ← {update.get_status_to_display()}")
    if update.progress is not None:
        lines.append(f"نسبة الإنجاز: {update.progress}%")
    if update.note:
        lines.append(f"\n{update.note}")
    lines.append(f"\n{_task_url(task)}")
    _send(f"[TaskTrack] تحديث: {task.title}", "\n".join(lines), [task.created_by.email])
