from rest_framework import serializers
from .models import Component, Environment, Organization, Relationship


class EnvironmentSerializer(serializers.ModelSerializer):
    class Meta:
        model = Environment
        fields = ["id", "name", "slug", "description", "metadata", "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]


class ComponentSerializer(serializers.ModelSerializer):
    class Meta:
        model = Component
        fields = ["id", "environment", "name", "component_type", "description", "manufacturer", "product", "version", "properties", "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]

    def validate_environment(self, environment):
        if environment.organization_id != self.context["organization"].id:
            raise serializers.ValidationError("Die Umgebung gehört zu einer anderen Organisation.")
        return environment


class RelationshipSerializer(serializers.ModelSerializer):
    class Meta:
        model = Relationship
        fields = ["id", "source", "target", "relationship_type", "description", "metadata", "created_at"]
        read_only_fields = ["id", "created_at"]

    def validate(self, attrs):
        org = self.context["organization"]
        source = attrs.get("source", getattr(self.instance, "source", None))
        target = attrs.get("target", getattr(self.instance, "target", None))
        if source and source.organization_id != org.id:
            raise serializers.ValidationError({"source": "Komponente gehört zu einer anderen Organisation."})
        if target and target.organization_id != org.id:
            raise serializers.ValidationError({"target": "Komponente gehört zu einer anderen Organisation."})
        if source and target and source.id == target.id:
            raise serializers.ValidationError("Eine Komponente kann nicht mit sich selbst verknüpft werden.")
        return attrs


class OrganizationSummarySerializer(serializers.ModelSerializer):
    class Meta:
        model = Organization
        fields = ["id", "name", "slug", "description"]
