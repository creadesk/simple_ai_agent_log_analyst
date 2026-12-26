import json

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q

from apps.infrastructure.models import Component, Environment, Membership, Organization, Relationship


FORMAT_NAME = "it-log-analyst-organization-infrastructure"
FORMAT_VERSION = 1


class OrganizationTransferError(ValueError):
    pass


def build_export(organization, selected_environment_ids):
    environments = list(
        organization.environments.filter(pk__in=selected_environment_ids).order_by("name", "pk")
    )
    environment_refs = {environment.pk: f"environment-{index + 1}" for index, environment in enumerate(environments)}
    components = list(
        organization.components.filter(environment_id__in=environment_refs).select_related("environment")
        .order_by("environment__name", "name", "pk")
    )
    component_refs = {component.pk: f"component-{index + 1}" for index, component in enumerate(components)}
    relationships = organization.relationships.filter(
        source_id__in=component_refs,
        target_id__in=component_refs,
    ).select_related("source", "target").order_by("source__name", "relationship_type", "target__name", "pk")

    return {
        "format": FORMAT_NAME,
        "version": FORMAT_VERSION,
        "organization": {
            "name": organization.name,
            "slug": organization.slug,
            "description": organization.description,
        },
        "environments": [
            {
                "ref": environment_refs[environment.pk],
                "name": environment.name,
                "slug": environment.slug,
                "description": environment.description,
                "metadata": environment.metadata,
            }
            for environment in environments
        ],
        "components": [
            {
                "ref": component_refs[component.pk],
                "environment_ref": environment_refs[component.environment_id],
                "name": component.name,
                "component_type": component.component_type,
                "description": component.description,
                "manufacturer": component.manufacturer,
                "product": component.product,
                "version": component.version,
                "properties": component.properties,
            }
            for component in components
        ],
        "relationships": [
            {
                "source_ref": component_refs[relationship.source_id],
                "target_ref": component_refs[relationship.target_id],
                "relationship_type": relationship.relationship_type,
                "description": relationship.description,
                "metadata": relationship.metadata,
            }
            for relationship in relationships
        ],
    }


def _require_object(value, expected_keys, path):
    if not isinstance(value, dict):
        raise OrganizationTransferError(f"{path} muss ein JSON-Objekt sein.")
    actual = set(value)
    expected = set(expected_keys)
    if actual != expected:
        missing = sorted(expected - actual)
        extra = sorted(actual - expected)
        details = []
        if missing:
            details.append("fehlend: " + ", ".join(missing))
        if extra:
            details.append("nicht unterstützt: " + ", ".join(extra))
        raise OrganizationTransferError(f"Ungültige Felder in {path} ({'; '.join(details)}).")
    return value


def _require_text(value, path, *, allow_empty=False):
    if not isinstance(value, str) or (not allow_empty and not value.strip()):
        raise OrganizationTransferError(f"{path} muss ein{'' if allow_empty else ' nichtleerer'} Textwert sein.")
    return value


def _require_unique_refs(items, path):
    refs = set()
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            raise OrganizationTransferError(f"{path}[{index}] muss ein JSON-Objekt sein.")
        ref = _require_text(item.get("ref"), f"{path}[{index}].ref")
        if ref in refs:
            raise OrganizationTransferError(f"Die Referenz {ref!r} kommt in {path} mehrfach vor.")
        refs.add(ref)
    return refs


def validate_payload(payload):
    _require_object(payload, {"format", "version", "organization", "environments", "components", "relationships"}, "Wurzel")
    if payload["format"] != FORMAT_NAME:
        raise OrganizationTransferError("Die Datei stammt nicht aus einem unterstützten IT-Log-Analyst-Export.")
    if type(payload["version"]) is not int or payload["version"] != FORMAT_VERSION:
        raise OrganizationTransferError(f"Nicht unterstützte Exportversion: {payload['version']!r}.")

    organization = _require_object(payload["organization"], {"name", "slug", "description"}, "organization")
    _require_text(organization["name"], "organization.name")
    _require_text(organization["slug"], "organization.slug")
    _require_text(organization["description"], "organization.description", allow_empty=True)

    if not isinstance(payload["environments"], list):
        raise OrganizationTransferError("environments muss eine JSON-Liste sein.")
    if not isinstance(payload["components"], list):
        raise OrganizationTransferError("components muss eine JSON-Liste sein.")
    if not isinstance(payload["relationships"], list):
        raise OrganizationTransferError("relationships muss eine JSON-Liste sein.")

    environment_refs = _require_unique_refs(payload["environments"], "environments")
    component_refs = _require_unique_refs(payload["components"], "components")
    for index, environment in enumerate(payload["environments"]):
        path = f"environments[{index}]"
        _require_object(environment, {"ref", "name", "slug", "description", "metadata"}, path)
        _require_text(environment["name"], f"{path}.name")
        _require_text(environment["slug"], f"{path}.slug")
        _require_text(environment["description"], f"{path}.description", allow_empty=True)
    for index, component in enumerate(payload["components"]):
        path = f"components[{index}]"
        _require_object(component, {"ref", "environment_ref", "name", "component_type", "description", "manufacturer", "product", "version", "properties"}, path)
        _require_text(component["environment_ref"], f"{path}.environment_ref")
        if component["environment_ref"] not in environment_refs:
            raise OrganizationTransferError(f"{path}.environment_ref verweist auf keine exportierte Umgebung.")
        for field in ("name", "component_type"):
            _require_text(component[field], f"{path}.{field}")
        for field in ("description", "manufacturer", "product", "version"):
            _require_text(component[field], f"{path}.{field}", allow_empty=True)
    for index, relationship in enumerate(payload["relationships"]):
        path = f"relationships[{index}]"
        _require_object(relationship, {"source_ref", "target_ref", "relationship_type", "description", "metadata"}, path)
        for field in ("source_ref", "target_ref"):
            _require_text(relationship[field], f"{path}.{field}")
            if relationship[field] not in component_refs:
                raise OrganizationTransferError(f"{path}.{field} verweist auf keine exportierte Komponente.")
        _require_text(relationship["relationship_type"], f"{path}.relationship_type")
        _require_text(relationship["description"], f"{path}.description", allow_empty=True)


def _validation_message(exc):
    if hasattr(exc, "message_dict"):
        return "; ".join(
            f"{field}: {', '.join(messages)}"
            for field, messages in exc.message_dict.items()
        )
    return "; ".join(exc.messages)


def import_payload(payload, owner):
    validate_payload(payload)
    org_data = payload["organization"]
    if Organization.objects.filter(Q(name__iexact=org_data["name"]) | Q(slug__iexact=org_data["slug"])).exists():
        raise OrganizationTransferError(
            "Eine Organisation mit diesem Namen oder Slug existiert bereits. "
            "Der Import wurde nicht durchgeführt."
        )

    try:
        with transaction.atomic():
            organization = Organization(
                name=org_data["name"], slug=org_data["slug"], description=org_data["description"],
            )
            organization.full_clean()
            organization.save()

            environment_map = {}
            for data in payload["environments"]:
                environment = Environment(
                    organization=organization,
                    name=data["name"], slug=data["slug"], description=data["description"],
                    metadata=data["metadata"],
                )
                environment.full_clean()
                environment.save()
                environment_map[data["ref"]] = environment

            component_map = {}
            for data in payload["components"]:
                component = Component(
                    organization=organization,
                    environment=environment_map[data["environment_ref"]],
                    name=data["name"], component_type=data["component_type"],
                    description=data["description"], manufacturer=data["manufacturer"],
                    product=data["product"], version=data["version"], properties=data["properties"],
                )
                component.full_clean()
                component.save()
                component_map[data["ref"]] = component

            for data in payload["relationships"]:
                relationship = Relationship(
                    organization=organization,
                    source=component_map[data["source_ref"]],
                    target=component_map[data["target_ref"]],
                    relationship_type=data["relationship_type"],
                    description=data["description"], metadata=data["metadata"],
                )
                relationship.full_clean()
                relationship.save()

            Membership.objects.create(
                organization=organization, user=owner, role=Membership.Role.OWNER,
            )
            return organization
    except IntegrityError as exc:
        raise OrganizationTransferError(
            "Der Import kollidiert mit einem bestehenden Datenbestand (zum Beispiel "
            "doppelter Organisations- oder Umgebungsslug). Es wurden keine Daten übernommen."
        ) from exc
    except ValidationError as exc:
        raise OrganizationTransferError(
            f"Die JSON-Daten sind fachlich ungültig: {_validation_message(exc)}. Es wurden keine Daten übernommen."
        ) from exc


def decode_uploaded_json(upload):
    from django.conf import settings

    if upload.size > settings.UPLOAD_MAX_BYTES:
        raise OrganizationTransferError(
            f"Die JSON-Datei ist größer als das erlaubte Limit von {settings.UPLOAD_MAX_BYTES // (1024 * 1024)} MiB."
        )
    try:
        payload = json.loads(upload.read().decode("utf-8-sig"))
    except UnicodeDecodeError as exc:
        raise OrganizationTransferError("Die Datei muss UTF-8-codiertes JSON enthalten.") from exc
    except json.JSONDecodeError as exc:
        raise OrganizationTransferError(f"Ungültiges JSON in Zeile {exc.lineno}, Spalte {exc.colno}.") from exc
    validate_payload(payload)
    return payload
