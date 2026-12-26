from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.pagination import PageNumberPagination
from django.conf import settings
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import AuditEvent, Component, Environment, Membership, Organization, Relationship
from .serializers import ComponentSerializer, EnvironmentSerializer, OrganizationSummarySerializer, RelationshipSerializer


def paginated_response(request, queryset, serializer_class, context=None):
    paginator = PageNumberPagination()
    paginator.page_size = settings.API_PAGE_SIZE
    paginator.page_size_query_param = "page_size"
    paginator.max_page_size = settings.API_MAX_PAGE_SIZE
    page = paginator.paginate_queryset(queryset, request)
    if page is None:
        data = serializer_class(queryset, many=True, context=context).data
        return Response(data)
    return paginator.get_paginated_response(serializer_class(page, many=True, context=context).data)


class OrganizationScopedView(APIView):
    write_roles = {Membership.Role.OWNER, Membership.Role.ADMIN}

    def get_organization(self, request, organization_id):
        membership = get_object_or_404(
            Membership.objects.select_related("organization"),
            organization_id=organization_id, user=request.user,
        )
        return membership.organization, membership.role

    def ensure_writer(self, role):
        if role not in self.write_roles:
            raise PermissionDenied("Diese Rolle darf Infrastruktur nicht ändern.")

    def audit(self, request, organization, action, instance):
        AuditEvent.objects.create(
            organization=organization, actor=request.user, action=action,
            resource_type=instance._meta.label_lower, resource_id=str(instance.pk),
        )


class OrganizationListView(APIView):
    def get(self, request):
        orgs = Organization.objects.filter(memberships__user=request.user).distinct()
        return paginated_response(request, orgs, OrganizationSummarySerializer)


class EnvironmentListCreateView(OrganizationScopedView):
    def get(self, request, organization_id):
        org, _ = self.get_organization(request, organization_id)
        return paginated_response(request, org.environments.all(), EnvironmentSerializer)

    def post(self, request, organization_id):
        org, role = self.get_organization(request, organization_id)
        self.ensure_writer(role)
        serializer = EnvironmentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        instance = serializer.save(organization=org)
        self.audit(request, org, "environment.created", instance)
        return Response(EnvironmentSerializer(instance).data, status=status.HTTP_201_CREATED)


class ComponentListCreateView(OrganizationScopedView):
    def get(self, request, organization_id):
        org, _ = self.get_organization(request, organization_id)
        return paginated_response(request, org.components.select_related("environment"), ComponentSerializer)

    def post(self, request, organization_id):
        org, role = self.get_organization(request, organization_id)
        self.ensure_writer(role)
        serializer = ComponentSerializer(data=request.data, context={"organization": org})
        serializer.is_valid(raise_exception=True)
        instance = serializer.save(organization=org)
        self.audit(request, org, "component.created", instance)
        return Response(ComponentSerializer(instance).data, status=status.HTTP_201_CREATED)


class RelationshipListCreateView(OrganizationScopedView):
    def get(self, request, organization_id):
        org, _ = self.get_organization(request, organization_id)
        return paginated_response(request, org.relationships.select_related("source", "target"), RelationshipSerializer)

    def post(self, request, organization_id):
        org, role = self.get_organization(request, organization_id)
        self.ensure_writer(role)
        serializer = RelationshipSerializer(data=request.data, context={"organization": org})
        serializer.is_valid(raise_exception=True)
        instance = serializer.save(organization=org)
        self.audit(request, org, "relationship.created", instance)
        return Response(RelationshipSerializer(instance).data, status=status.HTTP_201_CREATED)
