from typing import Any

from pydantic import BaseModel, Field


class Detection(BaseModel):
    class_id: int
    class_name: str
    confidence: float
    # El backend entrega la caja como [x1, y1, x2, y2] en píxeles del frame
    # completo (ver inference_service.localize + image_service.map_bbox).
    bbox: list[float]


class LocalizationResponse(BaseModel):
    task: str = "localization"
    model_id: str
    image_width: int
    image_height: int
    roi: list[int] | None = None
    roi_points: list[int] | None = None
    detections: list[Detection]
    latency_ms: float = 0.0


class ClassificationItem(BaseModel):
    class_id: int
    class_name: str
    confidence: float


class ClassificationResponse(BaseModel):
    task: str = "classification"
    model_id: str
    roi: list[int] | None = None
    roi_points: list[int] | None = None
    predictions: list[ClassificationItem]
    latency_ms: float = 0.0


class OCRItem(BaseModel):
    text: str
    confidence: float
    polygon: list[list[float]]


class OCRResponse(BaseModel):
    task: str = "ocr"
    model_id: str
    roi: list[int] | None = None
    roi_points: list[int] | None = None
    results: list[OCRItem]
    latency_ms: float = 0.0


class AnomalyRegion(BaseModel):
    score: float
    area: int
    bbox: list[float]


class AnomalyResponse(BaseModel):
    task: str = "anomaly"
    model_id: str
    roi: list[int] | None = None
    roi_points: list[int] | None = None
    anomaly_score: float
    regions: list[AnomalyRegion]
    latency_ms: float = 0.0


class ModelInfo(BaseModel):
    id: str
    task: str
    backend: str
    default: bool = False
    enabled: bool = True
    available: bool
    loaded: bool
    config: dict[str, Any] = Field(default_factory=dict)
