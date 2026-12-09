def hierarchy_ok(
    bot_top_position: int,
    bot_top_id: str | None,
    role_position: int,
    role_id: str,
    is_owner: bool,
) -> bool:
    if is_owner:
        return True
    if bot_top_id is None or bot_top_id == role_id:
        return False
    if bot_top_position != role_position:
        return bot_top_position > role_position
    return int(bot_top_id) < int(role_id)
