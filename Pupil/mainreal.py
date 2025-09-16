import tkinter as tk
from tkinter import messagebox
import multiprocessing
import threading
import time
import IR  # Your GPIO control script
import realtime  # Your realtime processing script
from realtime import plot_pupil_dynamics  # Import the specific plotting function
import os
from datetime import datetime


class PupillometerApp:
    """
    A Tkinter GUI application to control a pupillometry analysis process.
    It starts and stops a background process that analyzes a video stream
    for pupil size and plots the results upon completion.
    """
    def __init__(self, root):
        self.root = root
        self.root.title("Pupillometer")
        self.root.geometry("300x200")

        # --- Process Management ---
        self.process = None
        self.data_queue = multiprocessing.Queue()
        self.stop_event = multiprocessing.Event()

        # --- UI Widgets ---
        self.label = tk.Label(root, text="Click START to begin analysis", font=("Arial", 12))
        self.label.pack(pady=10)

        self.start_btn = tk.Button(root, text="START", font=("Arial", 16), command=self.start_realtime)
        self.start_btn.pack(pady=10)

        self.stop_btn = tk.Button(root, text="STOP", font=("Arial", 16), command=self.stop_realtime, state=tk.DISABLED)
        self.stop_btn.pack(pady=10)
        
        # Handle window closing gracefully
        self.root.protocol("WM_DELETE_WINDOW", self.on_closing)

    def start_realtime(self):
        """Starts the IR LEDs and the background video analysis process."""
        if self.process is None or not self.process.is_alive():
            self.label.config(text="Analysis running...")
            self.start_btn.config(state=tk.DISABLED)
            self.stop_btn.config(state=tk.NORMAL)
            
            # --- IR LED Control in a separate thread to not freeze the GUI ---
            def ir_sequence():
                print("IR LED ON")
                IR.turn_on_ir()
                print("Waiting 3 seconds before flash")
                time.sleep(3)
                print("Flashing...")
                IR.blink_flash(1.0)
            
            threading.Thread(target=ir_sequence, daemon=True).start()

            # --- Start the main analysis process ---
            self.stop_event.clear()
            self.process = multiprocessing.Process(
                target=realtime.process_video_and_analyze, 
                args=(0, self.data_queue, self.stop_event)  # 0 for default webcam
            )
            self.process.start()
            
            #Auto-stop after 9 seconds
            self.root.after(9000,self.stop_realtime)
            
            # Periodically check if the process has finished
            self.root.after(100, self.check_process)

    def stop_realtime(self):
        """Signals the background process to stop and turns off IR LEDs."""
        if self.process is not None and self.process.is_alive():
            self.label.config(text="Stopping... Please wait.")
            self.stop_event.set()  # Signal the process to stop

            # --- Turn OFF IR LEDs ---
            try:
                print("Turning OFF IR")
                IR.turn_off_ir()
                IR.cleanup()
            except Exception as e:
                print(f"Error while turning off IR: {e}")

    
    def check_process(self):
        """
        Checks if the background process has completed. If so, it retrieves
        the data and saves the plot instead of displaying it.
        """
        if not self.process.is_alive():
            self.process.join()  # Clean up the process resources

            try:
                # Retrieve all the data from the queue
                time_stamps, pupil_sizes, metrics = self.data_queue.get(timeout=5)
                print(f"Received {len(pupil_sizes)} measurements from realtime process.")

                if time_stamps and any(ps > 0 for ps in pupil_sizes):
                    # ✅ Define save directory and filename
                    save_dir = os.path.expanduser("~/pupil_plots")
                    os.makedirs(save_dir, exist_ok=True)
                    filename = f"pupil_plot_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png"
                    save_path = os.path.join(save_dir, filename)

                    # ✅ Save the plot instead of showing it
                    plot_pupil_dynamics(time_stamps, pupil_sizes, metrics, save_path=save_path)

                    # ✅ Notify user where the plot is saved
                    messagebox.showinfo("Result", f"Plot saved successfully to:\n{save_path}")
                else:
                    messagebox.showinfo("Result", "No valid pupil data was collected to generate a plot.")

            except Exception as e:
                print(f"Could not retrieve data from queue: {e}")
                messagebox.showwarning("Warning", "No data was collected from the analysis.")

            self.reset_ui()
        else:
            # Process is still running, check again after 100ms
            self.root.after(100, self.check_process)

    def reset_ui(self):
        """Resets the UI to its initial state."""
        self.label.config(text="Click START to begin analysis")
        self.start_btn.config(state=tk.NORMAL)
        self.stop_btn.config(state=tk.DISABLED)
        self.process = None

    def on_closing(self):
        """Handles the event of the application window being closed."""
        if self.process is not None and self.process.is_alive():
            self.stop_realtime()
            messagebox.showinfo("Pupillometer", "Analysis is stopping. The application will close shortly.")
            # Give the process time to stop before destroying the window
            self.root.after(1000, self.root.destroy)
        else:
            # If no process is running, close immediately
            self.root.destroy()

if __name__ == "__main__":
    # freeze_support() is essential for creating executables on Windows
    multiprocessing.freeze_support()  
    root = tk.Tk()
    app = PupillometerApp(root)
    root.mainloop()
