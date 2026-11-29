from copy import deepcopy
from sqlalchemy.pool import StaticPool
from sqlmodel import SQLModel, Session, create_engine, select

from backend.core.attendance import workbook_registry
from backend.core.attendance.independent_engine_adapter import ensure_attendance_engine_importable
from backend.core.notes.sheet_access import _resolve_sheet_resource_access
from backend.models import WorkbookDocument, SheetDocument, ResourceAccessGrant, ResourceIdentity

ensure_attendance_engine_importable()
from xlsln.kq5034.engine import client, monthly_courses, zen_courses


def test_monthly_registry_recovers_conflicts_inherits_access_and_retries(monkeypatch):
    engine=create_engine("sqlite://",connect_args={"check_same_thread":False},poolclass=StaticPool)
    SQLModel.metadata.create_all(engine)
    monkeypatch.setattr(workbook_registry,"engine",engine)
    with Session(engine) as session:
        session.add(WorkbookDocument(id="23",numeric_id=23,title="第50届觉观"))
        session.add(ResourceIdentity(id=26,resource_type="note",legacy_pk="unrelated"))
        session.add(ResourceIdentity(id=100,resource_type="note",legacy_pk="another-note"))
        session.add(ResourceAccessGrant(resource_type="workbook",resource_id="23",subject_key="anonymous",subject_type="anonymous",role="viewer"))
        session.add(ResourceAccessGrant(resource_type="sheet",resource_id="90",subject_key="anonymous",subject_type="anonymous",role="editor"))
        session.commit()
    sheet={"id":100,"legacy_id":"course-sheet","title":"考勤表","scope":"notes","engine":"handsontable",
           "owner_type":"course_workbook","owner_key":"20261001-jueguan-51","sheet_key":"attendance"}
    def bundle(wid):
        if wid==23:return {"sheets":[{"id":90,"sheet_key":"attendance"}]}
        return {"id":26,"title":"第51届觉观","legacy_id":"course-workbook","sheets":[deepcopy(sheet)]}
    monkeypatch.setattr(client,"LocalAttendanceSheetClient",lambda:type("Client",(),{"get_workbook_document":staticmethod(bundle)})())
    monkeypatch.setattr(monthly_courses,"list_monthly_course_manifests",lambda:[{"courses":[{"workbook_id":26,"source_workbook_id":23}]}])
    monkeypatch.setattr(zen_courses,"list_zen_course_manifests",lambda:[])
    remaps=[]
    def assign(**kwargs):
        remaps.append(kwargs)
        sheet["id"]=kwargs["sheet_routes"][100]
    monkeypatch.setattr(monthly_courses,"assign_monthly_sheet_routes",assign)
    assert workbook_registry.reconcile_monthly_course_registry()==[26]
    assert sheet["id"]!=100 and len(remaps)==1
    assert workbook_registry.reconcile_monthly_course_registry()==[]
    with Session(engine) as session:
        created=session.exec(select(SheetDocument)).one()
        assert created.document_json=={}
        assert created.numeric_id==sheet["id"]
        assert session.get(ResourceIdentity,100).legacy_pk=="another-note"
        assert {(g.resource_type,g.resource_id,g.role) for g in session.exec(select(ResourceAccessGrant)).all()}=={
            ("workbook","23","viewer"),("sheet","90","editor"),("sheet",str(sheet["id"]),"viewer")}


def test_zen_course_registry_grants_guest_only_on_attendance_and_repairs_missing_grant(monkeypatch):
    engine=create_engine("sqlite://",connect_args={"check_same_thread":False},poolclass=StaticPool)
    SQLModel.metadata.create_all(engine)
    monkeypatch.setattr(workbook_registry,"engine",engine)
    with Session(engine) as session:
        session.add(WorkbookDocument(id="40",numeric_id=40,title="20260607禅宗11期1阶"))
        session.add(ResourceAccessGrant(resource_type="workbook",resource_id="40",subject_key="anonymous",subject_type="anonymous",role="viewer"))
        session.add(ResourceAccessGrant(resource_type="sheet",resource_id="400",subject_key="anonymous",subject_type="anonymous",role="editor"))
        session.add(ResourceAccessGrant(resource_type="sheet",resource_id="401",subject_key="anonymous",subject_type="anonymous",role="viewer"))
        session.add(ResourceAccessGrant(resource_type="sheet",resource_id="401",subject_key="user:42",subject_type="user",subject_user_id=42,role="editor"))
        session.commit()
    sheet={"id":2**40+7,"title":"考勤表","scope":"notes","engine":"handsontable",
           "owner_type":"course_workbook","owner_key":"20261101-zen-abc","sheet_key":"attendance"}
    registration = {**sheet, "id": 2**40+8, "title": "报名表", "sheet_key": "registration"}
    def bundle(wid):
        if wid==40:return {"sheets":[{"id":400,"sheet_key":"attendance"},{"id":401,"sheet_key":"registration"}]}
        return {"id":wid,"title":"20261101禅宗12期2阶","sheets":[sheet, registration]}
    monkeypatch.setattr(client,"LocalAttendanceSheetClient",lambda:type("Client",(),{"get_workbook_document":staticmethod(bundle)})())
    monkeypatch.setattr(monthly_courses,"list_monthly_course_manifests",lambda:[])
    monkeypatch.setattr(zen_courses,"list_zen_course_manifests",lambda:[{"courses":[{"workbook_id":2**40+3,"source_workbook_id":40}]}])
    assert workbook_registry.reconcile_monthly_course_registry()==[2**40+3]
    with Session(engine) as session:
        public_grant = session.exec(select(ResourceAccessGrant).where(
            ResourceAccessGrant.resource_type == "sheet",
            ResourceAccessGrant.resource_id == str(sheet["id"]),
        )).one()
        assert public_grant.role == "viewer"
        session.delete(public_grant)
        session.commit()

    assert workbook_registry.reconcile_monthly_course_registry()==[]
    assert workbook_registry.reconcile_monthly_course_registry()==[]
    with Session(engine) as session:
        workbook = session.exec(select(WorkbookDocument).where(WorkbookDocument.numeric_id==2**40+3)).one()
        assert workbook.title=="20261101禅宗12期2阶"
        documents = {doc.sheet_key: doc for doc in session.exec(select(SheetDocument)).all()}
        assert all(doc.document_json == {} for doc in documents.values())
        guest_access = _resolve_sheet_resource_access(session, documents["attendance"], None, workbook=workbook)
        assert guest_access.role == "viewer"
        assert not guest_access.capabilities.can_edit_data
        assert not _resolve_sheet_resource_access(session, documents["registration"], None, workbook=workbook).capabilities.can_read
        assert {(g.resource_type,g.resource_id,g.subject_key) for g in session.exec(select(ResourceAccessGrant)).all()}=={
            ("workbook","40","anonymous"),("sheet","400","anonymous"),("sheet","401","anonymous"),
            ("sheet","401","user:42"),("sheet",str(registration["id"]),"user:42"),
            ("sheet",str(sheet["id"]),"anonymous")}
