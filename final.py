import cv2
import serial
import time
from collections import defaultdict
from ultralytics import YOLO, solutions

# ===================== CONFIGURATION =====================
CONFIG = {
    "traffic_model": "yolo11s.pt",  # Pretrained YOLO model
    "accident_model": r"C:\Users\punya\OneDrive\Desktop\traffiq\best_accident_model (1).pt",
    "arduino_port": "COM3",  # Change to your port
    "baud_rate": 9600,
    "accident_classes": ["accident"],
    "car_classes": ["car"],
    "camera_index": 0,  # Webcam index
    "confidence_threshold": 0.5,
    "frame_skip": 2  # Process every 2nd frame for efficiency
}
# ===========================================================


class TrafficSystem:
    def __init__(self, config):
        self.config = config
        self.arduino = self._connect_arduino()

        print("[INFO] Loading YOLO models...")
        self.traffic_model = solutions.RegionCounter(
            show=False,
            model=config["traffic_model"],
            region={
                "Zone A": [(0, 205), (0, 375), (250, 375), (250, 205)],
                "Zone B": [(350, 230), (350, 420), (630, 420), (630, 230)],
                "Zone C": [(70, 100), (70, 190), (280, 190), (280, 100)]
            },
            classes=[1, 2, 3, 5, 7],  # Vehicle classes
            conf=0.1,
            verbose=False
        )
        self.accident_model = YOLO(config["accident_model"])

        # Traffic signal states
        self.signal_order = {"A": "B", "B": "C", "C": "A"}
        self.current_green = "A"
        self.next_green = self.signal_order[self.current_green]
        self.current_phase = "green"
        self.last_switch_time = time.time()
        self.last_sent_second = -1

        # Initialize lights
        self._set_signal_state("A", red=False, yellow=False, green=True)
        self._set_signal_state("B", red=True, yellow=False, green=False)
        self._set_signal_state("C", red=True, yellow=False, green=False)

    # ===================== Arduino Handling =====================
    def _connect_arduino(self):
        try:
            arduino = serial.Serial(self.config["arduino_port"], self.config["baud_rate"], timeout=1)
            time.sleep(2)
            print(f"[INFO] Connected to Arduino on {self.config['arduino_port']}")
            return arduino
        except Exception as e:
            print(f"[ERROR] Could not connect to Arduino: {e}")
            return None

    def _send_to_arduino(self, message):
        if self.arduino:
            try:
                self.arduino.write((message + "\n").encode())
                print(f"[ARDUINO] {message}")
            except Exception as e:
                print(f"[ERROR] Arduino write failed: {e}")

    def _set_signal_state(self, signal, red, yellow, green):
        self._send_to_arduino(f"{signal}_R_{'ON' if red else 'OFF'}")
        self._send_to_arduino(f"{signal}_Y_{'ON' if yellow else 'OFF'}")
        self._send_to_arduino(f"{signal}_G_{'ON' if green else 'OFF'}")

    def close_arduino(self):
        self._send_to_arduino("EXIT")
        if self.arduino:
            self.arduino.close()

    # ===================== Detection =====================
    def _count_traffic(self, frame):
        results = self.traffic_model(frame)
        annotated_frame = results.plot_im

        region_object_counts = defaultdict(int)
        for box, cls, track_id in zip(self.traffic_model.boxes, self.traffic_model.clss, self.traffic_model.track_ids):
            center_x = (box[0] + box[2]) / 2
            center_y = (box[1] + box[3]) / 2
            point = self.traffic_model.Point((center_x, center_y))

            for region in self.traffic_model.counting_regions:
                if region["prepared_polygon"].contains(point):
                    region_object_counts[region["name"]] += 1

        return annotated_frame, region_object_counts

    def _detect_accidents(self, frame):
        accident_detected = False
        car_detected = False

        results = self.accident_model.predict(frame, conf=self.config["confidence_threshold"])
        for result in results:
            for box in result.boxes:
                cls_id = int(box.cls[0])
                class_name = self.accident_model.names[cls_id].lower()
                x1, y1, x2, y2 = map(int, box.xyxy[0])
                conf = float(box.conf[0])
                label = f"{class_name} {conf:.2f}"

                color = (0, 255, 0)  # default
                if class_name in self.config["accident_classes"]:
                    color = (0, 0, 255)
                    accident_detected = True
                elif class_name in self.config["car_classes"]:
                    color = (255, 255, 0)
                    car_detected = True

                cv2.rectangle(frame, (x1, y1), (x2, y2), color, 2)
                cv2.putText(frame, label, (x1, y1 - 10),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.5, color, 2)

        return frame, accident_detected, car_detected

    # ===================== Signal Control =====================
    def _update_signals(self, traffic_counts):
        duration_A = 9 if traffic_counts.get("Zone A", 0) > 1 else 4
        duration_B = 9 if traffic_counts.get("Zone B", 0) > 1 else 4
        duration_C = 9 if traffic_counts.get("Zone C", 0) > 1 else 4
        duration_yellow_stop = 1
        duration_yellow_start = 1

        duration_active = {"A": duration_A, "B": duration_B, "C": duration_C}[self.current_green]

        current_time = time.time()
        elapsed_time = current_time - self.last_switch_time
        current_second = int(elapsed_time)

        if current_second != self.last_sent_second:
            self.last_sent_second = current_second
            if self.current_phase == "green":
                self._send_to_arduino(f"TIME:{max(0, duration_active - current_second)}")
            elif self.current_phase == "yellow_stop":
                self._send_to_arduino(f"TIME:{max(0, duration_yellow_stop - current_second)}")
            elif self.current_phase == "yellow_start":
                self._send_to_arduino(f"TIME:{max(0, duration_yellow_start - current_second)}")

        # Phase switching
        if self.current_phase == "green" and elapsed_time >= duration_active:
            self._set_signal_state(self.current_green, red=False, yellow=True, green=False)
            self.current_phase = "yellow_stop"
            self.last_switch_time = current_time

        elif self.current_phase == "yellow_stop" and elapsed_time >= duration_yellow_stop:
            self._set_signal_state(self.current_green, red=True, yellow=False, green=False)
            self._set_signal_state(self.next_green, red=False, yellow=True, green=False)
            self.current_phase = "yellow_start"
            self.last_switch_time = current_time

        elif self.current_phase == "yellow_start" and elapsed_time >= duration_yellow_start:
            self._set_signal_state(self.next_green, red=False, yellow=False, green=True)
            self.current_green = self.next_green
            self.next_green = self.signal_order[self.current_green]
            self.current_phase = "green"
            self.last_switch_time = current_time

    # ===================== Main Loop =====================
    def run(self):
        capture = cv2.VideoCapture(self.config["camera_index"])
        frame_count = 0

        try:
            while capture.isOpened():
                success, frame = capture.read()
                if not success:
                    print("[ERROR] Camera not found or stream ended.")
                    break

                frame_count += 1
                if frame_count % self.config["frame_skip"] != 0:
                    continue

                # Traffic Counting
                annotated_frame, traffic_counts = self._count_traffic(frame)
                print(f"Traffic: A={traffic_counts.get('Zone A', 0)} "
                      f"B={traffic_counts.get('Zone B', 0)} "
                      f"C={traffic_counts.get('Zone C', 0)}")

                # Accident Detection
                annotated_frame, accident_detected, car_detected = self._detect_accidents(annotated_frame)

                # Arduino commands (priority: accident > car > none)
                if accident_detected:
                    self._send_to_arduino("ACCIDENT")
                elif car_detected:
                    self._send_to_arduino("CAR")
                else:
                    self._send_to_arduino("NONE")

                # Update signals based on traffic
                self._update_signals(traffic_counts)

                # Show frame
                cv2.imshow("Traffic & Accident Detection", annotated_frame)

                if cv2.waitKey(1) & 0xFF == ord('q'):
                    print("[INFO] Program exited by user.")
                    break

        except KeyboardInterrupt:
            print("[INFO] Interrupted by user.")
        finally:
            self.close_arduino()
            capture.release()
            cv2.destroyAllWindows()


# ===================== MAIN =====================
if __name__ == "__main__":
    system = TrafficSystem(CONFIG)
    system.run()
