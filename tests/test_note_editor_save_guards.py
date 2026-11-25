from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]


def test_note_editors_send_expected_fields_and_do_not_prejudge_websocket_conflicts():
    conflict_dialog = (REPO_ROOT / "frontend/src/features/notes/components/NoteConflictDialog.tsx").read_text(encoding="utf-8")
    persistence = (REPO_ROOT / "frontend/src/features/notes/noteEditorPersistence.ts").read_text(encoding="utf-8")
    doc_page = (REPO_ROOT / "frontend/src/standard/notes/doc-view/DocumentPage.tsx").read_text(encoding="utf-8")
    doc_session = (REPO_ROOT / "frontend/src/features/notes/noteDocSession.ts").read_text(encoding="utf-8")
    detail_panel = (REPO_ROOT / "frontend/src/features/notes/components/NoteDetailPanel.vue").read_text(encoding="utf-8")

    assert "buildEditableNoteExpectedFields" in persistence
    assert "expected_fields: expectedFields" in doc_session
    assert "expected_fields: expectedFields" in detail_panel
    assert "client_instance_id: getSaveClientInstanceId()" in doc_session
    assert "docRemoteConflictActive = true\n      ElMessage" not in doc_page
    assert "文档已被其他人更新" not in doc_page
    assert "session.recovery !== recovery" in persistence
    assert "buildScopedNoteDraftStorageKey" in persistence
    assert "getSaveClientInstanceId()" in persistence
    assert "合并同时发生的编辑" in conflict_dialog
    assert "保留我的编辑" in conflict_dialog
    assert "使用服务器版本" in conflict_dialog
    assert "kind: 'conflict' as const" in doc_session
    assert "kind: 'conflict' as const" in detail_panel


def test_note_editor_draft_is_immediately_durable_and_dirty_state_is_reactive():
    auto_save = (REPO_ROOT / "frontend/src/utils/autoSave.ts").read_text(encoding="utf-8")
    vue_auto_save = (REPO_ROOT / "frontend/src/utils/useAutoSave.ts").read_text(encoding="utf-8")
    note_editor = (REPO_ROOT / "frontend/src/components/rich-text/useHtmlNoteEditor.ts").read_text(encoding="utf-8")

    mark_dirty = auto_save.split("const markDirty =", 1)[1].split("const flush =", 1)[0]
    dirty_computed = vue_auto_save.split("hasUnsavedChanges: computed(", 1)[1]
    publish = note_editor.split("function publish", 1)[1].split("useLayoutEffect", 1)[0]

    assert "persistDraft(latestSnapshot);" in mark_dirty
    assert "scheduleDraftPersist(Math.min(delayMs, 600))" not in mark_dirty
    assert "void saveStatus.value;" in dirty_computed
    assert "html === lastHtml.current" in publish
    assert "current.current.onChange?.(html)" in publish
    assert "editor.setHtml(html); lastHtml.current = editor.getHtml()" in note_editor


def test_note_editor_network_failures_are_quiet_and_back_off_without_duplicate_hide_saves():
    auto_save = (REPO_ROOT / "frontend/src/utils/autoSave.ts").read_text(encoding="utf-8")
    persistence = (REPO_ROOT / "frontend/src/features/notes/noteEditorPersistence.ts").read_text(encoding="utf-8")
    detail_panel = (REPO_ROOT / "frontend/src/features/notes/components/NoteDetailPanel.vue").read_text(encoding="utf-8")

    handle_page_hide = auto_save.split("const handlePageHide =", 1)[1].split("const handleVisibilityChange =", 1)[0]

    assert "2 ** retryAttempt" in auto_save
    assert "maxRetryDelayMs: 30000" in persistence
    assert "if (retryAttempt === 0) options.onError?.(error);" in auto_save
    assert "dispatchKeepalive()" in handle_page_hide
    assert "keepaliveVersion === changeVersion" in auto_save
    assert "if (options.saveOnPageHide) dispatchKeepalive();" in auto_save
    assert "{ silent: true, throwOnError: true }" in detail_panel
    assert "{ force: true, silent: true }" in detail_panel
