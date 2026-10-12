from django.contrib import admin

# Register your models here.

from .models import AbonneNewsletter

@admin.register(AbonneNewsletter)
class AbonneNewsletterAdmin(admin.ModelAdmin):
    list_display = ("email", "date_inscription", "actif")
    list_filter = ("actif",)
    search_fields = ("email",)