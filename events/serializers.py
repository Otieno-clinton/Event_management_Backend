from rest_framework import serializers
from django.contrib.auth import get_user_model
from .models import Profile, Event, RSVP

User = get_user_model()

class UserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ('id','username','email','first_name','last_name')


class RegisterSerializer(serializers.ModelSerializer):
    password = serializers.CharField(write_only=True, min_length=8)
    is_organizer = serializers.BooleanField(write_only=True, default=False)

    class Meta:
        model = User
        fields = ('username','email','password','first_name','last_name','is_organizer')

    def create(self, validated_data):
        is_organizer = validated_data.pop('is_organizer', False)
        password = validated_data.pop('password')
        user = User.objects.create(**validated_data)
        user.set_password(password)
        user.save()
        Profile.objects.create(user=user, is_organizer=is_organizer)
        return user


class EventSerializer(serializers.ModelSerializer):
    organizer = UserSerializer(read_only=True)
    rsvp_count = serializers.SerializerMethodField()

    class Meta:
        model = Event
        fields = '__all__'
        read_only_fields = ('organizer','created_at','updated_at')

    def get_rsvp_count(self, obj):
        return obj.rsvps.filter(status=RSVP.APPROVED).count()


class RSVPSerializer(serializers.ModelSerializer):
    attendee = UserSerializer(read_only=True)
    event_title = serializers.CharField(source='event.title', read_only=True)

    class Meta:
        model = RSVP
        fields = ('id','attendee','event','event_title','status','note','created_at')
        read_only_fields = ('status','created_at','attendee','event_title')
