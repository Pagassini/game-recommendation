"""Namespaces: catálogo administrado pela plataforma; projeto/ambiente/camada no schema."""

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Names:
    catalog: str = "workspace"
    project: str = "game_recommendation"
    environment: str = "dev"

    def __post_init__(self):
        for value in (self.catalog, self.project, self.environment):
            if not re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_]*", value):
                raise ValueError("Identificador SQL inválido")

    def schema(self, layer):
        if layer not in {"bronze", "silver", "features", "ml", "serving"}:
            raise ValueError("Camada inválida")
        return f"{self.catalog}.{self.project}_{self.environment}_{layer}"

    def table(self, layer, entity):
        if not re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_]*", entity):
            raise ValueError("Entidade SQL inválida")
        return f"{self.schema(layer)}.{entity}"

    @property
    def volume(self):
        return f"/Volumes/{self.catalog}/{self.project}_{self.environment}_ml/artifacts"
