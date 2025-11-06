from rest_framework import viewsets, generics, status, filters
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.permissions import IsAuthenticated, AllowAny
from rest_framework.response import Response
from django_filters.rest_framework import DjangoFilterBackend
from django.db import transaction

from .models import Event, RSVP
from .serializers import EventSerializer, RSVPSerializer, RegisterSerializer, UserSerializer
from .permissions import IsOrganizer, IsOwnerOrReadOnly
from django.contrib.auth import get_user_model

User = get_user_model()

# Registration view
class RegisterView(generics.CreateAPIView):
    permission_classes = [AllowAny]
    serializer_class = RegisterSerializer


# Event Viewset
class EventViewSet(viewsets.ModelViewSet):
    queryset = Event.objects.all().select_related('organizer')
    serializer_class = EventSerializer
    permission_classes = [IsAuthenticated, IsOwnerOrReadOnly]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = {
        'start_time': ['gte', 'lte'],   # filter by date ranges
        'location': ['exact', 'icontains'],
    }
    search_fields = ['title', 'description', 'location']  # keyword search
    ordering_fields = ['start_time', 'created_at']
    pagination_class = None  # We'll set global pagination; override here if needed

    def get_permissions(self):
        # Allow list/retrieve to any authenticated user; create/update/delete only to organizers
        if self.action in ['create']:
            return [IsAuthenticated(), IsOrganizer()]
        if self.action in ['update', 'partial_update', 'destroy']:
            return [IsAuthenticated(), IsOwnerOrReadOnly()]
        return [IsAuthenticated()]

    def perform_create(self, serializer):
        serializer.save(organizer=self.request.user)

    @action(detail=True, methods=['get'], permission_classes=[IsAuthenticated])
    def rsvps(self, request, pk=None):
        event = self.get_object()
        # Organizer or attendee can view - but for privacy we can limit to organizer or the attendee themselves
        rsvps = event.rsvps.all()
        page = self.paginate_queryset(rsvps)
        serializer = RSVPSerializer(page or rsvps, many=True)
        return self.get_paginated_response(serializer.data) if page is not None else Response(serializer.data)


# RSVP create & approve views
class RSVPViewSet(viewsets.GenericViewSet, generics.CreateAPIView, generics.RetrieveAPIView, generics.ListAPIView):
    """
    - POST to create an RSVP (attendees)
    - GET list for user or admin
    - Approve endpoint implemented separately (action)
    """
    queryset = RSVP.objects.select_related('attendee','event').all()
    serializer_class = RSVPSerializer
    permission_classes = [IsAuthenticated]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter]
    filterset_fields = ['status', 'event']
    search_fields = ['event__title', 'note']

    def get_queryset(self):
        # Attendees see their own RSVPs; organizers can filter RSVPs for their events using ?event=
        user = self.request.user
        if getattr(user, 'profile', None) and user.profile.is_organizer:
            return RSVP.objects.filter(event__organizer=user)
        return RSVP.objects.filter(attendee=user)

    def perform_create(self, serializer):
        user = self.request.user
        event = serializer.validated_data['event']

        # prevent duplicate - the serializer/model unique constraint helps but check early
        if RSVP.objects.filter(attendee=user, event=event).exists():
            raise serializers.ValidationError("You already have an RSVP for this event.")

        # Check capacity: prevent creation if already full
        pending_and_approved = event.rsvps.filter(status__in=[RSVP.PENDING, RSVP.APPROVED]).count()
        if pending_and_approved >= event.max_attendees:
            raise serializers.ValidationError("Event is full. Cannot create RSVP at this time.")

        serializer.save(attendee=user, status=RSVP.PENDING)

    @action(detail=True, methods=['post'], permission_classes=[IsAuthenticated, IsOrganizer])
    def approve(self, request, pk=None):
        """
        Organizer approves an attendee's RSVP.
        pk = RSVP id
        """
        rsvp = self.get_object()
        event = rsvp.event
        # only organizer of that event can approve
        if event.organizer != request.user:
            return Response({"detail": "Not allowed."}, status=status.HTTP_403_FORBIDDEN)

        if rsvp.status == RSVP.APPROVED:
            return Response({"detail": "Already approved."}, status=status.HTTP_400_BAD_REQUEST)

        with transaction.atomic():
            approved_count = event.rsvps.filter(status=RSVP.APPROVED).count()
            if approved_count >= event.max_attendees:
                return Response({"detail": "Event has reached its maximum capacity."}, status=status.HTTP_400_BAD_REQUEST)

            rsvp.status = RSVP.APPROVED
            rsvp.save()

        serializer = RSVPSerializer(rsvp)
        return Response(serializer.data, status=status.HTTP_200_OK)

    @action(detail=True, methods=['post'], permission_classes=[IsAuthenticated, IsOrganizer])
    def reject(self, request, pk=None):
        rsvp = self.get_object()
        event = rsvp.event
        if event.organizer != request.user:
            return Response({"detail":"Not allowed."}, status=status.HTTP_403_FORBIDDEN)
        rsvp.status = RSVP.REJECTED
        rsvp.save()
        return Response({"detail":"RSVP rejected."}, status=status.HTTP_200_OK)
