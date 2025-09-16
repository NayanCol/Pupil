import os
import cv2
import numpy as np
import matplotlib
matplotlib.use('TkAgg')  # Use an interactive backend compatible with Tkinter
import matplotlib.pyplot as plt
import threading

# Track any figures we show (so your Select button can close them)
LAST_FIGS = []


# --- Shape-Based Pupil Detection Function ---
def detect_pupil_by_shape(frame):
    """
    Detects the pupil in a frame using contour shape analysis.
    It looks for dark, circular regions within a specific size range.
    """
    MIN_PUPIL_AREA = 500
    MAX_PUPIL_AREA = 8000
    MIN_CIRCULARITY = 0.75

    gray_frame = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    best_pupil = None
    best_circularity = 0

    # Iterate through different thresholds to find the best pupil candidate
    for threshold_value in range(30, 120, 5):
        _, thresholded_img = cv2.threshold(gray_frame, threshold_value, 255, cv2.THRESH_BINARY_INV)

        # Clean up the binary image
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
        morphed_img = cv2.morphologyEx(thresholded_img, cv2.MORPH_OPEN, kernel)
        morphed_img = cv2.morphologyEx(morphed_img, cv2.MORPH_CLOSE, kernel)

        contours, _ = cv2.findContours(morphed_img, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

        for contour in contours:
            area = cv2.contourArea(contour)
            if MIN_PUPIL_AREA < area < MAX_PUPIL_AREA:
                perimeter = cv2.arcLength(contour, True)
                if perimeter == 0:
                    continue
                circularity = 4 * np.pi * (area / (perimeter * perimeter))
                if circularity > MIN_CIRCULARITY and circularity > best_circularity:
                    best_circularity = circularity
                    ((x, y), radius) = cv2.minEnclosingCircle(contour)
                    best_pupil = ((int(x), int(y)), int(radius))
    return best_pupil


# --- Pupil Size Calculation ---
def calculate_pupil_size(pupil_pixel_diameter, distance_mm, sensor_width_mm, resolution_width, focal_length_mm):
    """Calculates the real-world pupil size in mm."""
    if pupil_pixel_diameter is None or pupil_pixel_diameter == 0:
        return 0
    pupil_sensor_size_mm = (pupil_pixel_diameter / resolution_width) * sensor_width_mm
    pupil_real_size_mm = (pupil_sensor_size_mm * distance_mm) / focal_length_mm
    pupil_real_size_mm = pupil_real_size_mm  * 0.7
    return pupil_real_size_mm


# --- Pupil Metrics Analysis ---
def analyze_pupil_metrics(time_stamps, pupil_sizes):
    """Analyzes the collected data to find key pupillometry metrics."""
    if not pupil_sizes:
        return (0,) * 7

    initial_diameter = pupil_sizes[0]
    min_diameter = min(pupil_sizes)
    constriction_amplitude = initial_diameter - min_diameter

    min_diameter_index = pupil_sizes.index(min_diameter)
    time_to_min_constriction = time_stamps[min_diameter_index] - time_stamps[0]
    constriction_velocity = (constriction_amplitude / time_to_min_constriction) if time_to_min_constriction > 0 else 0

    latency = 0
    redilation_velocity = 0

    return (
        initial_diameter, min_diameter, constriction_amplitude,
        latency, time_to_min_constriction, constriction_velocity,
        redilation_velocity
    )


# --- helper to compute display metrics ---
def _compute_phase_metrics(times, sizes_mm):
    import numpy as np
    t = np.asarray(times, dtype=float)
    s = np.asarray(sizes_mm, dtype=float)
    mask = np.isfinite(t) & np.isfinite(s) & (s > 0)
    t, s = t[mask], s[mask]
    if len(s) < 2:
        return {
            "min_size": 0.0, "max_size": 0.0, "pct_change": 0.0,
            "dilation_time": 0.0, "contraction_time": 0.0,
            "dilation_speed": 0.0, "contraction_speed": 0.0
        }

    min_idx = int(np.argmin(s))
    max_idx = int(np.argmax(s))
    min_size = float(s[min_idx]); max_size = float(s[max_idx])

    dilation_time = abs(float(t[max_idx] - t[min_idx]))
    dilation_delta = max_size - min_size
    dilation_speed = (dilation_delta / dilation_time) if dilation_time > 1e-9 else 0.0

    contraction_time = dilation_time
    contraction_delta = max_size - min_size
    contraction_speed = (contraction_delta / contraction_time) if contraction_time > 1e-9 else 0.0

    pct_change = ((max_size - min_size) / max_size * 100.0) if max_size > 1e-9 else 0.0

    return {
        "min_size": round(min_size, 3),
        "max_size": round(max_size, 3),
        "pct_change": round(pct_change, 2),
        "dilation_time": round(dilation_time, 3),
        "contraction_time": round(contraction_time, 3),
        "dilation_speed": round(dilation_speed, 3),
        "contraction_speed": round(contraction_speed, 3),
    }


# --- Separate Figures: GRAPH and TABLE ---
def plot_pupil_dynamics(time_stamps, pupil_sizes, metrics, save_path=None,
                        eye=None, show=True, return_fig=False, plot_graph=True, plot_table=True):
    """
    Draws figures for the graph and/or table.
    - plot_graph: If True, generate the time-series graph.
    - plot_table: If True, generate the metrics table.
    """
    # Compute display metrics from series
    m = _compute_phase_metrics(time_stamps, pupil_sizes)
    created_figs = []
    fig_graph, fig_table = None, None

    # ---------------- Graph Figure ----------------
    if plot_graph:
        fig_graph = plt.figure(figsize=(9, 5), facecolor='black')
        ax = fig_graph.add_subplot(111, facecolor='black')

        line_color = 'yellow' if (eye or '').lower().startswith('l') else 'lime'
        ax.plot(time_stamps, pupil_sizes, label=f"{eye or 'Eye'}", color=line_color, linewidth=2)

        if m["min_size"] > 0 or m["max_size"] > 0:
            ax.axhline(m["min_size"], linestyle="--", linewidth=1, color='white', label=f"Min: {m['min_size']} mm")
            ax.axhline(m["max_size"], linestyle="--", linewidth=1, color='white', label=f"Max: {m['max_size']} mm")

        ax.set_title("Pupil Size Over Time", color='white')
        ax.set_xlabel("Time (s)", color='white')
        ax.set_ylabel("Pupil Diameter (mm)", color='white')
        ax.grid(True, color='#555555')
        ax.set_ylim(1.5, 7)
        ax.tick_params(colors='white')
        for sp in ax.spines.values():
            sp.set_color('white')
        leg = ax.legend(loc="best", facecolor='black', edgecolor='white')
        for txt in leg.get_texts():
            txt.set_color('white')
        fig_graph.tight_layout()
        created_figs.append(fig_graph)

    # ---------------- Table Figure ----------------
    if plot_table:
        fig_table = plt.figure(figsize=(7, 5), facecolor='black')
        ax_tbl = fig_table.add_subplot(111, facecolor='black')
        ax_tbl.set_title("Metrics", color='white')
        ax_tbl.axis("off")

        table_rows = [
            ["Min Size (mm)",            f"{m['min_size']:.3f}"],
            ["Max Size (mm)",            f"{m['max_size']:.3f}"],
            ["Percentage Change (%)",    f"{m['pct_change']:.2f}"],
            ["Dilation Time (s)",        f"{m['dilation_time']:.3f}"],
            ["Contraction Time (s)",     f"{m['contraction_time']:.3f}"],
            ["Dilation Speed (mm/s)",    f"{m['dilation_speed']:.3f}"],
            ["Contraction Speed (mm/s)", f"{m['contraction_speed']:.3f}"],
        ]

        table = ax_tbl.table(
            cellText=table_rows,
            colLabels=["Metric", "Value"],
            loc="center",
            colLoc="left",
            cellLoc="left",
            colWidths=[0.6, 0.4],
            edges='closed'
        )
        table.auto_set_font_size(False)
        table.set_fontsize(14)
        table.scale(1.0, 1.35)

        for (r, c), cell in table.get_celld().items():
            cell.set_facecolor('black')
            cell.set_edgecolor('white')
            if r == 0:
                cell.get_text().set_color('white')
                cell.get_text().set_weight('bold')
                cell.set_linewidth(1.2)
            else:
                cell.get_text().set_color('lime' if c == 1 else 'white')
                cell.set_linewidth(0.8)

        fig_table.tight_layout()
        created_figs.append(fig_table)


    # ----- Save -----
    if save_path:
        base, ext = os.path.splitext(save_path)
        if fig_graph:
            fig_graph.savefig(f"{base}_graph{ext or '.png'}", dpi=150, bbox_inches="tight", facecolor='black')
        if fig_table:
            fig_table.savefig(f"{base}_table{ext or '.png'}", dpi=150, bbox_inches="tight", facecolor='black')

    # ----- Show / Return behavior -----
# ----- Show / Return behavior -----
    if show:
        LAST_FIGS.clear()
        LAST_FIGS.extend(created_figs)
        if created_figs:
            plt.show(block=False)

            # Auto-close each figure after 3 seconds using Matplotlib's own timer
            for fig in created_figs:
                t = fig.canvas.new_timer(interval=5000)  # milliseconds
                t.add_callback(plt.close, fig)
                t.start()

            # Nudge the GUI loop so timers register
            plt.pause(0.001)
    elif not return_fig:
        for fig in created_figs:
            plt.close(fig)

    if return_fig:
        return tuple(created_figs)



def close_plot():
    """Close any open plot windows. Returns True if it closed something."""
    closed = False
    try:
        # Close tracked figs first
        global LAST_FIGS
        if LAST_FIGS:
            for f in list(LAST_FIGS):
                if f is not None and plt.fignum_exists(f.number):
                    plt.close(f)
                    closed = True
            LAST_FIGS.clear()

        # Fallback: close any other open figs
        open_figs = plt.get_fignums()
        if open_figs:
            plt.close('all')
            closed = True
    except Exception:
        pass
    return closed


# --- Main Video Processing Function ---
def process_video_and_analyze(video_source, data_queue, stop_event):
    """
    Captures video, detects the pupil, calculates its size, and sends
    the data back to the main process via a queue.
    """
    cap = cv2.VideoCapture(video_source)
    cap.set(cv2.CAP_PROP_AUTO_WB, 0)
    if not cap.isOpened():
        print(f"Error: Cannot open video source {video_source}")
        return

    focal_length_mm = 2.45
    sensor_width_mm = 3.6
    resolution_width = cap.get(cv2.CAP_PROP_FRAME_WIDTH)
    distance_mm = 50.8

    time_stamps = []
    pupil_sizes = []

    start_time = cv2.getTickCount()

    while not stop_event.is_set():
        ret, frame = cap.read()
        if not ret:
            break

        # 🔄 Flip the video upside down (180-degree rotation)
        frame = cv2.flip(frame, -1)

        pupil_circle = detect_pupil_by_shape(frame)
        pupil_pixel_diameter = 0

        if pupil_circle:
            center, radius = pupil_circle
            cv2.circle(frame, center, radius, (0, 255, 0), 2)
            cv2.circle(frame, center, 1, (0, 0, 255), -1)
            pupil_pixel_diameter = radius * 2

        pupil_size_mm = calculate_pupil_size(
            pupil_pixel_diameter, distance_mm, sensor_width_mm, resolution_width, focal_length_mm
        )
        if(pupil_size_mm>0):
            current_time = (cv2.getTickCount() - start_time) / cv2.getTickFrequency()
            time_stamps.append(current_time)
            pupil_sizes.append(pupil_size_mm)

        cv2.putText(frame, f"Pupil Size: {pupil_size_mm:.2f} mm", (10, 30),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 0), 2)

        # Fullscreen OpenCV preview
        cv2.namedWindow("Pupil Detection", cv2.WINDOW_NORMAL)
        cv2.setWindowProperty("Pupil Detection", cv2.WND_PROP_FULLSCREEN, cv2.WINDOW_FULLSCREEN)
        cv2.imshow("Pupil Detection", frame)

        if cv2.waitKey(1) & 0xFF in [ord('q'), 27] or cv2.getWindowProperty("Pupil Detection", cv2.WND_PROP_VISIBLE) < 1:
            stop_event.set()
            break

    cap.release()
    cv2.destroyAllWindows()

    # --- after metrics are computed ---
    metrics = (0,) * 7
    if time_stamps and any(ps > 0 for ps in pupil_sizes):
        print("Analyzing results...")
        metrics = analyze_pupil_metrics(time_stamps, pupil_sizes)
    else:
        print("Could not extract any valid pupil data from the video.")

    # ✅ Replace the old dict with table_rows
    m = _compute_phase_metrics(time_stamps, pupil_sizes)
    table_rows = [
        ["Min Size (mm)",            f"{m['min_size']:.3f}"],
        ["Max Size (mm)",            f"{m['max_size']:.3f}"],
        ["Percentage Change (%)",    f"{m['pct_change']:.2f}"],
        ["Dilation Time (s)",        f"{m['dilation_time']:.3f}"],
        ["Contraction Time (s)",     f"{m['contraction_time']:.3f}"],
        ["Dilation Speed (mm/s)",    f"{m['dilation_speed']:.3f}"],
        ["Contraction Speed (mm/s)", f"{m['contraction_speed']:.3f}"],
    ]

    # send back time series + sizes + table
    data_queue.put((time_stamps, pupil_sizes, table_rows))
    print("Video processing complete.")



if __name__ == '__main__':
    class DummyEvent:
        def is_set(self): return False
        def set(self): pass

    class DummyQueue:
        def put(self, data):
            print("Data put in dummy queue.")
            time_stamps, pupil_sizes, metrics = data
            if time_stamps:
                # Show separate Graph + Table windows in standalone mode
                plot_pupil_dynamics(
                    time_stamps, pupil_sizes, metrics,
                    save_path=None, eye='Left', show=True, return_fig=False
                )

    print("Running realtime.py in standalone test mode...")
    process_video_and_analyze(0, DummyQueue(), DummyEvent())
