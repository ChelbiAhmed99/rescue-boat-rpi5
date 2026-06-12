import subprocess
import cv2
from ultralytics import YOLO

YOUTUBE_URL = "https://www.youtube.com/watch?v=Sv5hi8VNbVo"

# Récupérer l'URL du stream
result = subprocess.run(
    [
        "yt-dlp",
        "-f",
        "best[height<=480]",
        "-g",
        YOUTUBE_URL
    ],
    capture_output=True,
    text=True
)

# Vérifier erreurs yt-dlp
if result.returncode != 0:
    print("Erreur yt-dlp :")
    print(result.stderr)
    exit()

stream_url = result.stdout.strip()

# Vérifier URL
if not stream_url:
    print("Erreur : URL du stream vide")
    exit()

print("Stream URL :", stream_url)

# Charger YOLO
model = YOLO("yolov8n.pt")

# Ouvrir vidéo
cap = cv2.VideoCapture(stream_url)

if not cap.isOpened():
    print("Erreur : impossible d'ouvrir le stream")
    exit()

while True:
    ret, frame = cap.read()

    if not ret:
        print("Fin vidéo ou erreur lecture")
        break

    # Détection personnes uniquement
    results = model(frame, conf=0.4, classes=[0])

    annotated = results[0].plot()

    cv2.imshow("YOLO Detection", annotated)

    if cv2.waitKey(1) & 0xFF == ord("q"):
        break

cap.release()
cv2.destroyAllWindows()
