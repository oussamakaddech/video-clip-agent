"""Détection du visage du streamer (« face cam ») pour le format vertical.

Le visage est cherché dans les images de la vidéo (OpenCV YuNet), puis la zone
est recadrée et superposée **en bas** du format vertical — le format classique
des shorts avec le streamer en picture-in-picture.

Si aucun visage n'est trouvé, le clip est rendu normalement (sans face cam).
"""

from __future__ import annotations

import statistics
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

MODEL_PATH = Path(__file__).resolve().parent / "data" / "face_detection_yunet_2023mar.onnx"


@dataclass(frozen=True)
class FaceBox:
    """Rectangle du visage, en pixels de la source."""

    x: int
    y: int
    width: int
    height: int
    score: float = 0.0
    frame_width: int = 0      # dimensions de l'image d'origine (0 = inconnu)
    frame_height: int = 0

    def padded(self, ratio: float = 0.6) -> "FaceBox":
        """Rectangle élargi autour du visage (le visage seul est trop serré)."""
        pad_x = int(self.width * ratio)
        pad_y = int(self.height * ratio)
        return FaceBox(
            x=max(0, self.x - pad_x),
            y=max(0, self.y - pad_y),
            width=self.width + 2 * pad_x,
            height=self.height + 2 * pad_y,
            score=self.score,
            frame_width=self.frame_width,
            frame_height=self.frame_height,
        )

    def square(self) -> "FaceBox":
        """Boîte carrée (pour un affichage rond)."""
        side = max(self.width, self.height)
        cx = self.x + self.width / 2
        cy = self.y + self.height / 2
        return FaceBox(
            x=int(max(0, cx - side / 2)),
            y=int(max(0, cy - side / 2)),
            width=int(side),
            height=int(side),
            score=self.score,
            frame_width=self.frame_width,
            frame_height=self.frame_height,
        )

    def clamped(self, frame_width: int, frame_height: int) -> "FaceBox":
        """Ramène la boîte à l'intérieur de l'image (un crop hors cadre échoue)."""
        frame_width = frame_width or self.frame_width
        frame_height = frame_height or self.frame_height
        if frame_width <= 0 or frame_height <= 0:
            return self
        width = max(8, min(self.width, frame_width))
        height = max(8, min(self.height, frame_height))
        x = max(0, min(self.x, frame_width - width))
        y = max(0, min(self.y, frame_height - height))
        return FaceBox(
            x=x, y=y, width=width, height=height, score=self.score,
            frame_width=frame_width, frame_height=frame_height,
        )

    def camera_region(
        self,
        ratio: float = 1.2,
        *,
        aspect: float | None = None,
        panel: "FaceBox | None" = None,
    ) -> "FaceBox":
        """Région « caméra » élargie autour du visage (tête + épaules).

        C'est la zone recadrée pour le layout « caméra plein cadre en bas » :
        le visage seul est trop serré pour un rendu naturel. Si ``aspect``
        (largeur/hauteur cible, ex. 1.70 pour le bandeau 1/3 bas) est fourni,
        la largeur est élargie pour éviter un zoom vertical excessif. Si
        ``panel`` est fourni (boîte de la webcam incrustée), le recadrage reste
        strictement à l'intérieur de ce panneau.
        """
        width = int(self.width * (1 + 2 * ratio))
        height = int(self.height * (1 + 2 * ratio))
        if aspect and aspect > 0:
            width = max(width, int(height * aspect))
        cx = self.x + self.width / 2
        cy = self.y + self.height / 2
        region = FaceBox(
            x=int(max(0, cx - width / 2)),
            y=int(max(0, cy - height / 2)),
            width=width,
            height=height,
            score=self.score,
            frame_width=self.frame_width,
            frame_height=self.frame_height,
        )
        if panel is not None:
            return region.clamp_to_panel(panel)
        return region.clamped(self.frame_width, self.frame_height)

    def clamp_to_panel(self, panel: "FaceBox") -> "FaceBox":
        """Contraint la boîte à l'intérieur d'un panneau webcam sans le déborder."""
        px1, py1 = panel.x, panel.y
        px2, py2 = panel.x + panel.width, panel.y + panel.height
        width = max(8, min(self.width, panel.width))
        height = max(8, min(self.height, panel.height))
        x = max(px1, min(self.x, px2 - width))
        y = max(py1, min(self.y, py2 - height))
        return FaceBox(
            x=x,
            y=y,
            width=width,
            height=height,
            score=self.score,
            frame_width=panel.frame_width or self.frame_width,
            frame_height=panel.frame_height or self.frame_height,
        )

    def to_dict(self) -> dict:
        return {"x": self.x, "y": self.y, "width": self.width, "height": self.height, "score": round(self.score, 3)}


def _detector():
    import cv2

    if not MODEL_PATH.exists():
        raise FileNotFoundError(
            f"Modèle de détection absent : {MODEL_PATH}. "
            "Télécharger face_detection_yunet_2023mar.onnx dans le dossier data/."
        )
    return cv2.FaceDetectorYN.create(str(MODEL_PATH), "", (320, 320), 0.6, 0.3, 5000)


def detect_faces_in_image(path: str | Path) -> list[FaceBox]:
    """Renvoie **tous** les visages détectés dans une image."""
    import cv2

    image = cv2.imread(str(path))
    if image is None:
        return []
    height, width = image.shape[:2]
    detector = _detector()
    detector.setInputSize((width, height))
    _ok, faces = detector.detect(image)
    if faces is None or len(faces) == 0:
        return []
    boxes: list[FaceBox] = []
    for face in faces:
        box = FaceBox(
            x=int(face[0]),
            y=int(face[1]),
            width=int(face[2]),
            height=int(face[3]),
            score=float(face[-1]),
            frame_width=width,
            frame_height=height,
        )
        boxes.append(box.clamped(width, height))
    return boxes


def detect_face_in_image(path: str | Path) -> FaceBox | None:
    """Cherche un visage dans une image (le plus grand trouvé).

    La boîte est bornée à l'image : une détection sur une image périmée ou
    d'une résolution différente ne peut pas casser le recadrage ffmpeg.
    """
    boxes = detect_faces_in_image(path)
    if not boxes:
        return None
    return max(boxes, key=lambda b: b.width * b.height)


def aggregate_face_boxes(entries: Sequence[FaceBox]) -> FaceBox:
    """Boîte médiane d'une série de détections (suivi stable du visage).

    Les échantillons peuvent venir de résolutions différentes (flux HLS
    adaptatif) : chaque boîte est ramenée aux dimensions de la plus grande
    image, puis on prend la médiane de x, y, largeur et hauteur. Un visage qui
    bouge ou une détection aberrante sur une image ne fait plus dériver le crop.
    """
    if not entries:
        raise ValueError("Aucune détection de visage à agréger.")
    target = max(
        entries,
        key=lambda b: (b.frame_width * b.frame_height, b.frame_width, b.width, b.height),
    )
    tw = target.frame_width or max((b.x + b.width for b in entries), default=target.width)
    th = target.frame_height or max((b.y + b.height for b in entries), default=target.height)
    xs: list[float] = []
    ys: list[float] = []
    ws: list[float] = []
    hs: list[float] = []
    scores: list[float] = []
    for box in entries:
        fw = box.frame_width or tw
        fh = box.frame_height or th
        sx = tw / fw if fw else 1.0
        sy = th / fh if fh else 1.0
        xs.append(box.x * sx)
        ys.append(box.y * sy)
        ws.append(box.width * sx)
        hs.append(box.height * sy)
        scores.append(float(box.score))
    width = max(8, int(round(statistics.median(ws))))
    height = max(8, int(round(statistics.median(hs))))
    combined = FaceBox(
        x=int(round(statistics.median(xs))),
        y=int(round(statistics.median(ys))),
        width=width,
        height=height,
        score=float(statistics.median(scores)),
        frame_width=tw,
        frame_height=th,
    )
    return combined.clamped(tw, th) if tw > 0 and th > 0 else combined


def webcam_corner(face: FaceBox) -> str | None:
    """Coin de l'image où se trouve le visage (``bottom-right``, etc.).

    Sert à guider la recherche du panneau webcam : un visage au centre ou
    dans une bande médiane n'est pas une incrustation de coin.
    """
    fw, fh = face.frame_width, face.frame_height
    if fw <= 0 or fh <= 0:
        return None
    cx = face.x + face.width / 2.0
    cy = face.y + face.height / 2.0
    if cx > fw * 0.58:
        side = "right"
    elif cx < fw * 0.42:
        side = "left"
    else:
        return None
    if cy > fh * 0.50:
        vertical = "bottom"
    elif cy < fh * 0.42:
        vertical = "top"
    else:
        return None
    return f"{vertical}-{side}"


def _region_motion(current, previous, box: FaceBox) -> float:
    """Variation moyenne des pixels dans la boîte entre deux images."""
    import numpy as np

    if previous is None:
        return 0.0
    x, y = box.x, box.y
    w, h = box.width, box.height
    a = current[y : y + h, x : x + w]
    b = previous[y : y + h, x : x + w]
    if a.size == 0 or b.size == 0 or a.shape != b.shape:
        return 0.0
    return float(np.abs(a.astype("int16") - b.astype("int16")).mean() / 255.0)


def detect_face_in_video(
    video: str | Path,
    *,
    samples: int = 12,
    start: float = 0.0,
    duration: float | None = None,
    min_size: int = 14,
) -> FaceBox | None:
    """Cherche le visage du streamer dans la vidéo.

    Un stream contient souvent plusieurs visages : l'illustration d'un site,
    une photo de profil, etc. On privilégie la **webcam du streamer**, donc la
    face la plus **persistante** (présente dans le plus d'images) et la plus
    **mobile** (une vraie caméra bouge, une illustration reste figée).
    """
    import cv2

    video = Path(video)
    if not video.exists():
        return None

    total = duration or _probe_duration(video)
    if total <= 0:
        # Les webm produits par MediaRecorder n'ont pas de durée dans l'en-tête
        # (« Duration: N/A ») : on échantillonne le début du fragment.
        total = 30.0

    times = [start + (i + 0.5) * (total / max(1, samples)) for i in range(samples)]
    tmp_dir = Path(video).parent / "_facecam_frames"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    detections: dict[tuple, list[tuple[FaceBox, float]]] = {}
    previous_image = None

    try:
        for index, moment in enumerate(times):
            frame_path = tmp_dir / f"probe_{index:02d}.jpg"
            frame_path.unlink(missing_ok=True)   # pas de frame périmée
            if not _extract_frame(video, moment, frame_path):
                continue
            image = cv2.imread(str(frame_path))
            if image is None:
                continue
            for box in detect_faces_in_image(frame_path):
                # Écarte les miniatures/icônes minuscules (< 3,5 % de la largeur).
                min_w = max(min_size, int(box.frame_width * 0.035)) if box.frame_width > 0 else min_size
                if box.width < min_w or box.height < min_size:
                    continue
                motion = _region_motion(image, previous_image, box)
                # Regroupement en coordonnées normalisées : les flux HLS adaptatifs
                # changent parfois de résolution en cours de capture.
                fw = max(1, box.frame_width)
                fh = max(1, box.frame_height)
                key = (
                    int(box.x * 100 / fw) // 4,
                    int(box.y * 100 / fh) // 4,
                    int(box.width * 100 / fw) // 3,
                )
                detections.setdefault(key, []).append((box, motion))
            previous_image = image
            frame_path.unlink(missing_ok=True)
    finally:
        try:
            tmp_dir.rmdir()
        except OSError:
            pass

    if not detections:
        return None

    def group_score(entries) -> float:
        presence = len(entries)
        motion = sum(m for _box, m in entries) / presence
        # présence × mobilité : la webcam du streamer gagne sur une illustration
        return presence * (1.0 + motion * 6.0)

    best_entries = max(detections.values(), key=group_score)
    # Médiane des détections du groupe : un crop stable même si le streamer
    # bouge entre deux échantillons ou si une détection est aberrante.
    return aggregate_face_boxes([box for box, _motion in best_entries])


def detect_webcam_panel(
    video: str | Path,
    face: FaceBox,
    *,
    samples: int = 6,
    start: float = 0.0,
    duration: float | None = None,
) -> FaceBox | None:
    """Détecte le rectangle d'incrustation de la webcam autour d'un visage.

    Sur un stream, la webcam occupe souvent un coin (ex. bas-droite) avec une
    bordure franche face au contenu. En mesurant le gradient moyen sur plusieurs
    images, on évite que le recadrage ne déborde hors du cadre caméra.
    """
    import cv2
    import numpy as np

    video = Path(video)
    if not video.exists() or face.frame_width <= 0 or face.frame_height <= 0:
        return None
    corner = webcam_corner(face)
    if corner is None:
        return None
    vertical, side = corner.split("-", 1)
    in_bottom = vertical == "bottom"
    in_right = side == "right"
    fw, fh = face.frame_width, face.frame_height

    total = duration or _probe_duration(video) or 30.0
    times = [start + (i + 0.5) * (total / max(1, samples)) for i in range(samples)]
    tmp_dir = video.parent / "_panel_frames"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    acc_gray = None
    count = 0

    try:
        for idx, moment in enumerate(times):
            frame_path = tmp_dir / f"p_{idx:02d}.jpg"
            if not _extract_frame(video, moment, frame_path):
                continue
            img = cv2.imread(str(frame_path), cv2.IMREAD_GRAYSCALE)
            frame_path.unlink(missing_ok=True)
            if img is None:
                continue
            if img.shape[1] != fw or img.shape[0] != fh:
                img = cv2.resize(img, (fw, fh))
            acc_gray = img.astype("float32") if acc_gray is None else acc_gray + img.astype("float32")
            count += 1
    finally:
        try:
            tmp_dir.rmdir()
        except OSError:
            pass

    if acc_gray is None or count == 0:
        return None
    mean_img = acc_gray / count

    # Recherche de la bordure horizontale entre la webcam et le contenu.
    x_slice_start = int(fw * 0.65) if in_right else 0
    x_slice_end = fw if in_right else int(fw * 0.35)
    if in_bottom:
        # Webcam en bas : bordure au-dessus du visage.
        y_min = int(fh * 0.40)
        y_max = min(fh, max(y_min + 2, face.y))
        if y_max <= y_min:
            return None
        h_prof = np.abs(
            mean_img[y_min:y_max, x_slice_start:x_slice_end]
            - mean_img[y_min - 1 : y_max - 1, x_slice_start:x_slice_end]
        ).mean(axis=1)
        best_y_idx = int(np.argmax(h_prof))
        if float(h_prof[best_y_idx]) < 14.0:
            return None
        panel_y = y_min + best_y_idx + 2
        panel_h = fh - panel_y
    else:
        # Webcam en haut : bordure sous le visage.
        y_min = min(fh - 2, max(0, face.y + face.height))
        y_max = min(fh - 1, max(y_min + 2, int(fh * 0.62)))
        if y_max <= y_min:
            return None
        h_prof = np.abs(
            mean_img[y_min:y_max, x_slice_start:x_slice_end]
            - mean_img[y_min + 1 : y_max + 1, x_slice_start:x_slice_end]
        ).mean(axis=1)
        best_y_idx = int(np.argmax(h_prof))
        if float(h_prof[best_y_idx]) < 14.0:
            return None
        panel_y = 0
        panel_h = y_min + best_y_idx + 1

    row_start, row_end = (panel_y, fh) if in_bottom else (0, panel_h)
    if row_end - row_start < 1:
        return None

    # Recherche de la bordure verticale (la plus proche du visage parmi les bords francs).
    if in_right:
        x_min = max(1, int(fw * 0.50), face.x - int(face.width * 2.2))
        x_max = min(fw, max(x_min + 2, face.x))
        if x_max <= x_min:
            return None
        v_prof = np.abs(
            mean_img[row_start:row_end, x_min:x_max]
            - mean_img[row_start:row_end, x_min - 1 : x_max - 1]
        ).mean(axis=0)
        peak = float(v_prof.max())
        if peak < 14.0:
            return None
        # S'il y a plusieurs fenêtres juxtaposées, la bordure de la webcam est la plus à droite.
        strong = np.where(v_prof >= max(14.0, peak * 0.55))[0]
        best_x_idx = int(strong[-1]) if len(strong) else int(np.argmax(v_prof))
        panel_x = x_min + best_x_idx + 2
        panel_w = fw - panel_x
    else:
        x_min = min(fw - 2, face.x + face.width)
        x_max = min(int(fw * 0.50), face.x + face.width + int(face.width * 2.2))
        if x_max <= x_min:
            return None
        v_prof = np.abs(
            mean_img[row_start:row_end, x_min:x_max]
            - mean_img[row_start:row_end, x_min - 1 : x_max - 1]
        ).mean(axis=0)
        peak = float(v_prof.max())
        if peak < 14.0:
            return None
        strong = np.where(v_prof >= max(14.0, peak * 0.55))[0]
        best_x_idx = int(strong[0]) if len(strong) else int(np.argmax(v_prof))
        panel_x = 0
        panel_w = x_min + best_x_idx - 2

    if panel_w < face.width or panel_h < face.height:
        return None
    return FaceBox(
        x=panel_x,
        y=panel_y,
        width=panel_w,
        height=panel_h,
        score=face.score,
        frame_width=fw,
        frame_height=fh,
    )


def _probe_duration(video: Path) -> float:
    from .ffmpeg import resolve_ffmpeg

    try:
        ffmpeg = resolve_ffmpeg()
        result = subprocess.run(
            [ffmpeg, "-i", str(video)], capture_output=True, text=True,
            encoding="utf-8", errors="replace",
        )
        for line in (result.stderr or "").splitlines():
            if "Duration:" in line:
                stamp = line.split("Duration:")[1].split(",")[0].strip()
                if stamp.startswith("N/A"):
                    continue
                parts = stamp.split(":")
                if len(parts) == 3:
                    return int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
    except Exception:  # noqa: BLE001
        pass
    return 0.0


def _extract_frame(video: Path, timestamp: float, target: Path) -> bool:
    from .ffmpeg import resolve_ffmpeg

    target.unlink(missing_ok=True)
    try:
        ffmpeg = resolve_ffmpeg()
        subprocess.run(
            [
                ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                "-ss", f"{max(0.0, timestamp):.3f}",
                "-i", str(video),
                "-frames:v", "1",
                "-q:v", "3",
                str(target),
            ],
            capture_output=True,
            check=True,
            encoding="utf-8", errors="replace",
        )
        return target.exists() and target.stat().st_size > 0
    except Exception:  # noqa: BLE001
        target.unlink(missing_ok=True)
        return False
