from rest_framework import serializers


class RoutePlanRequestSerializer(serializers.Serializer):
    start = serializers.CharField(max_length=200, trim_whitespace=True, help_text='e.g. "Dallas, TX"')
    finish = serializers.CharField(max_length=200, trim_whitespace=True, help_text='e.g. "Denver, CO"')

    def validate(self, attrs):
        if attrs["start"].lower() == attrs["finish"].lower():
            raise serializers.ValidationError("start and finish must be different locations")
        return attrs
