"""Role checks that do not import the database or the album workflow."""
from fastapi import HTTPException, status


def assert_role(user, *allowed: str):
    role = getattr(user, "role", None)
    if role not in allowed:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Requires one of: {allowed}",
        )
    return user
