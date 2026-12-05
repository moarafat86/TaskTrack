from django import template

register = template.Library()

STATUS_CLASSES = {
    "not_started": "secondary",
    "in_progress": "primary",
    "on_hold": "warning",
    "under_review": "info",
    "completed": "success",
    "cancelled": "dark",
}

PRIORITY_CLASSES = {
    "low": "secondary",
    "medium": "primary",
    "high": "warning",
    "urgent": "danger",
}


@register.filter
def status_class(status):
    return STATUS_CLASSES.get(status, "secondary")


@register.filter
def priority_class(priority):
    return PRIORITY_CLASSES.get(priority, "secondary")


@register.simple_tag(takes_context=True)
def query_replace(context, **kwargs):
    """إعادة بناء رابط الاستعلام الحالي مع استبدال بعض القيم (للفرز والترقيم)."""
    params = context["request"].GET.copy()
    for key, value in kwargs.items():
        if value in (None, ""):
            params.pop(key, None)
        else:
            params[key] = value
    return params.urlencode()
