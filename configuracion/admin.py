from django.contrib import admin
from . import models

for modelo in (models.SystemConfiguration, models.CompanyConfiguration, models.ProjectConfiguration,
               models.InventoryConfiguration, models.FinancialConfiguration, models.NotificationConfiguration,
               models.AIConfiguration, models.SecurityConfiguration, models.ReportConfiguration,
               models.EvidenceConfiguration, models.UserPreference, models.CatalogOption):
    admin.site.register(modelo)


@admin.register(models.AuditEvent)
class AuditAdmin(admin.ModelAdmin):
    list_display = ['creado_en', 'usuario', 'accion', 'recurso']

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
