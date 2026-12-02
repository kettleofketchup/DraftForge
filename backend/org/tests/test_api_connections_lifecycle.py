import json

from django.contrib import admin
from django.db import transaction
from django.test import RequestFactory, override_settings
from django.utils import timezone
from structlog.testing import capture_logs

from app.models import CustomUser
from events.tests.actors import SYSTEM
from org.api_connections.authority import (
    ConnectionAuthorityLost,
    assert_connection_authority,
)
from org.api_connections.config import apply_config_patch
from org.api_connections.lifecycle import (
    ConnectionConflict,
    disable_orphaned_outbound,
    handle_credential_owner_loss,
    issue_connection_key,
)
from org.api_connections.schemas import ConnectionConfigError
from org.api_tokens.tokens import issue_token, lookup_token
from org.models import (
    OrgApiConnection,
    OrgApiDmDelivery,
    OrgApiSyncRun,
    OrgApiToken,
    OrgLog,
)
from org.tests.test_api_connections_crypto import OLD_KEY
from org.tests.test_api_tokens import ApiTokenBase
from org.views import ClaimRequestViewSet
from user.discord_accounts import merge_discord_accounts


class ConnectionLifecycleTests(ApiTokenBase):
    def test_legacy_multi_key_rotation_revokes_all(self) -> None:
        old = issue_token(self.org, self.admin, "Legacy")
        connection = old.token.connection
        OrgApiConnection.objects.filter(pk=connection.pk).update(
            legacy_multi_credential=True
        )
        OrgApiToken.objects.filter(pk=old.token.pk).update(legacy_credential=True)
        other = OrgApiToken.objects.create(
            organization=self.org,
            connection=connection,
            user=self.admin2,
            legacy_credential=True,
            prefix="other",
            secret_hash="0" * 64,
            operations=["mmr:read"],
        )
        connection.refresh_from_db()
        token, raw = issue_connection_key(
            connection,
            actor=self.admin2,
            rotate=True,
            confirmed_operations=["mmr:write", "mmr:read"],
        )
        self.assertEqual(token.connection_id, connection.pk)
        self.assertEqual(token.user, self.admin2)
        self.assertEqual(self.bearer(old.raw).get(self.sync_url()).status_code, 401)
        other.refresh_from_db()
        self.assertIsNotNone(other.revoked_at)
        self.assertEqual(self.bearer(raw).get(self.sync_url()).status_code, 200)
        connection.refresh_from_db()
        self.assertFalse(connection.legacy_multi_credential)

    def dm_connection(self, **fields: object) -> OrgApiConnection:
        return OrgApiConnection.objects.create(
            organization=self.org,
            name="DM",
            enabled=True,
            dm_delivery_enabled=True,
            dm_delivery_enabled_at=timezone.now(),
            outbound_base_url="https://adapter.example",
            outbound_authorizer=self.admin,
            **fields,
        )

    def dm_rows(self, connection: OrgApiConnection) -> dict[str, OrgApiDmDelivery]:
        return {
            state: OrgApiDmDelivery.objects.create(
                connection=connection,
                org_user=self.ou_alice,
                dm_id=index + 1,
                sequence=5,
                outcome_id=index + 1,
                dm_status="sent",
                state=state,
            )
            for index, state in enumerate(
                ("pending", "in_flight", "retry", "paused", "applied")
            )
        }

    def test_dm_effective_gate_tracks_disabled_intervals(self) -> None:
        connection = OrgApiConnection.objects.create(organization=self.org, name="Gate")

        def patch(**fields: object) -> OrgApiConnection:
            return apply_config_patch(
                connection,
                actor=self.admin,
                patch=fields,
                expected_version=connection.config_version,
            )

        connection = patch(
            outbound_base_url="https://adapter.example", dm_delivery_enabled=True
        )
        self.assertIsNone(connection.dm_delivery_enabled_at)
        before = timezone.now()
        connection = patch(enabled=True)
        first = connection.dm_delivery_enabled_at
        self.assertIsNotNone(first)
        self.assertGreaterEqual(first, before)
        connection = patch(name="Renamed", dm_delivery_config={"include_unsent": True})
        self.assertEqual(connection.dm_delivery_enabled_at, first)
        with self.assertRaises(ConnectionConfigError) as stale:
            apply_config_patch(
                connection,
                actor=self.admin,
                patch={"dm_delivery_enabled": False},
                expected_version=connection.config_version - 1,
            )
        self.assertEqual(stale.exception.code, "configuration_changed")
        connection = patch(dm_delivery_enabled=False)
        self.assertIsNone(connection.dm_delivery_enabled_at)
        connection = patch(dm_delivery_enabled=True)
        second = connection.dm_delivery_enabled_at
        self.assertIsNotNone(second)
        self.assertGreater(second, first)
        connection = patch(enabled=False)
        self.assertIsNone(connection.dm_delivery_enabled_at)
        connection = patch(enabled=True)
        self.assertGreater(connection.dm_delivery_enabled_at, second)

    def test_dm_lifecycle_keeps_history_except_archive(self) -> None:
        lost = self.dm_connection()
        lost_rows = self.dm_rows(lost)
        self.org.admins.remove(self.admin)
        handle_credential_owner_loss(self.admin, organization_id=self.org.pk)
        lost.refresh_from_db()
        self.assertFalse(lost.dm_delivery_enabled)
        self.assertIsNone(lost.dm_delivery_enabled_at)
        self.assertEqual(lost.last_error_code, "authority_lost")
        for state, row in lost_rows.items():
            row.refresh_from_db()
            self.assertEqual(row.state, state)

        orphan = self.dm_connection()
        OrgApiConnection.objects.filter(pk=orphan.pk).update(outbound_authorizer=None)
        orphan_rows = self.dm_rows(orphan)
        disable_orphaned_outbound(orphan.pk)
        orphan.refresh_from_db()
        self.assertFalse(orphan.dm_delivery_enabled)
        self.assertIsNone(orphan.dm_delivery_enabled_at)
        for state, row in orphan_rows.items():
            row.refresh_from_db()
            self.assertEqual(row.state, state)

        self.org.admins.add(self.admin)
        kept = self.dm_connection()
        kept_rows = self.dm_rows(kept)
        self.client.force_authenticate(self.admin)
        url = f"/api/organizations/{self.org.pk}/api-connections/{kept.pk}/"
        renamed = self.client.patch(
            url,
            {"config_version": kept.config_version, "name": "Edited"},
            format="json",
        )
        self.assertEqual(renamed.status_code, 200, renamed.data)
        for state, row in kept_rows.items():
            row.refresh_from_db()
            self.assertEqual(row.state, state)
        archived = self.client.delete(url)
        self.assertEqual(archived.status_code, 200, archived.data)
        kept.refresh_from_db()
        self.assertFalse(kept.dm_delivery_enabled)
        self.assertIsNone(kept.dm_delivery_enabled_at)
        for state, row in kept_rows.items():
            row.refresh_from_db()
            if state == "applied":
                self.assertEqual(row.state, "applied")
            else:
                self.assertEqual(row.state, "canceled")
                self.assertEqual(row.last_reason, "connection_archived")

    def test_delete_and_merge_scrub_authority(self) -> None:
        for mode in ("delete", "merge"):
            with self.subTest(mode=mode):
                owner = CustomUser.objects.create_user(username=f"owner-{mode}")
                keeper = CustomUser.objects.create_user(username=f"keeper-{mode}")
                self.org.admins.add(owner, keeper)
                issued = issue_token(self.org, owner, mode)
                connection = issued.token.connection
                OrgApiConnection.objects.filter(pk=connection.pk).update(
                    outbound_auth="bearer",
                    outbound_credential_ciphertext="synthetic-ciphertext",
                    outbound_credential_owner=owner,
                    mmr_push_enabled=True,
                )
                if mode == "merge":
                    merge_discord_accounts(keeper, owner)
                else:
                    request = RequestFactory().delete("/admin/")
                    request.user = self.site_admin
                    admin.site._registry[CustomUser].delete_model(request, owner)
                connection.refresh_from_db()
                self.assertEqual(connection.outbound_credential_ciphertext, "")
                self.assertIsNone(connection.outbound_credential_owner_id)
                self.assertFalse(connection.mmr_push_enabled)
                self.assertEqual(
                    self.bearer(issued.raw).get(self.sync_url()).status_code, 401
                )
                self.assertTrue(
                    OrgLog.objects.filter(
                        action="api_connection_owner_lost",
                        details__connection_id=connection.pk,
                    ).exists()
                )

    def test_auth_none_authorizer_lifecycle(self) -> None:
        connection = OrgApiConnection.objects.create(
            organization=self.org, name="No auth"
        )
        connection = apply_config_patch(
            connection,
            actor=self.admin,
            patch={
                "outbound_base_url": "https://ratings.example",
                "mmr_push_enabled": True,
            },
            expected_version=1,
        )
        self.assertEqual(connection.outbound_authorizer, self.admin)
        self.assertEqual(connection.outbound_credential_ciphertext, "")
        assert_connection_authority(
            connection, direction="mmr_push", testing=True, requester=self.admin
        )
        self.org.admins.remove(self.admin)
        with self.assertRaises(ConnectionAuthorityLost) as lost:
            assert_connection_authority(
                connection, direction="mmr_push", testing=True, requester=self.admin2
            )
        lost.exception.cleanup()
        connection.refresh_from_db()
        self.assertIsNone(connection.outbound_authorizer_id)
        self.assertFalse(connection.mmr_push_enabled)

    def test_owner_loss_does_not_transfer_auth_none_authorizer(self) -> None:
        connection = OrgApiConnection.objects.create(
            organization=self.org,
            name="No auth",
            outbound_authorizer=self.admin,
            mmr_pull_enabled=True,
        )
        handle_credential_owner_loss(self.admin)
        connection.refresh_from_db()
        self.assertIsNone(connection.outbound_authorizer_id)
        self.assertFalse(connection.mmr_pull_enabled)
        self.assertEqual(connection.last_error_code, "authority_lost")

    def test_role_loss_does_not_scrub_other_org_authority(self) -> None:
        self.other_org.admins.add(self.admin)
        other = OrgApiConnection.objects.create(
            organization=self.other_org,
            name="Other",
            outbound_authorizer=self.admin,
            mmr_pull_enabled=True,
        )
        connection = OrgApiConnection.objects.create(
            organization=self.org,
            name="Lost",
            outbound_authorizer=self.admin,
            mmr_pull_enabled=True,
        )
        self.org.admins.remove(self.admin)
        with self.assertRaises(ConnectionAuthorityLost) as lost:
            assert_connection_authority(
                connection, direction="mmr_pull", testing=True, requester=self.admin2
            )
        lost.exception.cleanup()
        connection.refresh_from_db()
        self.assertIsNone(connection.outbound_authorizer_id)
        other.refresh_from_db()
        self.assertEqual(other.outbound_authorizer_id, self.admin.pk)
        self.assertTrue(other.mmr_pull_enabled)

    @override_settings(ORG_API_CREDENTIAL_KEYS=json.dumps([OLD_KEY]))
    def test_auth_mode_switch_requires_new_credential_and_never_retains_authorizer(
        self,
    ) -> None:
        connection = OrgApiConnection.objects.create(
            organization=self.org,
            name="No auth",
            outbound_base_url="https://ratings.example",
            outbound_authorizer=self.admin,
            mmr_pull_enabled=True,
        )
        with self.assertRaises(ConnectionConfigError):
            apply_config_patch(
                connection,
                actor=self.admin2,
                patch={"outbound_auth": "bearer"},
                expected_version=1,
            )
        connection = apply_config_patch(
            connection,
            actor=self.admin2,
            patch={
                "outbound_auth": "bearer",
                "outbound_credential": "synthetic-secret",
            },
            expected_version=1,
        )
        self.assertIsNone(connection.outbound_authorizer_id)
        self.assertEqual(connection.outbound_credential_owner_id, self.admin2.pk)
        connection = apply_config_patch(
            connection,
            actor=self.admin,
            patch={"outbound_auth": "none"},
            expected_version=2,
        )
        self.assertEqual(connection.outbound_authorizer_id, self.admin.pk)
        self.assertIsNone(connection.outbound_credential_owner_id)
        self.assertEqual(connection.outbound_credential_ciphertext, "")

    def test_claim_repoint_and_auth_none_merge_leave_no_live_authority(self) -> None:
        for mode in ("claim", "discord"):
            with self.subTest(mode=mode):
                owner = CustomUser.objects.create_user(username=f"dropped-{mode}")
                keeper = CustomUser.objects.create_user(username=f"kept-{mode}")
                self.org.admins.add(owner, keeper)
                issued = issue_token(self.org, owner, "Dropped")
                connection = issued.token.connection
                OrgApiConnection.objects.filter(pk=connection.pk).update(
                    outbound_authorizer=owner, mmr_pull_enabled=True
                )
                if mode == "claim":
                    ClaimRequestViewSet()._merge_profiles(keeper, owner, actor=SYSTEM)
                else:
                    merge_discord_accounts(keeper, owner)
                connection.refresh_from_db()
                self.assertIsNone(connection.outbound_authorizer_id)
                self.assertFalse(connection.mmr_pull_enabled)
                self.assertEqual(
                    self.bearer(issued.raw).get(self.sync_url()).status_code, 401
                )

    def test_api_delete_and_admin_bulk_delete_scrub_outbound(self) -> None:
        for mode in ("api", "admin_bulk"):
            with self.subTest(mode=mode):
                owner = CustomUser.objects.create_user(username=f"delete-{mode}")
                self.org.admins.add(owner)
                connection = OrgApiConnection.objects.create(
                    organization=self.org,
                    name="Delete",
                    outbound_authorizer=owner,
                    mmr_pull_enabled=True,
                )
                if mode == "api":
                    self.client.force_authenticate(self.site_admin)
                    response = self.client.delete(f"/api/users/{owner.pk}/")
                    self.assertEqual(response.status_code, 204, response.data)
                else:
                    request = RequestFactory().delete("/admin/")
                    request.user = self.site_admin
                    admin.site._registry[CustomUser].delete_queryset(
                        request, CustomUser.objects.filter(pk=owner.pk)
                    )
                connection.refresh_from_db()
                self.assertFalse(connection.mmr_pull_enabled)
                self.assertIsNone(connection.outbound_authorizer_id)
                self.assertTrue(
                    OrgLog.objects.filter(
                        action="api_connection_owner_lost",
                        details__connection_id=connection.pk,
                    ).exists()
                )

    def test_owner_loss_revokes_nullable_legacy_credentials_before_repoint(
        self,
    ) -> None:
        issued = issue_token(self.org, self.admin, "Nullable legacy")
        OrgApiToken.objects.filter(pk=issued.token.pk).update(connection=None)
        handle_credential_owner_loss(self.admin)
        OrgApiToken.objects.filter(pk=issued.token.pk).update(user=self.admin2)
        self.assertEqual(self.bearer(issued.raw).get(self.sync_url()).status_code, 401)

    def test_inbound_lifecycle_does_not_fence_independent_outbound_work(self) -> None:
        for action in ("rotate", "revoke", "owner_loss"):
            with self.subTest(action=action):
                issued = issue_token(self.org, self.admin, action)
                connection = issued.token.connection
                OrgApiConnection.objects.filter(pk=connection.pk).update(
                    outbound_authorizer=self.admin2, mmr_pull_enabled=True
                )
                run = OrgApiSyncRun.objects.create(
                    organization=self.org,
                    connection=connection,
                    kind="mmr_pull",
                    config_version=connection.config_version,
                )
                if action == "rotate":
                    issue_connection_key(connection, actor=self.admin2, rotate=True)
                elif action == "revoke":
                    self.client.force_authenticate(self.admin2)
                    response = self.client.post(
                        f"/api/organizations/{self.org.pk}/api-connections/{connection.pk}/revoke-key/",
                        {},
                        format="json",
                    )
                    self.assertEqual(response.status_code, 200, response.data)
                else:
                    handle_credential_owner_loss(self.admin)
                connection.refresh_from_db()
                run.refresh_from_db()
                self.assertEqual(run.state, "queued")
                self.assertEqual(connection.config_version, run.config_version)
                self.assertEqual(connection.outbound_authorizer_id, self.admin2.pk)
                self.assertTrue(connection.mmr_pull_enabled)

    def test_repeated_owner_loss_is_idempotent(self) -> None:
        issued = issue_token(self.org, self.admin, "Key")
        handle_credential_owner_loss(self.admin)
        count = OrgLog.objects.filter(action="api_connection_owner_lost").count()
        handle_credential_owner_loss(self.admin)
        self.assertEqual(
            OrgLog.objects.filter(action="api_connection_owner_lost").count(), count
        )
        issued.token.refresh_from_db()
        self.assertIsNotNone(issued.token.revoked_at)

    def test_owner_loss_without_api_state_uses_one_query_no_savepoint(self) -> None:
        with self.assertNumQueries(1):
            handle_credential_owner_loss(self.member)

    def test_auth_none_origin_change_reauthorizes_acting_admin(self) -> None:
        connection = OrgApiConnection.objects.create(
            organization=self.org,
            name="No auth",
            outbound_base_url="https://old.example",
            outbound_authorizer=self.admin,
            mmr_pull_enabled=True,
        )
        current = apply_config_patch(
            connection,
            actor=self.admin2,
            patch={"outbound_base_url": "https://new.example"},
            expected_version=1,
        )
        self.assertEqual(current.outbound_authorizer_id, self.admin2.pk)

    def test_authority_loss_is_typed_and_cleanup_survives_caller_rollback(self) -> None:
        current = OrgApiConnection.objects.create(
            organization=self.org,
            name="Lost",
            outbound_authorizer=self.admin,
            mmr_pull_enabled=True,
        )
        self.org.admins.remove(self.admin)
        try:
            with transaction.atomic():
                assert_connection_authority(
                    current,
                    direction="mmr_pull",
                    testing=True,
                    requester=self.admin2,
                )
        except ConnectionAuthorityLost as exc:
            current.refresh_from_db()
            self.assertEqual(current.outbound_authorizer_id, self.admin.pk)
            self.assertFalse(
                OrgLog.objects.filter(action="api_connection_owner_lost").exists()
            )
            self.assertEqual(exc.principal_id, self.admin.pk)
            self.assertEqual(exc.organization_id, self.org.pk)
            self.assertEqual(exc.connection_id, current.pk)
            exc.cleanup()
        else:
            self.fail("Expected authority loss")
        current.refresh_from_db()
        self.assertIsNone(current.outbound_authorizer_id)
        self.assertFalse(current.mmr_pull_enabled)
        self.assertTrue(
            OrgLog.objects.filter(
                action="api_connection_owner_lost",
                details__connection_id=current.pk,
            ).exists()
        )

    def test_lookup_token_eagerly_loads_connection(self) -> None:
        issued = issue_token(self.org, self.admin, "Lookup")
        with self.assertNumQueries(1):
            token = lookup_token(issued.raw)
            self.assertEqual(token.connection.pk, issued.token.connection_id)

    def test_lifecycle_logs_fixed_reason_and_connection_without_secrets(self) -> None:
        current = OrgApiConnection.objects.create(
            organization=self.org,
            name="Logged",
            inbound_enabled=True,
            operations=["mmr:read"],
        )
        with capture_logs() as logs, self.captureOnCommitCallbacks(execute=True):
            token, raw = issue_connection_key(current, actor=self.admin, rotate=False)
            handle_credential_owner_loss(self.admin)
        events = [row for row in logs if row.get("subsystem") == "api_connections"]
        self.assertEqual(
            {row["reason"] for row in events},
            {
                "issue_connection_key",
                "api_connection_owner_lost",
            },
        )
        self.assertTrue(
            all(
                row["system"] == "org" and row["connection_id"] == current.pk
                for row in events
            )
        )
        self.assertNotIn(raw, json.dumps(events))
        self.assertNotIn(token.secret_hash, json.dumps(events))

    def test_multi_credential_issue_requires_exact_grant_confirmation(self) -> None:
        issued = issue_token(self.org, self.admin, "Legacy")
        current = issued.token.connection
        OrgApiConnection.objects.filter(pk=current.pk).update(
            legacy_multi_credential=True
        )
        current.refresh_from_db()
        with self.assertRaises(ConnectionConflict) as ctx:
            issue_connection_key(current, actor=self.admin2, rotate=True)
        self.assertEqual(ctx.exception.detail["code"], "grant_confirmation_required")
        self.assertEqual(ctx.exception.detail["operations"], ["mmr:read", "mmr:write"])
        issued.token.refresh_from_db()
        self.assertIsNone(issued.token.revoked_at)
