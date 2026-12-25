from rest_framework import serializers

from .models import Dht11


class DHT11serialize(serializers.ModelSerializer):
    def to_internal_value(self, data):
        # float(True) is 1.0: without this check, a JSON boolean would be stored as 1 °C.
        if isinstance(data, dict):
            errors = {
                name: ["Un nombre valide est requis."]
                for name in ("temperature", "humidity") if isinstance(data.get(name), bool)
            }
            if errors:
                raise serializers.ValidationError(errors)
        return super().to_internal_value(data)

    class Meta:
        model = Dht11
        fields = ["id", "temperature", "humidity", "date"]
        read_only_fields = ["id", "date"]
