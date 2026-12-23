from rest_framework.permissions import BasePermission


class HasCapability(BasePermission):
    """Check the capability a view declares for the current action.

    Views set ``capabilities`` to a dict of action name (or HTTP method for
    plain API views) to Capability. An action that is not listed is refused, so
    forgetting to declare one fails closed.
    """

    message = "Your role doesn't allow this."

    def has_permission(self, request, view):
        if not request.user or not request.user.is_authenticated:
            return False
        declared = getattr(view, "capabilities", {})
        # DRF leaves action as None for a method the view does not support;
        # let it through so the client gets 405 rather than 403.
        if hasattr(view, "action") and view.action is None:
            return True
        key = getattr(view, "action", None) or request.method.lower()
        capability = declared.get(key)
        return capability is not None and request.user.can(capability)
