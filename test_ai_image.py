import cv2
import urllib.request
import numpy as np
from ultralytics import YOLO

model = YOLO('yolov8n.pt')

# Télécharger l'image depuis URL
url = "https://images.unsplash.com/photo-1530870110042-98b2cb110834?w=1280"
req = urllib.request.urlopen(url)
arr = np.asarray(bytearray(req.read()), dtype=np.uint8)
frame = cv2.imdecode(arr, cv2.IMREAD_COLOR)

results = model(frame, conf=0.4, classes=[0])
annotated = results[0].plot()
cv2.imwrite('resultat.jpg', annotated)
print("Résultat sauvegardé dans resultat.jpg")
