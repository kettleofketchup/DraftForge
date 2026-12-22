from collections.abc import Iterable
from typing import Any, Self

from django.db import models
from django.utils import timezone


class PlayerProfileMixin(models.Model):
    """Abstract base for game-specific player profiles.

    The player's Steam Friend ID lives on ``CustomUser.steam_account_id``.
    """

    class Meta:
        abstract = True


class PlayerDotaProfile(PlayerProfileMixin):
    """Dota 2-specific player profile, scoped to an org membership."""

    RANK_STATUS_CHOICES = [
        ("active", "Active"),
        ("previous", "Previously Ranked"),
        ("never", "Never Ranked"),
    ]
    RANK_STATUSES = tuple(value for value, _ in RANK_STATUS_CHOICES)
    DEFAULT_RANK_STATUS = "never"
    # Same rule as the org 0011 backfill (org/tests/rank_evidence_cases.py).
    RANK_EVIDENCE_FIELDS = (
        "rank_medal",
        "battle_cup_tier",
        "rank_screenshot",
        "battlecup_screenshot",
    )

    org_user = models.OneToOneField(
        "org.OrgUser",
        on_delete=models.CASCADE,
        related_name="dota_profile",
    )
    rank_status = models.CharField(
        max_length=10, choices=RANK_STATUS_CHOICES, default=DEFAULT_RANK_STATUS
    )
    rank_declared_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="When the player last chose a rank status; null means undeclared",
    )
    rank_medal = models.CharField(
        max_length=50,
        blank=True,
        default="",
        help_text="Medal tier (Herald, Guardian, Crusader, Archon, Legend, Ancient, Divine, Immortal)",
    )
    rank_date = models.DateField(
        null=True,
        blank=True,
        help_text="When user last held this rank (for 'previous' status)",
    )
    battle_cup_tier = models.IntegerField(
        null=True,
        blank=True,
        help_text="Max battle cup ticket tier (for 'never' ranked users)",
    )
    mmr = models.IntegerField(
        null=True,
        blank=True,
        help_text="Self-reported numeric MMR",
    )
    rank_screenshot = models.URLField(
        max_length=500,
        blank=True,
        default="",
        help_text="URL to uploaded MMR screenshot",
    )
    battlecup_screenshot = models.URLField(
        max_length=500,
        blank=True,
        default="",
        help_text="URL to uploaded battle cup ticket screenshot",
    )
    pos_1 = models.BooleanField(default=False, help_text="Carry")
    pos_2 = models.BooleanField(default=False, help_text="Mid")
    pos_3 = models.BooleanField(default=False, help_text="Offlane")
    pos_4 = models.BooleanField(default=False, help_text="Soft Support")
    pos_5 = models.BooleanField(default=False, help_text="Hard Support")
    rank_proof_validated_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="When staff last validated the rank medal and screenshot",
    )
    rank_proof_validated_by = models.ForeignKey(
        "app.CustomUser",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    battlecup_proof_validated_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="When staff last validated the battle cup tier and screenshot",
    )
    battlecup_proof_validated_by = models.ForeignKey(
        "app.CustomUser",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )

    # Evidence fields whose change voids the staff validation of that proof.
    PROOF_EVIDENCE: dict[tuple[str, str], tuple[str, ...]] = {
        ("rank_proof_validated_at", "rank_proof_validated_by"): (
            "rank_medal",
            "rank_screenshot",
        ),
        ("battlecup_proof_validated_at", "battlecup_proof_validated_by"): (
            "battle_cup_tier",
            "battlecup_screenshot",
        ),
    }
    _loaded_evidence: dict[str, Any]

    @classmethod
    def from_db(
        cls, db: str | None, field_names: Iterable[str], values: Iterable[Any]
    ) -> Self:
        instance = super().from_db(db, field_names, values)
        instance._loaded_evidence = {
            name: instance.__dict__[name]
            for fields in cls.PROOF_EVIDENCE.values()
            for name in fields
            if name in instance.__dict__
        }
        return instance

    def _void_changed_proof(self, writing: Iterable[str] | None) -> list[str]:
        loaded = getattr(self, "_loaded_evidence", None)
        if not loaded:
            return []
        written = None if writing is None else set(writing)
        voided: list[str] = []
        for proof_fields, evidence in self.PROOF_EVIDENCE.items():
            if not any(
                name in loaded
                and (written is None or name in written)
                and loaded[name] != getattr(self, name)
                for name in evidence
            ):
                continue
            at, by = proof_fields
            if getattr(self, at) is None and getattr(self, f"{by}_id") is None:
                continue
            setattr(self, at, None)
            setattr(self, by, None)
            voided.extend(proof_fields)
        return voided

    def save(self, *args: Any, **kwargs: Any) -> None:
        update_fields = kwargs.get("update_fields")
        voided = self._void_changed_proof(update_fields)
        if update_fields is not None:
            if voided:
                kwargs["update_fields"] = list(dict.fromkeys([*update_fields, *voided]))
        elif not self._state.adding and not args and not kwargs.get("force_insert"):
            # A full save from a stale instance must not undo a concurrent
            # staff (in)validation: proof is only written when named or voided.
            proof = {name for fields in self.PROOF_EVIDENCE for name in fields}
            kwargs["update_fields"] = [
                f.name
                for f in self._meta.concrete_fields
                if not f.primary_key and (f.name not in proof or f.name in voided)
            ]
        super().save(*args, **kwargs)
        self._loaded_evidence = {
            name: getattr(self, name)
            for fields in self.PROOF_EVIDENCE.values()
            for name in fields
        }

    def declare_rank(self, rank_status: str) -> None:
        """Record an explicit rank answer; the caller saves."""
        if rank_status not in self.RANK_STATUSES:
            raise ValueError(f"Unknown rank status: {rank_status!r}")
        self.rank_status = rank_status
        self.rank_declared_at = timezone.now()

    @property
    def is_rank_declared(self) -> bool:
        return (
            self.rank_declared_at is not None and self.rank_status in self.RANK_STATUSES
        )

    def has_rank_evidence(self) -> bool:
        """True when the row departs from the default rank answer."""
        return self.rank_status != self.DEFAULT_RANK_STATUS or any(
            getattr(self, field) not in ("", None)
            for field in self.RANK_EVIDENCE_FIELDS
        )

    def sync_rank_declaration(self, previous_status: str) -> None:
        """Declare after an edit that changed the status or added rank evidence.

        Re-sending the stored status alone (as the profile card does) is not a
        declaration; the caller saves.
        """
        if self.rank_status != previous_status or (
            self.rank_declared_at is None and self.has_rank_evidence()
        ):
            self.declare_rank(self.rank_status)

    class Meta:
        verbose_name = "Player Dota Profile"

    def __str__(self) -> str:
        return f"{self.org_user} — Dota ({self.rank_status})"


class PlayerDeadlockProfile(PlayerProfileMixin):
    """Deadlock-specific player profile, scoped to an org membership."""

    org_user = models.OneToOneField(
        "org.OrgUser",
        on_delete=models.CASCADE,
        related_name="deadlock_profile",
    )
    rank = models.CharField(
        max_length=100,
        blank=True,
        default="",
        help_text="Self-reported rank (loose string)",
    )
    rank_date = models.DateField(
        null=True,
        blank=True,
        help_text="When user last played ranked",
    )

    class Meta:
        verbose_name = "Player Deadlock Profile"

    def __str__(self) -> str:
        return f"{self.org_user} — Deadlock ({self.rank or 'unranked'})"
