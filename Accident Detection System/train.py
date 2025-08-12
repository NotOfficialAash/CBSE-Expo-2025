from ultralytics import YOLO
import cv2

# === CONFIG ===
MODEL_PATH = 'final.pt'       # Replace with your trained model path
CONFIDENCE_THRESHOLD =1    # Confidence to consider as detection

# === Load YOLOv8 model ===
model = YOLO(MODEL_PATH)

# === Open webcam ===
cap = cv2.VideoCapture(0)  # 0 = default webcam

if not cap.isOpened():
    print("❌ Failed to open webcam.")
    exit()

print("✅ Webcam opened. Press 'q' to quit.")

# === Inference Loop ===
while True:
    ret, frame = cap.read()
    if not ret:
        print("❌ Failed to read frame.")
        break

    # Run detection
    results = model(frame)[0]

    # Check if accidents are detected
    accident_detected = False
    for box in results.boxes:
        cls_id = int(box.cls)
        conf = float(box.conf)
        if conf >= CONFIDENCE_THRESHOLD:
            print(f"🚨 Accident detected: class {cls_id} with confidence {conf:.2f}")
            accident_detected = True

    # Annotate and display
    annotated = results.plot()
    if accident_detected:
        cv2.putText(annotated, "⚠️ ACCIDENT DETECTED!", (10, 40),
                    cv2.FONT_HERSHEY_SIMPLEX, 1.2, (0, 0, 255), 3)

    cv2.imshow("Live Accident Detection", annotated)

    # Press 'q' to quit
    if cv2.waitKey(1) & 0xFF == ord('q'):
        break

# === Cleanup ===
cap.release()
cv2.destroyAllWindows()
print("🛑 Detection stopped.")
