from django.contrib import admin
from .models import AuditEvent, Component, Environment, Membership, Organization, Relationship


@admin.register(Organization)
class OrganizationAdmin(admin.ModelAdmin):
    list_display = ("name", "slug", "created_at")
    search_fields = ("name", "slug")


@admin.register(Membership)
class MembershipAdmin(admin.ModelAdmin):
    list_display = ("organization", "user", "role", "created_at")
    list_filter = ("role", "organization")
    search_fields = ("user__username", "organization__name")


@admin.register(Environment)
class EnvironmentAdmin(admin.ModelAdmin):
    list_display = ("name", "organization", "slug")
    list_filter = ("organization",)


@admin.register(Component)
class ComponentAdmin(admin.ModelAdmin):
    list_display = ("name", "component_type", "environment", "organization")
    list_filter = ("component_type", "organization", "environment")
    search_fields = ("name", "manufacturer", "product")


@admin.register(Relationship)
class RelationshipAdmin(admin.ModelAdmin):
    list_display = ("source", "relationship_type", "target", "organization")
    list_filter = ("relationship_type", "organization")


@admin.register(AuditEvent)
class AuditEventAdmin(admin.ModelAdmin):
    list_display = ("created_at", "organization", "actor", "action", "resource_type")
    list_filter = ("action", "organization")
    readonly_fields = [field.name for field in AuditEvent._meta.fields]
