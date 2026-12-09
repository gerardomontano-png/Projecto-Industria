import type { ID, Timestamp } from './CommonTypes';
import type { Camera } from './CameraTypes';
import type { LocalizationDetection } from './InferenceTypes';

/* * Exporta la información de un frame capturado por una cámara industrial */
export type FrameEncoding = "jpeg" | "png" | "bmp" | "webp" | "raw";
export type FrameData = ArrayBuffer | Blob | string;


export interface Frame {
    readonly id: ID;
    readonly cameraId: Camera["id"];
    readonly capturedAt: Timestamp;
    readonly sequence: number;
    encoding: FrameEncoding;
    width: number;
    height: number;
    data: FrameData;
}

/**
 * Metadata JSON que el backend adjunta a cada frame del WebSocket
 * (/ws/stream y /ws/inference-stream), tal como llega por la red.
 * Protocolo: [4 bytes uint32 BE = longitud JSON][JSON UTF-8][JPEG]
 * Fuente: encode_ws_message() en backend/app/services/camera_service.py
 */
export interface RawFrameMetadata {
    connected?: boolean;
    camera_id?: string;
    fps?: number;
    /** Unix epoch en SEGUNDOS (time.time() de Python) */
    timestamp?: number;
    /**
     * OPCIONAL (el backend aún no lo manda): tamaño de la imagen en la que están
     * expresadas las bbox, si no son píxeles del frame enviado.
     */
    image_width?: number;
    image_height?: number;
    detections?: Array<{
        class_id?: number;
        class_name?: string;
        confidence?: number;
        bbox?: { x1: number; y1: number; x2: number; y2: number };
    }>;
    /**
     * Si el backend infirió sobre ESTE frame (stream_runner.py). Con `infer_every_n_frames`
     * la mayoría llegan como 'skipped' con detections = [], lo que NO significa "sin objetos".
     */
    detections_status?: string;
    /** /ws/similarity-stream: comparación de la ROI contra el producto modelo (solo frames inferidos) */
    similarity?: RawSimilarityReading;
}

/** `similarity` tal como llega por la red (backend/app/api/routers/similarity.py) */
export interface RawSimilarityReading {
    program_id?: string;
    program_name?: string;
    similarity_percent?: number;
    passed?: boolean;
    threshold_percent?: number;
    calibrated?: boolean;
    roi?: [number, number, number, number] | null;
    present?: boolean;
    products_counted?: number;
    last_product?: {
        index?: number;
        similarity_percent?: number;
        passed?: boolean;
        finished_at?: number;
    } | null;
}

/** Resultado de un producto que terminó de pasar frente a la cámara */
export interface ProductPassResult {
    readonly index: number;
    readonly similarityPercent: number;
    readonly passed: boolean;
    /** Momento en ms (compatible con Date) */
    readonly finishedAt: Timestamp;
}

/** Similitud de la ROI contra el producto modelo, lista para React */
export interface SimilarityReading {
    readonly programId: string;
    readonly programName: string;
    readonly similarityPercent: number;
    readonly passed: boolean;
    readonly thresholdPercent: number;
    readonly calibrated: boolean;
    /** Zona comparada, en píxeles del frame: [x1, y1, x2, y2]; null = frame completo */
    readonly roi: readonly [number, number, number, number] | null;
    /** Hay un producto pasando en este momento */
    readonly present: boolean;
    readonly productsCounted: number;
    readonly lastProduct: ProductPassResult | null;
}

/**
 * Estado de las detecciones de un frame, según `detections_status` del backend:
 * - ok: se infirió sobre este frame
 * - skipped / busy / timeout: no se infirió (lista vacía que no significa "sin objetos")
 * - roi_out_of_frame / disabled: no hay detecciones válidas que mostrar
 * - null: el backend no mandó el campo (se trata como 'ok')
 */
export type DetectionsStatus =
    | 'ok'
    | 'skipped'
    | 'busy'
    | 'timeout'
    | 'roi_out_of_frame'
    | 'disabled'
    | 'unknown';

/** Detecciones de una misma clase dentro de un frame */
export interface DetectionClassGroup {
    classId: number;
    className: string;
    /** Detecciones de esta clase, ordenadas por confianza descendente */
    detections: LocalizationDetection[];
    maxConfidence: number;
}

/** Metadata de UN frame ya parseada, lista para usarse en React */
export interface FrameMetadata {
    /** Contador local de frames recibidos en la conexión actual */
    readonly sequence: number;
    readonly cameraId: Camera["id"];
    readonly fps: number;
    /** Momento de captura en ms (compatible con Date) */
    readonly capturedAt: Timestamp;
    /** Todas las detecciones del frame (bbox en píxeles del frame original) */
    readonly detections: LocalizationDetection[];
    /** Las mismas detecciones agrupadas por clase */
    readonly byClass: DetectionClassGroup[];
    /** Espacio de coordenadas de las bbox; null = píxeles del frame (caso actual) */
    readonly sourceSize: { width: number; height: number } | null;
    /** `detections_status` del backend para este frame; null si no lo mandó */
    readonly detectionsStatus: DetectionsStatus | null;
    /**
     * Frame (sequence) sobre el que se calcularon `detections`. Igual a `sequence` si son
     * de este frame; menor si se conservaron de la última inferencia (frames 'skipped').
     */
    readonly detectionsFromSequence: number;
    /** Similitud contra el producto modelo (solo /ws/similarity-stream); null si no aplica */
    readonly similarity?: SimilarityReading | null;
}
