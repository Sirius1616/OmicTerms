import uuid
from collections.abc import Generator, Sequence
from typing import Annotated

from fastapi import Depends
from pydantic import EmailStr
from sqlalchemy import update
from sqlmodel import Session, col, create_engine, delete, select

from app.core.config import settings
from app.core.security import hash_password, verify_password
from app.models import (
    AnalysisArtifact,
    AnalysisRun,
    Conversation,
    DatasetMetadata,
    Document,
    Experiment,
    Explanation,
    ExtractionJob,
    Finding,
    FindingEvidence,
    ImportJob,
    Message,
    Project,
    RepositoryImport,
    Sample,
    User,
    UserCreate,
    UserPublic,
    UserUpdate,
    UserUpdateMe,
    ValidationIssue,
    ValidationRun,
)

engine = create_engine(str(settings.DATABASE_URI))


def get_session() -> Generator[Session]:
    with Session(engine) as session:
        yield session


SessionDep = Annotated[Session, Depends(get_session)]


DUMMY_HASH = "$argon2id$v=19$m=65536,t=3,p=4$MjQyZWE1MzBjYjJlZTI0Yw$YTU4NGM5ZTZmYjE2NzZlZjY0ZWY3ZGRkY2U2OWFjNjk"


def get_user_by_email(session: SessionDep, email: EmailStr) -> User | None:
    user = session.exec(select(User).where(User.email == email)).first()
    if not user:
        return None
    return user


def create_user(create_user: UserCreate, session: SessionDep) -> UserPublic:
    password_hash = hash_password(create_user.password)
    extra_data = {"hashed_password": password_hash}
    new_user = User.model_validate(create_user, update=extra_data)
    session.add(new_user)
    session.commit()
    session.refresh(new_user)
    return UserPublic.model_validate(new_user)


def update_user_me(
    session: SessionDep,
    user_in: UserUpdateMe,
    db_user: User,
) -> UserPublic:
    update_data = user_in.model_dump(exclude_unset=True)
    user_update = db_user.sqlmodel_update(update_data)
    session.add(user_update)
    session.commit()
    session.refresh(user_update)
    return UserPublic.model_validate(user_update)


def user_update(
    session: SessionDep,
    user_in: UserUpdate,
    db_user: User,
) -> UserPublic:
    update_data = user_in.model_dump(exclude_unset=True)
    extra_data: dict[str, str] = {}
    password = update_data.pop("password", None)
    if password:
        extra_data["hashed_password"] = hash_password(password)
    user_update = db_user.sqlmodel_update(update_data, update=extra_data)
    session.add(user_update)
    session.commit()
    session.refresh(user_update)
    return UserPublic.model_validate(user_update)


def delete_user(session: SessionDep, email: EmailStr) -> None:
    user = get_user_by_email(session, email)
    if not user:
        return
    session.delete(user)
    session.commit()


def authenticate(session: SessionDep, email: EmailStr, password: str) -> User | None:
    user = get_user_by_email(session, email)
    if not user:
        verify_password(password, DUMMY_HASH)
        return None
    db_hashed = user.hashed_password
    _verified, updated_password_hash = verify_password(password, db_hashed)
    if not _verified:
        return None
    if updated_password_hash:
        user.hashed_password = updated_password_hash
        session.add(user)
        session.commit()
        session.refresh(user)
    return user


def get_project_owned_by(
    session: Session, user_id: uuid.UUID, project_id: uuid.UUID
) -> Project | None:
    statement = (
        select(Project)
        .where(Project.id == project_id)
        .where(Project.user_id == user_id)
    )
    project = session.exec(statement).first()
    return project


def get_experiment_owned_by(
    session: Session, user_id: uuid.UUID, experiment_id: uuid.UUID
) -> Experiment | None:
    statement = (
        select(Experiment)
        .join(Project, col(Project.id) == Experiment.project_id)
        .where(Experiment.id == experiment_id)
        .where(Project.user_id == user_id)
    )
    experiment = session.exec(statement).first()
    return experiment


def get_sample_owned_by(
    session: Session, user_id: uuid.UUID, sample_id: uuid.UUID
) -> Sample | None:
    statement = (
        select(Sample)
        .join(Experiment, col(Experiment.id) == Sample.experiment_id)
        .join(Project, col(Project.id) == Experiment.project_id)
        .where(Sample.id == sample_id)
        .where(Project.user_id == user_id)
    )
    sample = session.exec(statement).first()
    return sample


def get_doc_owned_by(session: Session, user_id: uuid.UUID, doc: Document) -> bool:
    return get_sample_owned_by(session, user_id, doc.sample_id) is not None


def delete_documents(session: Session, document_ids: list[uuid.UUID]) -> None:
    if not document_ids:
        return
    session.exec(
        update(RepositoryImport)
        .where(col(RepositoryImport.document_id).in_(document_ids))
        .values(document_id=None)
    )
    conversation_ids = session.exec(
        select(Conversation.id).where(col(Conversation.document_id).in_(document_ids))
    ).all()
    if conversation_ids:
        session.exec(
            delete(Message).where(col(Message.conversation_id).in_(conversation_ids))
        )
        session.exec(
            delete(Conversation).where(col(Conversation.document_id).in_(document_ids))
        )
    session.exec(delete(Explanation).where(col(Explanation.document_id).in_(document_ids)))
    run_ids = session.exec(
        select(ValidationRun.id).where(col(ValidationRun.document_id).in_(document_ids))
    ).all()
    if run_ids:
        session.exec(
            delete(ValidationIssue).where(col(ValidationIssue.run_id).in_(run_ids))
        )
    session.exec(
        delete(ValidationRun).where(col(ValidationRun.document_id).in_(document_ids))
    )
    session.exec(
        delete(DatasetMetadata).where(col(DatasetMetadata.document_id).in_(document_ids))
    )
    session.exec(
        delete(ExtractionJob).where(col(ExtractionJob.document_id).in_(document_ids))
    )
    session.exec(delete(Document).where(col(Document.id).in_(document_ids)))


def delete_sample_tree(session: Session, sample: Sample) -> None:
    document_ids = [
        d.id
        for d in session.exec(
            select(Document).where(Document.sample_id == sample.id)
        ).all()
    ]
    delete_documents(session, document_ids)
    session.delete(sample)


def delete_imports(session: Session, import_ids: Sequence[uuid.UUID]) -> None:
    """Delete repository-import records together with their job rows.

    ``RepositoryImport.experiment_id``/``project_id`` are real foreign keys, so
    an experiment (or project) with imports cannot be deleted while the import
    rows still reference it — the import history lives on in the provenance
    event log, so the rows can go with the tree.
    """
    if not import_ids:
        return
    session.exec(delete(ImportJob).where(col(ImportJob.import_id).in_(import_ids)))
    session.exec(
        delete(RepositoryImport).where(col(RepositoryImport.id).in_(import_ids))
    )


def delete_experiment_tree(session: Session, experiment: Experiment) -> None:
    import_ids = session.exec(
        select(RepositoryImport.id).where(
            col(RepositoryImport.experiment_id) == experiment.id
        )
    ).all()
    delete_imports(session, import_ids)
    samples = session.exec(
        select(Sample).where(Sample.experiment_id == experiment.id)
    ).all()
    for sample in samples:
        delete_sample_tree(session, sample)
    session.delete(experiment)


def delete_project_tree(session: Session, project: Project) -> None:
    experiments = session.exec(
        select(Experiment).where(Experiment.project_id == project.id)
    ).all()
    for experiment in experiments:
        delete_experiment_tree(session, experiment)
    # Experiment-scoped imports were removed with their experiments; the rest
    # (project-level imports, experiment_id=None) are cleaned up here so the
    # RepositoryImport.project_id foreign key cannot block project deletion.
    import_ids = session.exec(
        select(RepositoryImport.id).where(col(RepositoryImport.project_id) == project.id)
    ).all()
    delete_imports(session, import_ids)
    # AnalysisRun.project_id and Finding.project_id are real foreign keys, so
    # the project's run history and findings must go with it — artifacts and
    # evidence links first, they reference the rows being removed.
    run_ids = session.exec(
        select(AnalysisRun.id).where(col(AnalysisRun.project_id) == project.id)
    ).all()
    if run_ids:
        session.exec(
            delete(AnalysisArtifact).where(col(AnalysisArtifact.run_id).in_(run_ids))
        )
    session.exec(delete(AnalysisRun).where(col(AnalysisRun.project_id) == project.id))
    finding_ids = session.exec(
        select(Finding.id).where(col(Finding.project_id) == project.id)
    ).all()
    if finding_ids:
        session.exec(
            delete(FindingEvidence).where(col(FindingEvidence.finding_id).in_(finding_ids))
        )
    session.exec(delete(Finding).where(col(Finding.project_id) == project.id))
    session.delete(project)
