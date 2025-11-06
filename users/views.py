from rest_framework import viewsets, generics, status, filters
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated, AllowAny
from rest_framework.response import Response
from django_filters.rest_framework import DjangoFilterBackend
from django.db import transaction
from django.contrib.auth import get_user_model
from rest_framework import serializers

from events.models import Event, RSVP
from events.serializers import EventSerializer, RSVPSerializer, RegisterSerializer
from events.permissions import IsOrganizer, IsOwnerOrReadOnly

User = get_user_model()


# ---------- User Registration ----------
class RegisterView(generics.CreateAPIView):
    """
    Allows users to register as either attendees or organizers.
    """
    permission_classes = [AllowAny]
    serializer_class = RegisterSerializer


# ---------- Event Management ----------
class EventViewSet(viewsets.ModelViewSet):
    """
    Organizers can create, update, and delete events.
    Authenticated users can view and filter events.
    """
    queryset = Event.objects.all().select_related('organizer')
    serializer_class = EventSerializer
    permission_classes = [IsAuthenticated, IsOwnerOrReadOnly]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = {
        'start_time': ['gte', 'lte'],
        'location': ['exact', 'icontains'],
    }
    search_fields = ['title', 'description', 'location']
    ordering_fields = ['start_time', 'created_at']

    def get_permissions(self):
        if self.action == 'create':
            return [IsAuthenticated(), IsOrganizer()]
        elif self.action in ['update', 'partial_update', 'destroy']:
            return [IsAuthenticated(), IsOwnerOrReadOnly()]
        return [IsAuthenticated()]

    def perform_create(self, serializer):
        serializer.save(organizer=self.request.user)

    @action(detail=True, methods=['get'], permission_classes=[IsAuthenticated])
    def rsvps(self, request, pk=None):
        """
        Returns all RSVPs for a specific event (organizer view).
        """
        event = self.get_object()
        if event.organizer != request.user:
            return Response({"detail": "Not allowed."}, status=status.HTTP_403_FORBIDDEN)
        rsvps = event.rsvps.all()
        page = self.paginate_queryset(rsvps)
        serializer = RSVPSerializer(page or rsvps, many=True)
        return self.get_paginated_response(serializer.data) if page else Response(serializer.data)


# ---------- RSVP Management ----------
class RSVPViewSet(viewsets.GenericViewSet, generics.CreateAPIView, generics.ListAPIView):
    """
    Handles creating RSVPs by attendees and managing them by organizers.
    """
    queryset = RSVP.objects.select_related('attendee', 'event').all()
    serializer_class = RSVPSerializer
    permission_classes = [IsAuthenticated]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter]
    filterset_fields = ['status', 'event']
    search_fields = ['event__title', 'note']

    def get_queryset(self):
        user = self.request.user
        if hasattr(user, 'profile') and user.profile.is_organizer:
            return RSVP.objects.filter(event__organizer=user)
        return RSVP.objects.filter(attendee=user)

    def perform_create(self, serializer):
        user = self.request.user
        event = serializer.validated_data['event']

        # Prevent duplicate RSVPs
        if RSVP.objects.filter(attendee=user, event=event).exists():
            raise serializers.ValidationError("You already RSVP'd to this event.")

        # Enforce capacity
        if event.rsvps.filter(status__in=[RSVP.PENDING, RSVP.APPROVED]).count() >= event.max_attendees:
            raise serializers.ValidationError("This event is full.")

        serializer.save(attendee=user, status=RSVP.PENDING)

    @action(detail=True, methods=['post'], permission_classes=[IsAuthenticated, IsOrganizer])
    def approve(self, request, pk=None):
        """
        Organizer approves an RSVP if capacity allows.
        """
        rsvp = self.get_object()
        event = rsvp.event
        if event.organizer != request.user:
            return Response({"detail": "Not allowed."}, status=status.HTTP_403_FORBIDDEN)

        if rsvp.status == RSVP.APPROVED:
            return Response({"detail": "Already approved."}, status=status.HTTP_400_BAD_REQUEST)

        with transaction.atomic():
            approved_count = event.rsvps.filter(status=RSVP.APPROVED).count()
            if approved_count >= event.max_attendees:
                return Response({"detail": "Event is already full."}, status=status.HTTP_400_BAD_REQUEST)
            rsvp.status = RSVP.APPROVED
            rsvp.save()

        serializer = RSVPSerializer(rsvp)
        return Response(serializer.data, status=status.HTTP_200_OK)

    @action(detail=True, methods=['post'], permission_classes=[IsAuthenticated, IsOrganizer])
    def reject(self, request, pk=None):
        """
        Organizer rejects an RSVP.
        """
        rsvp = self.get_object()
        event = rsvp.event
        if event.organizer != request.user:
            return Response({"detail": "Not allowed."}, status=status.HTTP_403_FORBIDDEN)

        rsvp.status = RSVP.REJECTED
        rsvp.save()
        return Response({"detail": "RSVP rejected."}, status=status.HTTP_200_OK)

