import logging
import math
import json
from urllib.parse import urlencode
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Q
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.analysis.dispatch import dispatch_analysis
from apps.analysis.models import AnalysisCitation, AnalysisCorrelationMember, AnalysisFinding, AnalysisRun, Hypothesis
from apps.documents.models import DocumentChunk
from apps.ingestion.models import FileAsset
from apps.ingestion.services import create_file_asset
from apps.infrastructure.models import AuditEvent, Component, Environment, Membership, Organization, Relationship
from apps.logs.models import LogEvent
from .forms import AnalysisForm, ComponentForm, EnvironmentForm, FileUploadForm, HypothesisForm, RelationshipForm
from .organization_transfer import (
    OrganizationTransferError, build_export, decode_uploaded_json, import_payload,
)

logger = logging.getLogger(__name__)
MANAGER_ROLES = {Membership.Role.OWNER, Membership.Role.ADMIN}
ANALYST_ROLES = {*MANAGER_ROLES, Membership.Role.ANALYST}


def _membership(request, organization_id):
    return get_object_or_404(
        Membership.objects.select_related("organization"),
        organization_id=organization_id, user=request.user,
    )


def _require_role(membership, roles):
    if membership.role not in roles:
        raise PermissionDenied("Deine Rolle darf diese Aktion nicht ausführen.")


def _audit(membership, request, action, instance, metadata=None):
    AuditEvent.objects.create(
        organization=membership.organization, actor=request.user, action=action,
        resource_type=instance._meta.label_lower, resource_id=str(instance.pk),
        metadata=metadata or {},
    )


def _page(request, queryset, page_size=None):
    return Paginator(queryset, page_size or 50).get_page(request.GET.get("page"))


def _table_controls(request, sort_fields, default_sort):
    sort = request.GET.get("sort", default_sort)
    if sort not in sort_fields:
        sort = default_sort
    direction = request.GET.get("direction", "asc").lower()
    if direction not in {"asc", "desc"}:
        direction = "asc"
    params = {key: value for key, value in request.GET.items() if key != "page"}
    sort_links = {}
    for key in sort_fields:
        next_direction = "desc" if sort == key and direction == "asc" else "asc"
        sort_links[key] = "?" + urlencode({**params, "sort": key, "direction": next_direction})
    filters_expanded = request.GET.get("show_filters") == "1"
    toggle_params = {key: value for key, value in params.items() if key != "show_filters"}
    if not filters_expanded:
        toggle_params["show_filters"] = "1"
    return {
        "active_sort": sort,
        "sort_direction": direction,
        "sort_links": sort_links,
        "pagination_query": urlencode(params),
        "filters_expanded": filters_expanded,
        "filters_toggle_url": "?" + urlencode(toggle_params) if toggle_params else "?",
    }


def _critical_correlation_timeline(run, context_radius=2):
    critical_ids = list(AnalysisCorrelationMember.objects.filter(
        group__run=run, event__severity__in=["ERROR", "FATAL", "CRITICAL"],
    ).values_list("event_id", flat=True).distinct())
    if not critical_ids:
        return []

    critical_events = list(LogEvent.objects.filter(pk__in=critical_ids).select_related(
        "asset", "asset__component",
    ))
    timeline = {event.pk: {"event": event, "is_critical": True} for event in critical_events}
    lines_by_asset = {}
    for event in critical_events:
        lines_by_asset.setdefault(event.asset_id, set()).add(event.line_number)

    for asset_id, line_numbers in lines_by_asset.items():
        windows = []
        for line_number in sorted(line_numbers):
            start = max(1, line_number - context_radius)
            end = line_number + context_radius
            if windows and start <= windows[-1][1] + 1:
                windows[-1][1] = max(windows[-1][1], end)
            else:
                windows.append([start, end])
        for offset in range(0, len(windows), 100):
            condition = Q()
            for start, end in windows[offset:offset + 100]:
                condition |= Q(line_number__gte=start, line_number__lte=end)
            neighbors = LogEvent.objects.filter(asset_id=asset_id).filter(condition).select_related(
                "asset", "asset__component",
            )
            for event in neighbors:
                timeline.setdefault(event.pk, {"event": event, "is_critical": False})

    return sorted(
        timeline.values(),
        key=lambda item: (
            item["event"].timestamp is None,
            item["event"].timestamp or timezone.now(),
            item["event"].asset.original_filename,
            item["event"].line_number,
        ),
    )


def _org_context(membership):
    return {"org": membership.organization, "membership": membership, "role": membership.role}


@login_required
def home(request):
    memberships = Membership.objects.filter(user=request.user).select_related("organization").order_by("organization__name")
    return render(request, "webui/home.html", {"memberships": memberships})


@login_required
def organization_dashboard(request, organization_id):
    membership = _membership(request, organization_id)
    org = membership.organization
    context = _org_context(membership)
    context.update({
        "environment_count": org.environments.count(),
        "component_count": org.components.count(),
        "file_count": org.files.count(),
        "analysis_count": org.analysis_runs.count(),
        "recent_files": org.files.select_related("environment", "component").order_by("-uploaded_at")[:6],
        "recent_analyses": org.analysis_runs.select_related("environment").order_by("-created_at")[:6],
    })
    return render(request, "webui/organization_dashboard.html", context)


@login_required
def organization_transfer(request, organization_id):
    membership = _membership(request, organization_id)
    _require_role(membership, {Membership.Role.OWNER})
    org = membership.organization
    environments = list(org.environments.annotate(component_count=Count("components")).order_by("name"))

    if request.method == "POST":
        action = request.POST.get("action")
        if action == "export":
            requested_ids = set(request.POST.getlist("environment_ids"))
            environments_by_id = {str(environment.pk): environment for environment in environments}
            invalid_ids = requested_ids - set(environments_by_id)
            if invalid_ids:
                messages.error(request, "Die Auswahl enthält eine ungültige Umgebung. Bitte lade die Seite neu.")
            else:
                selected_ids = {environments_by_id[value].pk for value in requested_ids}
                payload = build_export(org, selected_ids)
                response = HttpResponse(
                    json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                    content_type="application/json; charset=utf-8",
                )
                response["Content-Disposition"] = f'attachment; filename="{org.slug}-infrastruktur.json"'
                _audit(membership, request, "organization.infrastructure_exported", org, {
                    "environment_count": len(payload["environments"]),
                    "component_count": len(payload["components"]),
                    "relationship_count": len(payload["relationships"]),
                })
                return response
        elif action == "import":
            upload = request.FILES.get("import_file")
            if upload is None:
                messages.error(request, "Wähle eine JSON-Datei für den Import aus.")
            else:
                try:
                    payload = decode_uploaded_json(upload)
                    imported_org = import_payload(payload, request.user)
                except OrganizationTransferError as exc:
                    messages.error(request, str(exc))
                else:
                    imported_membership = Membership.objects.get(organization=imported_org, user=request.user)
                    _audit(imported_membership, request, "organization.infrastructure_imported", imported_org, {
                        "environment_count": len(payload["environments"]),
                        "component_count": len(payload["components"]),
                        "relationship_count": len(payload["relationships"]),
                    })
                    messages.success(request, f"Organisation „{imported_org.name}“ wurde importiert. Der bestehende Datenbestand blieb unverändert.")
                    return redirect("webui:organization_dashboard", organization_id=imported_org.id)
        else:
            messages.error(request, "Unbekannte Aktion.")

    return render(request, "webui/organization_transfer.html", {
        **_org_context(membership), "org": org, "environments": environments,
        "import_max_mb": settings.UPLOAD_MAX_BYTES // (1024 * 1024),
    })


@login_required
def environments(request, organization_id):
    membership = _membership(request, organization_id)
    org = membership.organization
    form = EnvironmentForm(request.POST or None)
    if request.method == "POST":
        _require_role(membership, MANAGER_ROLES)
        if form.is_valid():
            instance = form.save(commit=False)
            instance.organization = org
            instance.save()
            _audit(membership, request, "environment.created", instance)
            messages.success(request, "Umgebung wurde angelegt.")
            return redirect("webui:environments", organization_id=org.id)
    page_obj = _page(request, org.environments.all().prefetch_related("components"))
    return render(request, "webui/environments.html", {**_org_context(membership), "form": form, "page_obj": page_obj})


@login_required
def environment_edit(request, organization_id, environment_id):
    membership = _membership(request, organization_id)
    _require_role(membership, MANAGER_ROLES)
    org = membership.organization
    instance = get_object_or_404(Environment, pk=environment_id, organization=org)
    form = EnvironmentForm(request.POST or None, instance=instance)
    if request.method == "POST" and form.is_valid():
        updated = form.save()
        _audit(membership, request, "environment.updated", updated)
        messages.success(request, "Umgebung wurde aktualisiert.")
        return redirect("webui:environments", organization_id=org.id)
    return render(request, "webui/environment_edit.html", {**_org_context(membership), "form": form, "environment": instance})


@login_required
def environment_delete(request, organization_id, environment_id):
    membership = _membership(request, organization_id)
    _require_role(membership, MANAGER_ROLES)
    org = membership.organization
    instance = get_object_or_404(Environment, pk=environment_id, organization=org)
    dependencies = instance.components.count() + instance.files.count() + instance.analysis_runs.count()
    if request.method == "POST":
        if dependencies:
            messages.error(request, "Diese Umgebung enthält Komponenten, Dateien oder Analysen und kann nicht gelöscht werden.")
            return redirect("webui:environments", organization_id=org.id)
        _audit(membership, request, "environment.deleted", instance)
        instance.delete()
        messages.success(request, "Leere Umgebung wurde gelöscht.")
        return redirect("webui:environments", organization_id=org.id)
    return render(request, "webui/confirm_delete.html", {**_org_context(membership), "object": instance, "dependencies": dependencies, "back_url": "webui:environments"})


@login_required
def components(request, organization_id):
    membership = _membership(request, organization_id)
    org = membership.organization
    form = ComponentForm(request.POST or None, organization=org)
    if request.method == "POST":
        _require_role(membership, MANAGER_ROLES)
        if form.is_valid():
            instance = form.save()
            _audit(membership, request, "component.created", instance)
            messages.success(request, "Komponente wurde angelegt.")
            return redirect("webui:components", organization_id=org.id)
    environments = list(org.environments.order_by("name"))
    valid_environment_ids = {str(environment.pk) for environment in environments}
    filters = {
        "component": request.GET.get("component", "").strip()[:180],
        "type": request.GET.get("type", "").strip()[:100],
        "environment": request.GET.get("environment", "").strip()[:36],
        "product": request.GET.get("product", "").strip()[:160],
    }
    if filters["environment"] not in valid_environment_ids:
        filters["environment"] = ""
    queryset = org.components.select_related("environment")
    if filters["component"]:
        queryset = queryset.filter(name__icontains=filters["component"])
    if filters["type"]:
        queryset = queryset.filter(component_type__icontains=filters["type"])
    if filters["environment"]:
        queryset = queryset.filter(environment_id=filters["environment"])
    if filters["product"]:
        queryset = queryset.filter(
            Q(product__icontains=filters["product"]) | Q(manufacturer__icontains=filters["product"])
        )

    sort_fields = {
        "component": "name",
        "type": "component_type",
        "environment": "environment__name",
        "product": ("manufacturer", "product"),
    }
    sort = request.GET.get("sort", "component")
    if sort not in sort_fields:
        sort = "component"
    direction = request.GET.get("direction", "asc").lower()
    if direction not in {"asc", "desc"}:
        direction = "asc"
    sort_field = sort_fields[sort]
    sort_columns = sort_field if isinstance(sort_field, tuple) else (sort_field,)
    direction_prefix = "-" if direction == "desc" else ""
    queryset = queryset.order_by(*(direction_prefix + column for column in sort_columns), "pk")

    page_obj = _page(request, queryset)
    preserved_params = {key: value for key, value in request.GET.items() if key != "page"}
    pagination_query = urlencode(preserved_params)
    filters_expanded = request.GET.get("show_filters") == "1"
    toggle_params = {key: value for key, value in preserved_params.items() if key != "show_filters"}
    if not filters_expanded:
        toggle_params["show_filters"] = "1"
    filters_toggle_url = "?" + urlencode(toggle_params) if toggle_params else "?"
    sort_links = {}
    for key in sort_fields:
        next_direction = "desc" if sort == key and direction == "asc" else "asc"
        params = {**preserved_params, "sort": key, "direction": next_direction}
        sort_links[key] = "?" + urlencode(params)
    return render(request, "webui/components.html", {
        **_org_context(membership), "form": form, "page_obj": page_obj,
        "filters": filters, "environments": environments,
        "active_sort": sort, "sort_direction": direction,
        "sort_links": sort_links, "pagination_query": pagination_query,
        "filters_expanded": filters_expanded, "filters_toggle_url": filters_toggle_url,
    })


@login_required
def component_edit(request, organization_id, component_id):
    membership = _membership(request, organization_id)
    _require_role(membership, MANAGER_ROLES)
    org = membership.organization
    instance = get_object_or_404(Component, pk=component_id, organization=org)
    form = ComponentForm(request.POST or None, instance=instance, organization=org)
    if request.method == "POST" and form.is_valid():
        updated = form.save()
        _audit(membership, request, "component.updated", updated)
        messages.success(request, "Komponente wurde aktualisiert.")
        return redirect("webui:components", organization_id=org.id)
    return render(request, "webui/component_edit.html", {**_org_context(membership), "form": form, "component": instance})


@login_required
def component_delete(request, organization_id, component_id):
    membership = _membership(request, organization_id)
    _require_role(membership, MANAGER_ROLES)
    org = membership.organization
    instance = get_object_or_404(Component, pk=component_id, organization=org)
    relationship_count = Relationship.objects.filter(organization=org).filter(source=instance).count() + Relationship.objects.filter(organization=org, target=instance).count()
    file_count = instance.files.count()
    if request.method == "POST":
        _audit(membership, request, "component.deleted", instance, {"relationships_removed": relationship_count, "files_detached": file_count})
        instance.delete()
        messages.success(request, "Komponente wurde gelöscht. Zugeordnete Dateien bleiben erhalten und werden ohne Komponente geführt.")
        return redirect("webui:components", organization_id=org.id)
    return render(request, "webui/confirm_delete.html", {**_org_context(membership), "object": instance, "dependencies": relationship_count + file_count, "relationship_count": relationship_count, "file_count": file_count, "back_url": "webui:components"})


@login_required
def relationships(request, organization_id):
    membership = _membership(request, organization_id)
    org = membership.organization
    form = RelationshipForm(request.POST or None, organization=org)
    if request.method == "POST":
        _require_role(membership, MANAGER_ROLES)
        if form.is_valid():
            instance = form.save()
            _audit(membership, request, "relationship.created", instance)
            messages.success(request, "Abhängigkeit wurde angelegt.")
            return redirect("webui:relationships", organization_id=org.id)
    environments = list(org.environments.order_by("name"))
    filters = {
        "source": request.GET.get("source", "").strip()[:180],
        "relationship": request.GET.get("relationship", "").strip()[:80],
        "target": request.GET.get("target", "").strip()[:180],
        "environment": request.GET.get("environment", "").strip()[:36],
    }
    if filters["environment"] not in {str(environment.pk) for environment in environments}:
        filters["environment"] = ""
    sort_fields = {"source": "source__name", "relationship": "relationship_type", "target": "target__name"}
    controls = _table_controls(request, sort_fields, "source")
    queryset = org.relationships.select_related("source", "source__environment", "target", "target__environment")
    if filters["source"]:
        queryset = queryset.filter(source__name__icontains=filters["source"])
    if filters["relationship"]:
        queryset = queryset.filter(relationship_type__icontains=filters["relationship"])
    if filters["target"]:
        queryset = queryset.filter(target__name__icontains=filters["target"])
    if filters["environment"]:
        queryset = queryset.filter(
            Q(source__environment_id=filters["environment"])
            | Q(target__environment_id=filters["environment"])
        )
    sort_field = sort_fields[controls["active_sort"]]
    queryset = queryset.order_by(("-" if controls["sort_direction"] == "desc" else "") + sort_field, "pk")
    page_obj = _page(request, queryset)
    return render(request, "webui/relationships.html", {
        **_org_context(membership), "form": form, "page_obj": page_obj,
        "filters": filters, "environments": environments, **controls,
    })


@login_required
def relationship_edit(request, organization_id, relationship_id):
    membership = _membership(request, organization_id)
    _require_role(membership, MANAGER_ROLES)
    org = membership.organization
    instance = get_object_or_404(Relationship, pk=relationship_id, organization=org)
    form = RelationshipForm(request.POST or None, instance=instance, organization=org)
    if request.method == "POST" and form.is_valid():
        updated = form.save()
        _audit(membership, request, "relationship.updated", updated)
        messages.success(request, "Abhängigkeit wurde aktualisiert.")
        return redirect("webui:relationships", organization_id=org.id)
    return render(request, "webui/relationship_edit.html", {**_org_context(membership), "form": form, "relationship": instance})


@login_required
def relationship_delete(request, organization_id, relationship_id):
    membership = _membership(request, organization_id)
    _require_role(membership, MANAGER_ROLES)
    org = membership.organization
    instance = get_object_or_404(Relationship, pk=relationship_id, organization=org)
    if request.method == "POST":
        _audit(membership, request, "relationship.deleted", instance)
        instance.delete()
        messages.success(request, "Abhängigkeit wurde gelöscht.")
        return redirect("webui:relationships", organization_id=org.id)
    return render(request, "webui/confirm_delete.html", {**_org_context(membership), "object": instance, "dependencies": 0, "back_url": "webui:relationships"})


@login_required
def files(request, organization_id):
    membership = _membership(request, organization_id)
    org = membership.organization
    form = FileUploadForm(request.POST or None, request.FILES or None, organization=org)
    if request.method == "POST":
        _require_role(membership, MANAGER_ROLES)
        if form.is_valid():
            data = form.cleaned_data
            try:
                asset = create_file_asset(
                    organization=org, user=request.user, environment=data["environment"],
                    component=data.get("component"), kind=data["kind"], upload=data["file"],
                )
            except Exception:
                logger.exception("File upload failed for organization %s", org.id)
                form.add_error(None, "Die Datei konnte nicht sicher gespeichert werden. Prüfe den Speicher und versuche es erneut.")
            else:
                messages.success(request, f"{asset.original_filename} wurde übernommen und zur Verarbeitung eingereiht.")
                return redirect("webui:files", organization_id=org.id)
    environments = list(org.environments.order_by("name"))
    filters = {
        "file": request.GET.get("file", "").strip()[:255],
        "environment": request.GET.get("environment", "").strip()[:36],
        "component": request.GET.get("component", "").strip()[:180],
        "kind": request.GET.get("kind", "").strip()[:16],
        "status": request.GET.get("status", "").strip()[:16],
    }
    if filters["environment"] not in {str(environment.pk) for environment in environments}:
        filters["environment"] = ""
    if filters["kind"] not in {value for value, _ in FileAsset.Kind.choices}:
        filters["kind"] = ""
    if filters["status"] not in {value for value, _ in FileAsset.Status.choices}:
        filters["status"] = ""
    sort_fields = {
        "file": "original_filename", "environment": "environment__name",
        "kind": "kind", "status": "status", "uploaded": "uploaded_at",
    }
    controls = _table_controls(request, sort_fields, "uploaded")
    sort_field = sort_fields[controls["active_sort"]]
    queryset = org.files.select_related("environment", "component", "job")
    if filters["file"]:
        queryset = queryset.filter(original_filename__icontains=filters["file"])
    if filters["environment"]:
        queryset = queryset.filter(environment_id=filters["environment"])
    if filters["component"]:
        queryset = queryset.filter(component__name__icontains=filters["component"])
    if filters["kind"]:
        queryset = queryset.filter(kind=filters["kind"])
    if filters["status"]:
        queryset = queryset.filter(status=filters["status"])
    queryset = queryset.order_by(("-" if controls["sort_direction"] == "desc" else "") + sort_field, "pk")
    page_obj = _page(request, queryset)
    return render(request, "webui/files.html", {
        **_org_context(membership), "form": form, "page_obj": page_obj,
        "filters": filters, "environments": environments,
        "kind_choices": FileAsset.Kind.choices, "status_choices": FileAsset.Status.choices,
        **controls,
    })


@login_required
def file_detail(request, organization_id, asset_id):
    membership = _membership(request, organization_id)
    org = membership.organization
    asset = get_object_or_404(FileAsset.objects.select_related("environment", "component", "job"), pk=asset_id, organization=org)
    context = {**_org_context(membership), "asset": asset, "events_page": None, "chunks_page": None}
    requested_line = request.GET.get("line")
    if asset.status != FileAsset.Status.EXPIRED and asset.content_expired_at is None:
        if asset.kind == FileAsset.Kind.LOG:
            rows = LogEvent.objects.filter(asset=asset).order_by("line_number")
            if requested_line and requested_line.isdigit():
                context["jump_line"] = int(requested_line)
                request.GET = request.GET.copy()
                request.GET["page"] = str(math.ceil(int(requested_line) / 100))
            context["events_page"] = _page(request, rows, 100)
        else:
            rows = DocumentChunk.objects.filter(asset=asset).order_by("chunk_index")
            if requested_line and requested_line.isdigit():
                context["jump_chunk"] = int(requested_line)
                request.GET = request.GET.copy()
                request.GET["page"] = str(math.ceil((int(requested_line) + 1) / 100))
            context["chunks_page"] = _page(request, rows, 100)
    return render(request, "webui/file_detail.html", context)


@login_required
def analyses(request, organization_id):
    membership = _membership(request, organization_id)
    org = membership.organization
    form = AnalysisForm(request.POST or None, organization=org)
    if request.method == "POST":
        _require_role(membership, ANALYST_ROLES)
        if form.is_valid():
            selected = form.cleaned_data["files"]
            environments = set(selected.values_list("environment_id", flat=True).distinct())
            if len(environments) != 1:
                form.add_error("files", "Alle Quellen müssen aus derselben Umgebung stammen.")
            else:
                component_ids = set(selected.exclude(component_id__isnull=True).values_list("component_id", flat=True).distinct())
                with transaction.atomic():
                    run = AnalysisRun.objects.create(
                        organization=org, environment_id=next(iter(environments)),
                        component_id=next(iter(component_ids)) if len(component_ids) == 1 else None,
                        requested_by=request.user, question=form.cleaned_data["question"],
                    )
                    run.files.set(selected)
                    AuditEvent.objects.create(organization=org, actor=request.user, action="analysis.requested", resource_type="analysis.analysisrun", resource_id=str(run.id), metadata={"file_count": selected.count()})
                    transaction.on_commit(lambda: dispatch_analysis(run.id))
                messages.success(request, "Analyse wurde eingereiht. Lade die Seite später neu, um den Status zu sehen.")
                return redirect("webui:analysis_detail", organization_id=org.id, run_id=run.id)
    environments = list(org.environments.order_by("name"))
    filters = {
        "question": request.GET.get("question", "").strip()[:240],
        "environment": request.GET.get("environment", "").strip()[:36],
        "status": request.GET.get("status", "").strip()[:16],
    }
    if filters["environment"] not in {str(environment.pk) for environment in environments}:
        filters["environment"] = ""
    if filters["status"] not in {value for value, _ in AnalysisRun.Status.choices}:
        filters["status"] = ""
    sort_fields = {
        "question": "question", "environment": "environment__name",
        "status": "status", "created": "created_at",
    }
    controls = _table_controls(request, sort_fields, "created")
    sort_field = sort_fields[controls["active_sort"]]
    runs = org.analysis_runs.select_related("environment", "requested_by")
    if filters["question"]:
        runs = runs.filter(question__icontains=filters["question"])
    if filters["environment"]:
        runs = runs.filter(environment_id=filters["environment"])
    if filters["status"]:
        runs = runs.filter(status=filters["status"])
    runs = runs.order_by(("-" if controls["sort_direction"] == "desc" else "") + sort_field, "pk")
    return render(request, "webui/analyses.html", {
        **_org_context(membership), "form": form, "page_obj": _page(request, runs),
        "filters": filters, "environments": environments,
        "status_choices": AnalysisRun.Status.choices, **controls,
    })


@login_required
def analysis_detail(request, organization_id, run_id):
    membership = _membership(request, organization_id)
    org = membership.organization
    run = get_object_or_404(
        org.analysis_runs.select_related("environment", "component", "requested_by").prefetch_related(
            "files", "findings__citations__asset", "findings__hypothesis",
            "correlations__members__event__asset", "correlations__members__component",
        ), pk=run_id,
    )
    critical_timeline = _critical_correlation_timeline(run) if run.status == AnalysisRun.Status.COMPLETED else []
    return render(request, "webui/analysis_detail.html", {
        **_org_context(membership), "run": run,
        "critical_timeline": critical_timeline,
        "critical_timeline_count": sum(1 for item in critical_timeline if item["is_critical"]),
        "critical_context_count": sum(1 for item in critical_timeline if not item["is_critical"]),
        "hypothesis_status_choices": Hypothesis.Status.choices,
        "can_update_hypotheses": membership.role in ANALYST_ROLES,
    })


@login_required
@require_POST
def hypothesis_update(request, organization_id, run_id, hypothesis_id):
    membership = _membership(request, organization_id)
    _require_role(membership, ANALYST_ROLES)
    org = membership.organization
    hypothesis = get_object_or_404(
        Hypothesis.objects.select_related("finding", "finding__run"),
        pk=hypothesis_id, finding__run_id=run_id, finding__run__organization=org,
    )
    form = HypothesisForm(request.POST, hypothesis=hypothesis)
    if form.is_valid():
        hypothesis.status = form.cleaned_data["status"]
        hypothesis.resolution_notes = form.cleaned_data["resolution_notes"]
        hypothesis.updated_by = request.user
        hypothesis.save()
        _audit(membership, request, "hypothesis.updated", hypothesis, {"status": hypothesis.status})
        messages.success(request, "Hypothese wurde aktualisiert.")
    else:
        messages.error(request, "Hypothese wurde nicht geändert: " + "; ".join(str(error) for error in form.errors.values()))
    return redirect("webui:analysis_detail", organization_id=org.id, run_id=run_id)
