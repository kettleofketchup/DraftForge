from django.db import models


class OrgTheme(models.Model):
    """An organization's theme. Read via org.theme.service.get_org_theme; no row means none."""

    organization = models.OneToOneField(
        "org.Organization",
        on_delete=models.CASCADE,
        related_name="theme",
    )
    config = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "organization theme"
        verbose_name_plural = "organization themes"

    def __str__(self) -> str:
        return f"Theme for {self.organization_id}"
