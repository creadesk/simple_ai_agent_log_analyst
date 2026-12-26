from pathlib import PurePath
from rest_framework import serializers
from apps.infrastructure.models import Component, Environment
from .models import FileAsset


class FileUploadSerializer(serializers.Serializer):
    file = serializers.FileField()
    kind = serializers.ChoiceField(choices=FileAsset.Kind.choices)
    environment = serializers.PrimaryKeyRelatedField(queryset=Environment.objects.all())
    component = serializers.PrimaryKeyRelatedField(queryset=Component.objects.all(), required=False, allow_null=True)

    def validate_file(self, value):
        from django.conf import settings
        if value.size > settings.UPLOAD_MAX_BYTES:
            raise serializers.ValidationError(f"Datei überschreitet das Limit von {settings.UPLOAD_MAX_BYTES} Bytes.")
        filename = value.name.replace("\\", "/").rsplit("/", 1)[-1]
        extension = PurePath(filename).suffix.lower()
        if extension not in settings.UPLOAD_ALLOWED_EXTENSIONS:
            raise serializers.ValidationError("Dateityp ist nicht zugelassen.")
        if not filename or filename in {".", ".."}:
            raise serializers.ValidationError("Ungültiger Dateiname.")
        value.safe_original_name = filename[:255]
        return value

    def validate(self, attrs):
        org = self.context["organization"]
        environment = attrs["environment"]
        component = attrs.get("component")
        if environment.organization_id != org.id:
            raise serializers.ValidationError({"environment": "Umgebung gehört zu einer anderen Organisation."})
        if component and (component.organization_id != org.id or component.environment_id != environment.id):
            raise serializers.ValidationError({"component": "Komponente muss zur ausgewählten Umgebung gehören."})
        return attrs


class FileAssetSerializer(serializers.ModelSerializer):
    job_status = serializers.CharField(source="job.status", read_only=True)

    class Meta:
        model = FileAsset
        fields = ["id", "environment", "component", "kind", "original_filename", "media_type", "size_bytes", "sha256", "status", "processing_error", "uploaded_at", "processed_at", "content_expired_at", "job_status"]
        read_only_fields = fields
