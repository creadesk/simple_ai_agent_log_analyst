from django import forms
from django.core.exceptions import ValidationError
from apps.analysis.models import Hypothesis
from apps.ingestion.models import FileAsset
from apps.ingestion.services import validate_upload
from apps.infrastructure.models import Component, Environment, Relationship


class EnvironmentForm(forms.ModelForm):
    slug = forms.SlugField(required=False, help_text="Leer lassen, um den Namen als URL-Kürzel zu verwenden.")

    class Meta:
        model = Environment
        fields = ["name", "slug", "description", "metadata"]
        widgets = {"description": forms.Textarea(attrs={"rows": 3}), "metadata": forms.Textarea(attrs={"rows": 4, "placeholder": '{"region": "dc-1"}'})}


class ComponentForm(forms.ModelForm):
    class Meta:
        model = Component
        fields = ["environment", "name", "component_type", "description", "manufacturer", "product", "version", "properties"]
        widgets = {"description": forms.Textarea(attrs={"rows": 3}), "properties": forms.Textarea(attrs={"rows": 4, "placeholder": '{"region": "dc-1"}'})}

    def __init__(self, *args, organization, **kwargs):
        super().__init__(*args, **kwargs)
        self.organization = organization
        self.fields["environment"].queryset = Environment.objects.filter(organization=organization)

    def save(self, commit=True):
        instance = super().save(commit=False)
        instance.organization = self.organization
        if commit:
            instance.save()
        return instance


class RelationshipForm(forms.ModelForm):
    class Meta:
        model = Relationship
        fields = ["source", "target", "relationship_type", "description", "metadata"]
        widgets = {"description": forms.Textarea(attrs={"rows": 3}), "metadata": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, organization, **kwargs):
        super().__init__(*args, **kwargs)
        self.organization = organization
        components = Component.objects.filter(organization=organization).select_related("environment")
        self.fields["source"].queryset = components
        self.fields["target"].queryset = components

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("source") and cleaned.get("target") and cleaned["source"] == cleaned["target"]:
            self.add_error("target", "Eine Komponente kann nicht mit sich selbst verknüpft werden.")
        return cleaned

    def save(self, commit=True):
        instance = super().save(commit=False)
        instance.organization = self.organization
        if commit:
            instance.save()
        return instance


class FileUploadForm(forms.Form):
    file = forms.FileField(label="Datei")
    kind = forms.ChoiceField(label="Dateiart", choices=FileAsset.Kind.choices)
    environment = forms.ModelChoiceField(label="Umgebung", queryset=Environment.objects.none())
    component = forms.ModelChoiceField(label="Komponente (optional)", queryset=Component.objects.none(), required=False)

    def __init__(self, *args, organization, **kwargs):
        super().__init__(*args, **kwargs)
        self.organization = organization
        self.fields["environment"].queryset = Environment.objects.filter(organization=organization)
        self.fields["component"].queryset = Component.objects.filter(organization=organization).select_related("environment")

    def clean_file(self):
        upload = self.cleaned_data["file"]
        try:
            upload.safe_original_name = validate_upload(upload)
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc
        return upload

    def clean(self):
        cleaned = super().clean()
        environment, component = cleaned.get("environment"), cleaned.get("component")
        if environment and environment.organization_id != self.organization.id:
            self.add_error("environment", "Bitte wähle eine Umgebung dieser Organisation.")
        if component and (component.organization_id != self.organization.id or component.environment_id != getattr(environment, "id", None)):
            self.add_error("component", "Die Komponente muss zur ausgewählten Umgebung gehören.")
        return cleaned


class AssetMultipleChoiceField(forms.ModelMultipleChoiceField):
    def label_from_instance(self, asset):
        component = asset.component.name if asset.component_id else "ohne Komponente"
        return f"{asset.original_filename} · {component} · {asset.uploaded_at:%d.%m.%Y}"


class AnalysisForm(forms.Form):
    question = forms.CharField(label="Fragestellung", max_length=4000, widget=forms.Textarea(attrs={"rows": 4, "placeholder": "Welche Störung oder Beobachtung soll untersucht werden?"}))
    files = AssetMultipleChoiceField(label="Quellen auswählen", queryset=FileAsset.objects.none(), widget=forms.CheckboxSelectMultiple, help_text="1 bis 50 verarbeitete Dateien aus derselben Umgebung auswählen.")

    def __init__(self, *args, organization, **kwargs):
        super().__init__(*args, **kwargs)
        asset_ids = list(FileAsset.objects.filter(organization=organization, status=FileAsset.Status.COMPLETED, content_expired_at__isnull=True).order_by("-uploaded_at").values_list("id", flat=True)[:200])
        self.fields["files"].queryset = FileAsset.objects.filter(pk__in=asset_ids).select_related("component").order_by("-uploaded_at")

    def clean_files(self):
        files = self.cleaned_data["files"]
        if not files:
            raise ValidationError("Wähle mindestens eine Quelle aus.")
        if files.count() > 50:
            raise ValidationError("Pro Analyse sind höchstens 50 Quellen möglich.")
        if files.values_list("environment_id", flat=True).distinct().count() != 1:
            raise ValidationError("Alle Quellen müssen aus derselben Umgebung stammen.")
        return files


class HypothesisForm(forms.Form):
    status = forms.ChoiceField(label="Status", choices=Hypothesis.Status.choices)
    resolution_notes = forms.CharField(label="Prüfnotiz", max_length=4000, required=False, widget=forms.Textarea(attrs={"rows": 3}))

    def __init__(self, *args, hypothesis, **kwargs):
        super().__init__(*args, **kwargs)
        self.hypothesis = hypothesis
        self.fields["status"].initial = hypothesis.status
        self.fields["resolution_notes"].initial = hypothesis.resolution_notes

    def clean_status(self):
        next_status = self.cleaned_data["status"]
        transitions = {
            Hypothesis.Status.PROPOSED: {Hypothesis.Status.INVESTIGATING, Hypothesis.Status.CONFIRMED, Hypothesis.Status.REFUTED, Hypothesis.Status.REJECTED},
            Hypothesis.Status.INVESTIGATING: {Hypothesis.Status.CONFIRMED, Hypothesis.Status.REFUTED, Hypothesis.Status.REJECTED},
            Hypothesis.Status.CONFIRMED: set(), Hypothesis.Status.REFUTED: set(), Hypothesis.Status.REJECTED: set(),
        }
        if next_status != self.hypothesis.status and next_status not in transitions[self.hypothesis.status]:
            raise ValidationError("Dieser Statuswechsel ist nicht zulässig.")
        return next_status
