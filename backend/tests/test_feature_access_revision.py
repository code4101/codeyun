from sqlalchemy import create_engine
from sqlmodel import Session

from backend.core.access import feature_access
from backend.models import AppSetting, FeatureAccessPolicy


def test_explicit_policy_save_advances_navigation_revision():
    engine = create_engine('sqlite://')
    AppSetting.__table__.create(engine)
    FeatureAccessPolicy.__table__.create(engine)

    with Session(engine) as session:
        before = feature_access.get_feature_access_revision(session)
        feature_access.save_feature_access_policy_overrides(
            session,
            subject_type=feature_access.FEATURE_ACCESS_SUBJECT_USER,
            subject_user_id=7,
            overrides={'home': 'allow'},
        )
        after = feature_access.get_feature_access_revision(session)

    assert after != before
    assert after.startswith('v1:1:')


def test_explicit_policy_removal_advances_navigation_revision():
    engine = create_engine('sqlite://')
    AppSetting.__table__.create(engine)
    FeatureAccessPolicy.__table__.create(engine)

    with Session(engine) as session:
        feature_access.save_feature_access_policy_overrides(
            session,
            subject_type=feature_access.FEATURE_ACCESS_SUBJECT_USER,
            subject_user_id=7,
            overrides={'home': 'allow'},
        )
        before_removal = feature_access.get_feature_access_revision(session)
        feature_access.save_feature_access_policy_overrides(
            session,
            subject_type=feature_access.FEATURE_ACCESS_SUBJECT_USER,
            subject_user_id=7,
            overrides={},
        )
        after_removal = feature_access.get_feature_access_revision(session)

    assert after_removal != before_removal
    assert after_removal.startswith('v1:2:')

def test_access_events_authenticate_and_send_initial_revision():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy.pool import StaticPool

    from backend.api.routes.access import access as access_api
    from backend.core.access.auth import create_user_access_token
    from backend.models import User

    engine = create_engine(
        'sqlite://',
        connect_args={'check_same_thread': False},
        poolclass=StaticPool,
    )
    AppSetting.__table__.create(engine)
    User.__table__.create(engine)
    with Session(engine) as session:
        user = User(
            username='member',
            hashed_password='unused',
            is_active=True,
            is_superuser=False,
        )
        session.add(user)
        session.commit()
        session.refresh(user)
        token = create_user_access_token(user)

    app = FastAPI()
    app.include_router(access_api.router, prefix='/access')

    def override_get_session():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[access_api.get_session] = override_get_session
    with TestClient(app) as client, client.websocket_connect(
        '/access/context/events', subprotocols=[token],
    ) as socket:
        message = socket.receive_json()

    assert message['type'] == 'access-context-revision'
    assert message['revision'].startswith('v1:0:')
