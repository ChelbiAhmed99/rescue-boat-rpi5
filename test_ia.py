import cv2
from ultralytics import YOLO

# Charger le modèle YOLOv8 nano (téléchargé automatiquement)
model = YOLO('yolov8n.pt')

# Ouvrir la webcam (0 = caméra par défaut)
# Pour tester avec une vidéo: cv2.VideoCapture('video.mp4')
cap = cv2.VideoCapture(0)

print("=== Test IA Bateau Sauvetage ===")
print("Appuyer sur Q pour quitter")

while True:
    ret, frame = cap.read()
    if not ret:
        break

    # Détection (classe 0 = personne dans COCO)
    results = model(frame, conf=0.5, classes=[0], verbose=False)

    # Annoter le frame
    annotated = results[0].plot()

    # Afficher les détections dans le terminal
    boxes = results[0].boxes
    if boxes and len(boxes) > 0:
        for box in boxes:
            conf = float(box.conf[0])
            print(f"  → PERSONNE détectée: confiance {conf:.1%}")

    cv2.imshow('Test IA - Détection Victimes', annotated)

    if cv2.waitKey(1) & 0xFF == ord('q'):
        break

cap.release()
cv2.destroyAllWindows()
