import json

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from rest_framework.test import APIClient

from apps.infrastructure.models import AuditEvent, Component, Environment, Membership, Organization


class InfrastructureApiTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username="analyst", password="test-pass")
        self.org = Organization.objects.create(name="Platform Team", slug="platform-team")
        Membership.objects.create(organization=self.org, user=self.user, role=Membership.Role.ADMIN)
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def test_create_environment_and_component(self):
        env_response = self.client.post(
            f"/api/v1/organizations/{self.org.id}/environments/",
            {"name": "Production", "slug": "production"}, format="json",
        )
        self.assertEqual(env_response.status_code, 201, env_response.data)
        component_response = self.client.post(
            f"/api/v1/organizations/{self.org.id}/components/",
            {"environment": env_response.data["id"], "name": "web-01", "component_type": "web-server", "properties": {"region": "dc-1"}},
            format="json",
        )
        self.assertEqual(component_response.status_code, 201, component_response.data)
        self.assertEqual(Component.objects.count(), 1)
        self.assertEqual(AuditEvent.objects.count(), 2)

    def test_membership_is_required_to_read_organization(self):
        other = get_user_model().objects.create_user(username="other", password="pass")
        self.client.force_authenticate(other)
        response = self.client.get(f"/api/v1/organizations/{self.org.id}/environments/")
        self.assertEqual(response.status_code, 404)

    def test_viewer_cannot_create_environment(self):
        viewer = get_user_model().objects.create_user(username="viewer", password="pass")
        Membership.objects.create(organization=self.org, user=viewer, role=Membership.Role.VIEWER)
        self.client.force_authenticate(viewer)
        response = self.client.post(
            f"/api/v1/organizations/{self.org.id}/environments/",
            {"name": "Test", "slug": "test"}, format="json",
        )
        self.assertEqual(response.status_code, 403)

    def test_component_cannot_reference_foreign_organization_environment(self):
        foreign = Organization.objects.create(name="Another Team", slug="another-team")
        env = Environment.objects.create(organization=foreign, name="Prod", slug="prod")
        response = self.client.post(
            f"/api/v1/organizations/{self.org.id}/components/",
            {"environment": str(env.id), "name": "secret", "component_type": "database"}, format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(Component.objects.count(), 0)

    def test_component_list_is_paginated_with_bounded_page_size(self):
        from apps.infrastructure.models import Component, Environment
        environment = Environment.objects.create(organization=self.org, name="Production", slug="production")
        Component.objects.create(organization=self.org, environment=environment, name="web-01", component_type="web")
        Component.objects.create(organization=self.org, environment=environment, name="db-01", component_type="database")
        response = self.client.get(f"/api/v1/organizations/{self.org.id}/components/?page_size=1")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["count"], 2)
        self.assertEqual(len(response.data["results"]), 1)
