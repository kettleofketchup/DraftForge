# Steam ID and Proof Requirements

Events can require a registered Steam ID, and staff-validated proof of each skill
metric they gate on. The settings live on events, series and organization defaults,
and all are off by default. Changing one event leaves its series and the series' other
events as they are.

## Settings

They are in the **Steam ID and proof** group of the **Eligibility** tab, in the event,
series and new-event defaults forms (see [Event Eligibility](eligibility.md)).

| Field | Default | Meaning |
|---|---|---|
| `require_steam_id` | off | The existing **Require Friend ID** rule, for any event |
| `require_steam_id_for_steam_games` | off | Require a Steam ID on Dota 2 and Deadlock events |
| `require_steam_id_when_skill_gated` | off | Require a Steam ID when the event is skill-gated (Dota only) |
| `require_validated_proof` | off | Each gated metric needs current staff-validated proof (Dota only) |
| `proof_max_age_days` | 30 | Days a validation stays current, 1 to 365 |

A registered Steam ID is the member's stored Friend ID or Steam login. When any Steam
rule applies, the web and Discord signup forms ask for a Friend ID, and the Friend ID
checks run as they do for **Require Friend ID**. The event payload's read-only
`steam_id_required` says whether any rule applies.

## Gated metrics

An event is skill-gated when it gates on at least one metric:

| Metric | Gated when | Proof |
|---|---|---|
| `mmr` | a minimum MMR, or **Require verified MMR** | staff MMR verification (approving with an MMR, or the proof endpoint) |
| `rank_medal` | **Require MMR screenshot**, or any rank type turned off | staff validated the rank medal screenshot |
| `battlecup_tier` | **Require battle cup screenshot**, or any rank type turned off | staff validated the battle cup screenshot |

Only the metrics matching the member's declared rank are checked: active players need
`mmr` and `rank_medal`, previously ranked players `rank_medal`, and never-ranked
players `battlecup_tier`. Without a declared rank, only `mmr` is checked.

## Reasons

| Reason | Rule | Severity | First fix |
|---|---|---|---|
| `steam_id_missing` | `require-steam-id`, `steam-dota-deadlock` or `steam-skill-gated` | `needs_approval` | `link_steam` (`/edit-profile`) |
| `proof_missing` | `proof-required` | `needs_approval` | `submit_proof` (`/profile`) |
| `proof_stale` | `proof-required` | `needs_approval` | `submit_proof` (`/profile`) |

Proof reasons name each metric in the message, and carry `params.metrics` and
`params.max_age_days`. Like other approval rules, they hold the signup for staff or refuse it, as the
event's **When a member fails a rule** setting chooses (see
[Event Eligibility](eligibility.md#the-eligibility-tab)). The help channel and host fixes
follow the first fix (see [Signup Admission](signup-admission.md#fixes)).

On the web, a missing Steam ID opens the signup form, which asks for a Friend ID
whenever `steam_id_required` is true. The form can't validate proof, so a refused
`proof_missing` or `proof_stale` opens the refusal dialog instead, with **Submit proof**
first (see [What members see](eligibility.md#what-members-see)). Staff see the proof
reasons, with each metric and the age limit, on the held signup's
[reasons](eligibility.md#what-staff-see).

## Invalidation

Changing the rank medal or its screenshot clears the rank proof validation, and
changing the battle cup tier or its screenshot clears the battle cup one, whichever
path made the change (web signup, Discord, profile edit). Saving the same values keeps
the validation. A save that does not name the proof fields never writes them, so a
member's concurrent profile save cannot undo a staff validation or invalidation.

## Validating proof

Staff open the approval dialog on a held signup. For each screenshot the member has,
the dialog shows its status with **Validate** (or **Revalidate**) and, once validated,
**Invalidate**. The signup's reasons are checked again straight away.

```http
POST /api/organizations/{org_id}/members/{user_id}/proof/
Content-Type: application/json

{"metric": "rank_medal", "valid": true, "event_id": 42, "screenshot": "https://..."}
```

- `metric` is `mmr`, `rank_medal` or `battlecup_tier`; `valid` is true to validate,
  false to clear.
- `screenshot` (optional) is the screenshot staff looked at. If the member has
  replaced it since, validating returns `409` and changes nothing. The approval dialog
  always sends it.
- Org staff may call it for any active member. Event staff, such as staff of the
  event's league, may call it with `event_id` for a member signed up to that event in
  this organization. Nobody but a site admin can validate their own proof.
- Validating `mmr` needs an org MMR above 0.
- Returns the validation time of each metric (`mmr`, `rank_medal`, `battlecup_tier`),
  or null. `400` for a bad body or nothing to validate, `403` without permission,
  `404` when the organization is missing or the user is not an active member.
- Logs `proof_validated` (`system="org"`, `subsystem="proof"`).

## For developers

- `events/eligibility_contract/requirements.py`: model-free `gated_metrics`,
  `is_skill_gated` and `steam_id_rule`, shared with the Discord modal config.
  `common.game.STEAM_GAMES` lists the Steam games.
- `events/eligibility/checks/steam.py` and `checks/proof.py`: the checks.
- `org/models_profiles.py`: the proof fields, cleared in `PlayerDotaProfile.save`.
- `org/proof.py` and `org/views_profiles.py:validate_member_proof`: the endpoint.
- Frontend: `SteamProofFields` (the Eligibility tab) and `features/proof-validation/`
  (`ProofPanel` in `MmrApprovalModal`).
