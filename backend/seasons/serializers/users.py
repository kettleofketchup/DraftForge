from rest_framework import serializers

from user.serializers import TournamentUserSerializer


class UserSlimSerializer(TournamentUserSerializer):
    nickname = serializers.CharField(read_only=True, allow_null=True)
    avatar = serializers.CharField(read_only=True, allow_null=True)

    class Meta(TournamentUserSerializer.Meta):
        fields = (
            "pk",
            "username",
            "nickname",
            "avatar",
            "avatarUrl",
            "discordId",
            "discordNickname",
        )
        read_only_fields = fields
