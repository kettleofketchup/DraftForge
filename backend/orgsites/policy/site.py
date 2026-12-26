from orgsites.policy.rules import Neutral, RoutePolicies

POLICY: RoutePolicies = {
    "api/site/": {"GET": Neutral("describes the site itself")},
}
