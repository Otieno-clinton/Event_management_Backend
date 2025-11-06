from rest_framework import permissions

class IsOrganizer(permissions.BasePermission):
    """
    Allows access only to users marked as organizers.
    """
    def has_permission(self, request, view):
        profile = getattr(request.user, 'profile', None)
        return bool(request.user and request.user.is_authenticated and profile and profile.is_organizer)


class IsOwnerOrReadOnly(permissions.BasePermission):
    """
    Object-level permission to only allow owners of an object to edit it.
    """
    def has_object_permission(self, request, view, obj):
        if request.method in permissions.SAFE_METHODS:
            return True
        return obj.organizer == request.user
