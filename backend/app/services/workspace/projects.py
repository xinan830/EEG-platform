"""SQLite-backed local research projects and optional subject associations."""

from __future__ import annotations

from pathlib import Path
from uuid import uuid4

from app.core.config import DATABASE_PATH
from app.models.research_project import (
    Condition, ConditionCreateRequest, Project, ProjectCreateRequest, Session,
    SessionCreateRequest, Subject, SubjectCreateRequest, SubjectDeletionResponse, SubjectResolutionResponse,
)
from app.persistence import migrate_database
from app.persistence.clock import utc_now
from app.persistence.database import PersistenceIntegrityError
from app.persistence.repositories.project import ProjectRepository
from app.persistence.repositories.project_trash import ProjectTrashRepository
from app.services.workspace.research_subjects import edit_session_subject, resolve_subject, validate_recording_age


class ProjectConflictError(ValueError):
    """Raised for a unique project-scoped research identifier."""


class ProjectService:
    def __init__(self, database_path: Path = DATABASE_PATH):
        self.database_path = Path(database_path)
        migrate_database(self.database_path)
        self._repo = ProjectRepository(self.database_path)
        self._trash_repo = ProjectTrashRepository(self.database_path)

    def create(self, request: ProjectCreateRequest) -> Project:
        now = utc_now()
        project = Project(project_id=uuid4().hex, name=request.name.strip(), description=request.description,
                          created_at=now, updated_at=now)
        self._repo.insert_project(
            (project.project_id, project.name, project.description, project.created_at, project.updated_at)
        )
        return project

    def ensure_desktop_project(self, project_id: str, name: str, description: str = "") -> Project:
        """Resolve the stable desktop project ID without creating duplicate rows."""
        normalized_name = name.strip()
        if not normalized_name:
            raise ValueError("project name is required")
        existing = self.get(project_id)
        if existing is not None:
            return existing
        now = utc_now()
        project = Project(project_id=project_id, name=normalized_name, description=description,
                          created_at=now, updated_at=now)
        row = self._repo.ensure_project(
            (project.project_id, project.name, project.description, project.created_at, project.updated_at),
            project_id,
        )
        if row is None:
            raise RuntimeError("desktop project resolution failed")
        return Project(**row)

    def get(self, project_id: str) -> Project | None:
        row = self._repo.get_project(project_id)
        return Project(**row) if row else None

    def list(self) -> list[Project]:
        return [Project(**row) for row in self._repo.list_projects()]

    def create_subject(self, project_id: str, request: SubjectCreateRequest) -> Subject:
        self._require_project(project_id)
        subject = Subject(subject_id=uuid4().hex, project_id=project_id,
                          local_code=(request.local_code or "").strip() or None, name=request.name.strip(),
                          sex=request.sex, created_at=utc_now())
        if not subject.local_code and not subject.name:
            raise ValueError("受试者编号和姓名至少填写一项。")
        try:
            self._repo.insert_subject_row(
                subject.subject_id, project_id, subject.local_code, subject.created_at, subject.name, subject.sex,
            )
        except PersistenceIntegrityError as exc:
            raise ProjectConflictError("subject local code already exists in this project") from exc
        return subject

    def list_subjects(self, project_id: str) -> list[Subject]:
        self._require_project(project_id)
        return [Subject(**row) for row in self._repo.list_subjects(project_id)]

    def create_condition(self, project_id: str, request: ConditionCreateRequest) -> Condition:
        self._require_project(project_id)
        condition = Condition(condition_id=uuid4().hex, project_id=project_id, code=request.code.strip(), label=request.label, created_at=utc_now())
        try:
            self._repo.insert_condition(tuple(condition.model_dump().values()))
        except PersistenceIntegrityError as exc:
            raise ProjectConflictError("condition code already exists in this project") from exc
        return condition

    def resolve_project_subject(self, project_id: str, request: SubjectCreateRequest) -> SubjectResolutionResponse:
        """Resolve optional metadata through the same identity rules used by imports."""
        self._require_project(project_id)
        row = self._repo.resolve_subject_row(
            project_id,
            lambda conn: resolve_subject(conn, project_id, utc_now(), code=request.local_code, name=request.name, sex=request.sex),
        )
        return SubjectResolutionResponse(subject=Subject(**row) if row else None)

    def update_subject(self, project_id: str, subject_id: str, request: SubjectCreateRequest) -> Subject:
        """Keep identity and all recording associations stable when metadata changes."""
        code, name = (request.local_code or "").strip() or None, request.name.strip()
        if not code and not name:
            raise ValueError("受试者编号和姓名至少填写一项。")
        try:
            row = self._repo.update_subject(
                project_id, subject_id, code, name,
                update_sex="sex" in request.model_fields_set, sex=request.sex,
            )
        except PersistenceIntegrityError as exc:
            raise ProjectConflictError("subject local code already exists in this project") from exc
        if row is None:
            raise KeyError("subject not found")
        return Subject(**row)

    def delete_subject(self, project_id: str, subject_id: str) -> SubjectDeletionResponse:
        """Detach associations transactionally; recordings and samples remain untouched."""
        detached = self._repo.delete_subject(project_id, subject_id)
        if detached is None:
            raise KeyError("subject not found")
        return SubjectDeletionResponse(subject_id=subject_id, detached_sessions=detached)

    def list_conditions(self, project_id: str) -> list[Condition]:
        self._require_project(project_id)
        return [Condition(**row) for row in self._repo.list_conditions(project_id)]

    def create_session(self, project_id: str, request: SessionCreateRequest) -> Session:
        self._require_project(project_id)
        if request.subject_id is not None:
            self._require_project_value("subjects", "subject_id", request.subject_id, project_id)
        if request.condition_id:
            self._require_project_value("conditions", "condition_id", request.condition_id, project_id)
        self._require_recording(request.recording_id)
        session = Session(session_id=uuid4().hex, project_id=project_id, subject_id=request.subject_id,
                          recording_id=request.recording_id, condition_id=request.condition_id,
                          label=request.label, created_at=utc_now(), age_at_recording_years=request.age_at_recording_years)
        self._repo.create_session(
            session.session_id, project_id, session.subject_id, session.recording_id,
            session.condition_id, session.label, session.created_at, session.age_at_recording_years,
        )
        return session

    def list_sessions(self, project_id: str) -> list[Session]:
        self._require_project(project_id)
        return [Session(**row) for row in self._repo.list_sessions(project_id)]

    def project_recording_ids(self, project_id: str) -> set[str]:
        self._require_project(project_id)
        return self._repo.project_recording_ids(project_id)

    def rename_session(self, project_id: str, session_id: str, label: str, *,
                       subject_metadata: tuple[str | None, str | None] | None = None,
                       subject_binding: tuple[str | None] | None = None,
                       recording_age: tuple[int | None] | None = None) -> Session:
        """Rename a project recording without mutating its immutable source."""
        normalized = label.strip()
        if not normalized or len(normalized) > 4000:
            raise ValueError("recording name must contain 1 to 4000 characters")
        if recording_age is not None:
            validate_recording_age(recording_age[0])

        def _apply(connection, current_subject_id):
            if recording_age is not None:
                ProjectRepository.update_session_age(connection, session_id, recording_age[0])
            if subject_binding is not None:
                identity = resolve_subject(connection, project_id, utc_now(), subject_id=subject_binding[0])
                ProjectRepository.update_session_subject(connection, session_id, identity)
            if subject_metadata is not None:
                subject_id = edit_session_subject(connection, project_id, current_subject_id,
                                                  utc_now(), *subject_metadata)
                ProjectRepository.update_session_subject(connection, session_id, subject_id)

        row = self._repo.rename_session(project_id, session_id, normalized, utc_now(), _apply)
        if row is None:
            raise KeyError("recording session not found")
        return Session(**row)

    def delete_imported_recording(self, project_id: str, session_id: str) -> str:
        """Remove an imported EDF/BDF recording from a project by deleting its Session link."""
        self._require_project(project_id)
        result = self._repo.delete_imported_session(project_id, session_id, utc_now())
        if result is None:
            raise KeyError("recording session not found")
        recording_id, extension = result
        if extension.casefold() not in {".edf", ".bdf"}:
            raise ValueError("only imported EDF/BDF recordings can be deleted here")
        return recording_id

    def list_trashed_sessions(self, project_id: str) -> list[Session]:
        self._require_project(project_id)
        return [Session(**row) for row in self._trash_repo.list_trashed_sessions(project_id)]

    def trash_imported_recording(self, project_id: str, session_id: str) -> Session:
        self._require_project(project_id)
        row, ext = self._trash_repo.trash_session(project_id, session_id, utc_now())
        if ext is None:
            raise KeyError("recording session not found")
        if ext.casefold() not in {".edf", ".bdf"}:
            raise ValueError("only imported EDF/BDF recordings can be moved to trash here")
        if row is None:
            raise KeyError("recording session not found")
        return Session(**row)

    def restore_trashed_recording(self, project_id: str, session_id: str) -> Session:
        self._require_project(project_id)
        row = self._trash_repo.restore_session(project_id, session_id, utc_now())
        if row is None:
            raise KeyError("trashed recording session not found")
        return Session(**row)

    def purge_trashed_recording(self, project_id: str, session_id: str) -> str:
        self._require_project(project_id)
        result = self._trash_repo.purge_trashed_session(project_id, session_id, utc_now())
        if result is None:
            raise KeyError("trashed recording session not found")
        recording_id, ext = result
        if ext.casefold() not in {".edf", ".bdf"}:
            raise ValueError("only imported EDF/BDF recordings can be purged here")
        return recording_id

    def empty_project_trash(self, project_id: str) -> list[str]:
        self._require_project(project_id)
        return self._trash_repo.empty_trashed_sessions(project_id, utc_now())

    def _require_project(self, project_id: str) -> None:
        if self.get(project_id) is None:
            raise KeyError("project not found")

    def _require_project_value(self, table: str, identifier: str, value: str, project_id: str) -> None:
        if not self._repo.has_project_value(table, identifier, value, project_id):
            raise KeyError(f"{identifier} is not available in project")

    def _require_recording(self, recording_id: str) -> None:
        if not self._repo.recording_exists(recording_id):
            raise KeyError("recording not found")
