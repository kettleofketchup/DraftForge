from rest_framework.throttling import UserRateThrottle


class SeasonsMemberLookupThrottle(UserRateThrottle):
    scope: str = "seasons_member_lookup"
