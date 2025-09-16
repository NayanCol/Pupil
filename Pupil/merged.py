import cv2
import numpy as np
import matplotlib.pyplot as plt
from matplotlib.gridspec import GridSpec
from tkinter import Tk, filedialog
from threading import Thread
import math

# --- New Shape-Based Pupil Detection Function ---

def detect_pupil_by_shape(frame):
    """
    Detects the pupil by finding the most circular contour in the frame.
    This method is robust to dark backgrounds.
    Returns the center and radius of the detected pupil circle.
    """
    # Define parameters for shape filtering
    # These values can be tuned for different video qualities
    MIN_PUPIL_AREA = 500       # The minimum number of pixels for a pupil candidate
    MAX_PUPIL_AREA = 15000     # The maximum number of pixels for a pupil candidate
    MIN_CIRCULARITY = 0.75     # A measure of how close to a perfect circle the shape is (1.0 is perfect)

    # Convert the frame to grayscale for processing
    gray_frame = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    
    best_pupil = None
    best_circularity = 0

    # We test a range of thresholds. A pupil might be clearer at one threshold than another.
    for threshold_value in range(30, 120, 5):
        _, thresholded_img = cv2.threshold(gray_frame, threshold_value, 255, cv2.THRESH_BINARY_INV)
        
        # Applying morphology to clean up noise
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
        morphed_img = cv2.morphologyEx(thresholded_img, cv2.MORPH_OPEN, kernel)
        morphed_img = cv2.morphologyEx(morphed_img, cv2.MORPH_CLOSE, kernel)

        contours, _ = cv2.findContours(morphed_img, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

        for contour in contours:
            area = cv2.contourArea(contour)
            
            # Filter by area first
            if MIN_PUPIL_AREA < area < MAX_PUPIL_AREA:
                perimeter = cv2.arcLength(contour, True)
                if perimeter == 0:
                    continue
                
                # Calculate circularity
                circularity = (4 * math.pi * area) / (perimeter * perimeter)

                # If this contour is more circular than the best one we've found so far, update it
                if circularity > MIN_CIRCULARITY and circularity > best_circularity:
                    best_circularity = circularity
                    best_pupil = contour

    # If we found a good pupil candidate, calculate its enclosing circle
    if best_pupil is not None:
        (x, y), radius = cv2.minEnclosingCircle(best_pupil)
        return ((int(x), int(y)), int(radius))
    
    return None


# --- Functions from calibration.py for Analysis and Plotting (Unchanged) ---

def upload_video():
    root = Tk()
    root.withdraw()
    video_path = filedialog.askopenfilename(title="Select Video File", filetypes=[("Video Files", "*.mp4 *.avi")])
    return video_path

def calculate_pupil_size(pupil_pixels, distance_mm, sensor_width_mm, resolution_width, focal_length_mm):
    if pupil_pixels == 0:
        return 0
    image_plane_width_mm = (sensor_width_mm * distance_mm) / focal_length_mm
    size_per_pixel_mm = image_plane_width_mm / resolution_width
    pupil_diameter_mm = pupil_pixels * size_per_pixel_mm
    return pupil_diameter_mm

def analyze_pupil_metrics(time_stamps, pupil_sizes):
    if not pupil_sizes or max(pupil_sizes) == 0:
        return (0,) * 7
    ts_filtered = [ts for i, ts in enumerate(time_stamps) if pupil_sizes[i] > 0]
    ps_filtered = [ps for ps in pupil_sizes if ps > 0]
    if not ps_filtered:
        return (0,) * 7
    min_size, max_size = min(ps_filtered), max(ps_filtered)
    dilation_time = ts_filtered[ps_filtered.index(max_size)] - ts_filtered[ps_filtered.index(min_size)] if min_size != max_size else 0
    try:
        contraction_time = ts_filtered[ps_filtered.index(min_size, ps_filtered.index(max_size))] - ts_filtered[ps_filtered.index(max_size)]
    except ValueError:
        contraction_time = 0
    dilation_speed = (max_size - min_size) / dilation_time if dilation_time > 0 else 0
    contraction_speed = (max_size - min_size) / contraction_time if contraction_time > 0 else 0
    percentage_change = ((max_size - min_size) / min_size) * 100 if min_size > 0 else 0
    return min_size, max_size, dilation_time, contraction_time, dilation_speed, contraction_speed, percentage_change

def plot_pupil_dynamics(time_stamps, pupil_sizes, metrics):
    min_size, max_size, _, _, _, _, _ = metrics
    fig = plt.figure(figsize=(14, 7)); gs = GridSpec(1, 2, width_ratios=[2, 1])
    ax_graph = fig.add_subplot(gs[0])
    ax_graph.plot(time_stamps, pupil_sizes, label="Pupil Size", color="blue", marker='o', linestyle='-', markersize=2)
    if max_size > 0: ax_graph.axhline(max_size, color='green', linestyle='--', label=f"Max Size ({max_size:.2f} mm)")
    if min_size > 0: ax_graph.axhline(min_size, color='red', linestyle='--', label=f"Min Size ({min_size:.2f} mm)")
    ax_graph.set_xlabel("Time (seconds)"); ax_graph.set_ylabel("Pupil Size (mm)"); ax_graph.set_title("Pupil Dynamics Over Time")
    ax_graph.set_ylim(0, 10.0); ax_graph.legend(); ax_graph.grid(True)
    ax_metrics = fig.add_subplot(gs[1]); ax_metrics.axis("off")
    textstr = f"""--- Pupil Metrics ---\nMin Pupil Size: {metrics[0]:.2f} mm\nMax Pupil Size: {metrics[1]:.2f} mm\nDilation Time: {metrics[2]:.3f} s\nContraction Time: {metrics[3]:.3f} s\nDilation Speed: {metrics[4]:.3f} mm/s\nContraction Speed: {metrics[5]:.3f} mm/s\nPercentage Change: {metrics[6]:.2f}%"""
    ax_metrics.text(0.05, 0.5, textstr, fontsize=12, va='center', bbox=dict(facecolor='white', alpha=0.8))
    plt.tight_layout(); plt.show()


# --- Main Video Processing Function (MODIFIED) ---

def process_video_and_analyze(video_path, time_stamps, pupil_sizes):
    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        print(f"Error: Could not open video file {video_path}"); return

    # --- Calibration Parameters ---
    distance_mm = 50.02
    sensor_width_mm = 3.6
    focal_length_mm = 2.45
    # The resolution width should match the width of the frame being processed
    resolution_width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))

    cv2.namedWindow("Pupil Detection", cv2.WINDOW_NORMAL)
    
    while True:
        ret, frame = cap.read()
        if not ret: break
        
        frame = cv2.resize(frame, (640, 480)) #resize resolution

        # Use the new shape-based detector
        pupil_circle = detect_pupil_by_shape(frame)
        
        pupil_pixel_diameter = 0
        if pupil_circle:
            center, radius = pupil_circle
            # Draw the detected circle on the frame
            cv2.circle(frame, center, radius, (0, 255, 0), 2)
            cv2.circle(frame, center, 1, (0, 0, 255), -1)
            # The diameter is twice the radius
            pupil_pixel_diameter = radius * 2
        
        pupil_size_mm = calculate_pupil_size(
            pupil_pixel_diameter, distance_mm, sensor_width_mm, resolution_width, focal_length_mm
        )
        
        time_stamps.append(cap.get(cv2.CAP_PROP_POS_MSEC) / 1000)
        pupil_sizes.append(pupil_size_mm)

        cv2.putText(frame, f"Pupil Size: {pupil_size_mm:.2f} mm", (10, 30),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 0), 2)

        cv2.imshow("Pupil Detection", frame)

        if cv2.waitKey(1) & 0xFF in [ord('q'), 27]: break

    cap.release()
    cv2.destroyAllWindows()
    print("Video processing complete.")


# --- Main Execution Block ---

if __name__ == "__main__":
    video_path = upload_video()
    if video_path:
        time_stamps, pupil_sizes = [], []
        process_thread = Thread(target=process_video_and_analyze, args=(video_path, time_stamps, pupil_sizes))
        process_thread.start()
        process_thread.join()
        
        if time_stamps and any(ps > 0 for ps in pupil_sizes):
            print("Analyzing and plotting results...")
            metrics = analyze_pupil_metrics(time_stamps, pupil_sizes)
            plot_pupil_dynamics(time_stamps, pupil_sizes, metrics)
        else:
            print("Could not extract any valid pupil data from the video.")
    else:
        print("No video file selected.")
