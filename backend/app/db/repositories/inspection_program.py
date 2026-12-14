"""Repositorio de programas de inspección."""

from __future__ import annotations

from typing import Optional

from sqlalchemy import select, update

from app.db.models import InspectionProgram
from app.db.repositories.base import Repository


class InspectionProgramRepository(Repository[InspectionProgram]):
    model = InspectionProgram

    def get_by_name(self, name: str) -> Optional[InspectionProgram]:
        return self.session.scalar(select(InspectionProgram).where(InspectionProgram.name == name))

    def get_active(self) -> Optional[InspectionProgram]:
        return self.session.scalar(
            select(InspectionProgram).where(InspectionProgram.is_active.is_(True))
        )

    def list_by_name(self) -> list[InspectionProgram]:
        return list(self.session.scalars(select(InspectionProgram).order_by(InspectionProgram.name)))

    def deactivate_all(self) -> None:
        """Desactiva todos (antes de activar uno, por el índice de un solo activo)."""
        self.session.execute(
            update(InspectionProgram)
            .where(InspectionProgram.is_active.is_(True))
            .values(is_active=False)
            .execution_options(synchronize_session="fetch")
        )
        self.session.flush()
