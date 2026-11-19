"""Public user-directory queries shared by HTTP and local preparation tools.

Authentication belongs to the caller. The query exposes only active users other
than the supplied current user, using the existing public option schema.
"""
from sqlalchemy import or_
from sqlmodel import Session, select
from backend.models import User
from backend.schemas import AccountUserOption, AccountUserOptionsResponse


def list_account_user_options(*, session: Session, current_user: User,
                              q: str = "", limit: int = 30) -> AccountUserOptionsResponse:
    """Search username/nickname and return only the public option fields.

    The caller owns the session and authorization; HTTP length/range validation
    remains on its route. This read retains username/id ordering and the legacy
    exclusion of the current user. It does not commit or cache results.
    """
    query_text = q.strip()
    statement = (
        select(User)
        .where(User.is_active == True)  # noqa: E712
        .where(User.id != current_user.id)
    )
    if query_text:
        pattern = f"%{query_text}%"
        statement = statement.where(
            or_(User.username.like(pattern), User.nickname.like(pattern))
        )
    users = session.exec(
        statement.order_by(User.username.asc(), User.id.asc()).limit(limit)
    ).all()
    return AccountUserOptionsResponse(
        users=[
            AccountUserOption(
                id=user.id or 0,
                username=user.username,
                nickname=user.nickname or "",
            )
            for user in users
            if user.id is not None
        ]
    )

