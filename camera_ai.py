#!/usr/bin/env python3
"""
Module Caméra + IA — RPi 5 Compatible
========================================
✅ RPi 5: utilise libcamera (picamera2) au lieu de l'ancien pipeline
   RPi 4 → libcamerasrc GStreamer
   RPi 5 → picamera2 directement (plus stable, recommandé)

Fallback automatique:
  1. picamera2 (RPi 5 recommandé)
  2. libcamerasrc GStreamer (RPi 4/5)
  3. USB webcam /dev/video0..2
"""

import asyncio
import base64
import logging
import time
from typing import List, Dict, Tuple, Optional

import cv2
import numpy as np

logger = logging.getLogger('CameraAI')


class CameraAI:
    """Détection de victimes YOLOv8 — RPi 4 & 5 compatible."""

    MODEL_PATH           = '/opt/bateau/models/victim_detection.pt'
    FALLBACK_MODEL       = 'yolov8n.pt'
    CONFIDENCE_THRESHOLD = 0.60
    NMS_THRESHOLD        = 0.45
    TARGET_FPS           = 10   # Limit pour économiser CPU

    def __init__(self):
        self.model          = None
        self.camera         = None
        self._picamera2     = None   # RPi 5 native
        self._use_picam     = False
        self.frame_count    = 0
        self.detection_count = 0
        self._last_frame_t  = 0.0

    async def initialize(self):
        logger.info("Initialisation CameraAI (RPi 5 compatible)...")
        # Charger YOLO
        try:
            from ultralytics import YOLO
            self.model = YOLO(self.MODEL_PATH)
            logger.info(f"Modèle chargé: {self.MODEL_PATH}")
        except Exception as e:
            logger.warning(f"Modèle perso non trouvé ({e}), chargement yolov8n.pt...")
            from ultralytics import YOLO
            self.model = YOLO(self.FALLBACK_MODEL)

        # Initialiser caméra
        await self._init_camera()
        logger.info("CameraAI prête.")

    async def _init_camera(self):
        """Essaie picamera2 (RPi 5), puis GStreamer, puis USB."""

        # ── Option 1: picamera2 (RPi 5 natif, aussi RPi 4 Bookworm) ──
        try:
            from picamera2 import Picamera2
            picam = Picamera2()
            config = picam.create_preview_configuration(
                main={"size": (1280, 720), "format": "RGB888"}
            )
            picam.configure(config)
            picam.start()
            await asyncio.sleep(0.5)  # Warm-up
            self._picamera2 = picam
            self._use_picam = True
            logger.info("✅ picamera2 (RPi 5 native) ouverte.")
            return
        except Exception as e:
            logger.debug(f"picamera2 non disponible: {e}")

        # ── Option 2: libcamerasrc via GStreamer ──
        csi_pipelines = [
            # RPi 5 GStreamer
            "libcamerasrc ! video/x-raw,width=1280,height=720,framerate=30/1 ! "
            "videoconvert ! video/x-raw,format=BGR ! appsink drop=1",
            # RPi 4 GStreamer
            "libcamerasrc ! video/x-raw,width=640,height=480,framerate=30/1 ! "
            "videoconvert ! video/x-raw,format=BGR ! appsink",
        ]
        for pipeline in csi_pipelines:
            cap = cv2.VideoCapture(pipeline, cv2.CAP_GSTREAMER)
            if cap.isOpened():
                self.camera = cap
                logger.info("✅ Caméra CSI ouverte via GStreamer.")
                return
            cap.release()

        # ── Option 3: USB webcam ──
        for idx in range(3):
            cap = cv2.VideoCapture(idx)
            if cap.isOpened():
                cap.set(cv2.CAP_PROP_FRAME_WIDTH,  1280)
                cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
                cap.set(cv2.CAP_PROP_FPS, 30)
                self.camera = cap
                logger.info(f"✅ Webcam USB ouverte sur /dev/video{idx}")
                return
            cap.release()

        logger.error("❌ Aucune caméra détectée!")

    async def capture_frame(self) -> Optional[np.ndarray]:
        """Capture un frame (picamera2 ou OpenCV)."""
        if self._use_picam and self._picamera2:
            try:
                loop = asyncio.get_event_loop()
                frame = await loop.run_in_executor(None, self._picamera2.capture_array)
                # picamera2 retourne RGB → convertir en BGR pour OpenCV/YOLO
                frame = cv2.cvtColor(frame, cv2.COLOR_RGB2BGR)
                self.frame_count += 1
                return frame
            except Exception as e:
                logger.warning(f"Erreur picamera2: {e}")
                return None

        if self.camera:
            loop = asyncio.get_event_loop()
            ret, frame = await loop.run_in_executor(None, self.camera.read)
            if ret and frame is not None:
                self.frame_count += 1
                return frame
        return None

    async def detect_victims(self) -> Tuple[Optional[str], List[Dict]]:
        frame = await self.capture_frame()
        if frame is None:
            return None, []

        now = time.time()
        if now - self._last_frame_t < (1.0 / self.TARGET_FPS):
            return None, []
        self._last_frame_t = now

        loop    = asyncio.get_event_loop()
        results = await loop.run_in_executor(None, self._run_inference, frame)
        detections    = self._parse_detections(results, frame)
        annotated     = self._annotate_frame(frame.copy(), detections)
        frame_b64     = self._encode_frame(annotated)

        if detections:
            self.detection_count += 1
        return frame_b64, detections

    def _run_inference(self, frame: np.ndarray):
        return self.model(
            frame,
            conf=self.CONFIDENCE_THRESHOLD,
            iou=self.NMS_THRESHOLD,
            imgsz=640,
            verbose=False,
            device='cpu',
        )

    def _parse_detections(self, results, frame: np.ndarray) -> List[Dict]:
        detections = []
        h, w = frame.shape[:2]
        for result in results:
            boxes = result.boxes
            if boxes is None:
                continue
            for box in boxes:
                cls_id     = int(box.cls[0])
                confidence = float(box.conf[0])
                if cls_id not in [0]:
                    continue
                x1, y1, x2, y2 = box.xyxy[0].tolist()
                if (y1 + y2) / 2 / h < 0.3:
                    continue
                detections.append({
                    'class':      'victim',
                    'confidence': confidence,
                    'bbox':       {'x1': int(x1), 'y1': int(y1),
                                   'x2': int(x2), 'y2': int(y2),
                                   'cx': int((x1+x2)/2), 'cy': int((y1+y2)/2)},
                    'area':       (x2-x1)*(y2-y1),
                    'frame_size': {'w': w, 'h': h},
                })
        return detections

    def _annotate_frame(self, frame: np.ndarray, detections: List[Dict]) -> np.ndarray:
        for det in detections:
            bb   = det['bbox']
            conf = det['confidence']
            color = (0, int(255*(1-conf)), int(255*conf))
            cv2.rectangle(frame, (bb['x1'], bb['y1']), (bb['x2'], bb['y2']), color, 2)
            label      = f"VICTIME {conf:.0%}"
            label_size = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.6, 2)[0]
            cv2.rectangle(frame,
                (bb['x1'], bb['y1']-label_size[1]-8),
                (bb['x1']+label_size[0]+4, bb['y1']), color, -1)
            cv2.putText(frame, label, (bb['x1']+2, bb['y1']-4),
                cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2)
        ts = time.strftime("%H:%M:%S")
        cv2.putText(frame, f"BATEAU SAUVETAGE | {ts} | F:{self.frame_count}",
            (10, 25), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1)
        return frame

    def _encode_frame(self, frame: np.ndarray, quality: int = 70) -> str:
        _, buf = cv2.imencode('.jpg', frame, [cv2.IMWRITE_JPEG_QUALITY, quality])
        return base64.b64encode(buf).decode('utf-8')

    async def get_snapshot(self) -> Optional[str]:
        frame = await self.capture_frame()
        return self._encode_frame(frame) if frame is not None else None

    async def shutdown(self):
        if self._picamera2:
            self._picamera2.stop()
            logger.info("picamera2 arrêtée.")
        if self.camera:
            self.camera.release()
        logger.info(f"CameraAI arrêtée. {self.frame_count} frames, {self.detection_count} détections.")
