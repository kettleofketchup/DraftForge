from django.db import models

from orgsites.labels import LABEL_MAX


class OrgSiteLabel(models.Model):
    """A subdomain name: live while ``released_at`` is null, on hold afterwards."""

    label = models.CharField(max_length=LABEL_MAX, unique=True)
    # No database constraint: a release without this app must still be able to
    # delete an organization that has rows here.
    organization = models.ForeignKey(
        "org.Organization",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="site_labels",
        db_constraint=False,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    released_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["organization"],
                condition=models.Q(released_at__isnull=True),
                name="uniq_active_org_site_label",
            ),
        ]

    def __str__(self) -> str:
        state = "live" if self.released_at is None else "held"
        return f"{self.label} ({state})"
