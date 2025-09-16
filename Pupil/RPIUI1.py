import tkinter as tk
from tkinter import messagebox, font
import multiprocessing
import time
import os
import base64
import requests
import threading
from datetime import datetime

# ---------------- Mock hardware (for non-RPi dev) ----------------
try:
    import RPi.GPIO as GPIO
    import IR # Your IR script
except (ImportError, RuntimeError):
    print("Warning: RPi.GPIO or IR module not found. Using mock GPIO setup.")
    class MockGPIO:
        BCM = "bcm"
        IN = "in"
        PUD_UP = "pud_up"
        FALLING = "falling"
        def setmode(self, mode): pass
        def setup(self, pin, direction, pull_up_down=None): pass
        def add_event_detect(self, pin, edge, callback, bouncetime): pass
        def cleanup(self): print("Mock GPIO: Cleanup")
    GPIO = MockGPIO()
    class MockIR:
        def __init__(self): self.gpio_setup = False
        def setup(self): self.gpio_setup = True; print("Mock IR: Setup")
        def turn_on_ir(self): print("Mock IR: ON")
        def turn_off_ir(self): print("Mock IR: OFF")
        def blink_flash(self, duration): print(f"Mock Flash: Blinking for {duration}s")
        def cleanup(self): self.gpio_setup = False; print("Mock IR: Cleanup")
    IR = MockIR()

import realtime

# ---------------- Main App ----------------
class PupillometerApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Pupillometer")

        # Initialize the IR module instance
        self.ir_controller = IR.IRController()

        self.colors = {
            "bg_primary": "#FFFFFF",
            "bg_secondary": "#F0F4F8",
            "accent": "#007BFF",
            "text": "#212529",
            "text_light": "#FFFFFF",
            "highlight": "#BDE0FE",
            "disabled": "#a9a9a9"
        }
        self.fonts = {
            "header": font.Font(family="Helvetica", size=24, weight="bold"),
            "label": font.Font(family="Helvetica", size=14),
            "button": font.Font(family="Helvetica", size=16, weight="bold"),
            "entry": font.Font(family="Helvetica", size=14)
        }

        # --- Navigation and GPIO ---
        self.nav_map = {}
        self.focused_widget = None
        self.active_frame_widgets = []
        self.setup_gpio_controls()

        # --- Multiprocessing ---
        self.process = None
        self.data_queue = multiprocessing.Queue()
        self.stop_event = multiprocessing.Event()
        
        # --- Mock Patient Data ---
        self.patients = [
            {"id": 1, "name": "John Doe"},
            {"id": 2, "name": "Jane Smith"},
        ]

        # --- Session State Variables ---
        self.reset_session_state()

        # --- Frame Setup ---
        self.container = tk.Frame(root, bg=self.colors['bg_primary'])
        self.container.pack(fill="both", expand=True)
        self.container.grid_rowconfigure(0, weight=1)
        self.container.grid_columnconfigure(0, weight=1)

        self.frames = {}
        for F in (SelectPatientPage, AssessmentPage, AnalysisPage, InterimReportPage, FinalReportPage):
            frame = F(self.container, self)
            self.frames[F] = frame
            frame.grid(row=0, column=0, sticky="nsew")

        self.root.protocol("WM_DELETE_WINDOW", self.on_closing)
        self.show_frame(SelectPatientPage)

    def reset_session_state(self):
        """Resets all data related to a single patient test session."""
        print("Resetting session state.")
        self.current_patient = None
        self.current_eye = None # 'Left' or 'Right'
        self.last_analysis_result = None
        self.left_eye_results = None
        self.right_eye_results = None

    def setup_gpio_controls(self):
        # We only set up the navigation controls here.
        # The IR controls will be set up and cleaned up for each test.
        GPIO.setmode(GPIO.BCM)
        gpio_map = {5: 'up', 6: 'down', 20: 'left', 21: 'right', 26: 'select'}
        for pin, direction in gpio_map.items():
            GPIO.setup(pin, GPIO.IN, pull_up_down=GPIO.PUD_UP)
            GPIO.add_event_detect(pin, GPIO.FALLING,
                                  callback=lambda ch, dir=direction: self.handle_gpio_input(dir),
                                  bouncetime=300)

    def handle_gpio_input(self, direction):
        if direction == 'select':
            try:
                if realtime.close_plot(): return
            except Exception: pass
            self.select_widget()
        else:
            self.navigate(direction)

    def highlight_widget(self):
        for widget in self.active_frame_widgets:
            is_focused = widget == self.focused_widget
            if isinstance(widget, tk.Button):
                current_bg = widget.cget('bg')
                default_bg = self.colors['accent'] if widget.cget('state') == 'normal' else self.colors['disabled']
                widget.config(bg=self.colors['highlight'] if is_focused else default_bg)

    def navigate(self, direction):
        if not self.focused_widget or not self.nav_map:
            if self.active_frame_widgets:
                self.focused_widget = self.active_frame_widgets[0]
        elif self.focused_widget in self.nav_map:
            nav_options = self.nav_map[self.focused_widget]
            if direction in nav_options:
                next_widget = nav_options[direction]
                if next_widget.cget('state') != 'disabled':
                    self.focused_widget = next_widget
        self.highlight_widget()
        if self.focused_widget:
            self.focused_widget.focus_set()

    def select_widget(self):
        if self.focused_widget and hasattr(self.focused_widget, 'invoke'):
            self.focused_widget.invoke()

    def show_frame(self, page_class):
        frame = self.frames[page_class]
        if hasattr(frame, "update_content"):
            frame.update_content()
            
        frame.tkraise()
        self.nav_map = frame.get_nav_map()
        self.active_frame_widgets = frame.get_nav_widgets()
        
        self.focused_widget = next((w for w in self.active_frame_widgets if w.cget('state') != 'disabled'), None)
        
        self.highlight_widget()
        if self.focused_widget:
            self.focused_widget.focus_set()

    # ------ New Test Flow ------
    def select_patient(self, patient):
        """Starts a new session for the selected patient."""
        self.reset_session_state()
        self.current_patient = patient
        print(f"Selected patient: {patient['name']}")
        self.show_frame(AssessmentPage)
    
    def go_home(self):
        """Returns to the patient selection screen, clearing any active session."""
        self.reset_session_state()
        self.show_frame(SelectPatientPage)

    def start_realtime(self, eye):
        if self.process is not None and self.process.is_alive():
            messagebox.showwarning("Busy", "An analysis process is already running.")
            return

        self.current_eye = eye
        print(f"Starting assessment for {eye} eye.")
        self.show_frame(AnalysisPage)

        # *** MODIFICATION: Setup IR and run sequence in a thread ***
        def ir_and_process_sequence():
            # 1. Setup IR pins for this specific test
            self.ir_controller.setup()
            
            # 2. Run the light sequence
            self.ir_controller.turn_on_ir()
            time.sleep(3)
            self.ir_controller.blink_flash(1.0)
            
            # 3. The process runs for ~5 more seconds. The lights will be turned off in stop_realtime.

        threading.Thread(target=ir_and_process_sequence, daemon=True).start()

        self.stop_event.clear()
        self.process = multiprocessing.Process(
            target=realtime.process_video_and_analyze,
            args=(0, self.data_queue, self.stop_event)
        )
        self.process.start()
        # Wait 9 seconds for the process to complete, then trigger the stop sequence
        self.root.after(9000, self.stop_realtime)
        # Start checking for completion
        self.root.after(100, self.check_process)

    def stop_realtime(self):
        if self.process and self.process.is_alive():
            print("Stop signal sent to analysis process.")
            self.frames[AnalysisPage].label.config(text="Stopping... Please wait.")
            self.stop_event.set()
        
        # *** MODIFICATION: Always turn off lights and clean up IR GPIO pins ***
        # This is the key change. This block now runs every time a test is stopped,
        # ensuring the GPIO pins are free for the next test.
        try:
            print("Turning off IR and cleaning up IR GPIO pins.")
            self.ir_controller.turn_off_ir()
            self.ir_controller.cleanup()
        except Exception as e:
            print(f"Error during IR cleanup: {e}")

    def check_process(self):
        if not self.process or not self.process.is_alive():
            if self.process:
                self.process.join()
                self.process = None
                try:
                    time_stamps, pupil_sizes, metrics = self.data_queue.get(timeout=1)
                    if time_stamps and pupil_sizes:
                        self.last_analysis_result = {
                            "timestamps": time_stamps, "sizes": pupil_sizes, "metrics": metrics
                        }
                        print(f"Data received for {self.current_eye} eye.")
                    else:
                        self.last_analysis_result = None
                        messagebox.showinfo("Result", "No valid pupil data was collected.")
                except Exception as e:
                    print(f"Could not retrieve data from queue: {e}")
                    self.last_analysis_result = None
                    messagebox.showwarning("Warning", "No data was collected from the analysis.")
                
                self.show_frame(InterimReportPage)
        else:
            self.root.after(100, self.check_process)
            
    def save_and_continue(self):
        """Saves the interim result and decides where to go next."""
        if not self.last_analysis_result:
            messagebox.showerror("Error", "No result to save.")
            self.show_frame(AssessmentPage)
            return

        if self.current_eye == 'Left':
            self.left_eye_results = self.last_analysis_result
            print("Saved Left eye results.")
        elif self.current_eye == 'Right':
            self.right_eye_results = self.last_analysis_result
            print("Saved Right eye results.")
        
        self.last_analysis_result = None

        if self.left_eye_results and self.right_eye_results:
            print("Both eyes tested. Showing final report.")
            self.show_frame(FinalReportPage)
        else:
            print("One eye tested. Returning to assessment page.")
            self.show_frame(AssessmentPage)

    def upload_final_report(self):
        """Generates plots for both eyes, saves them, and uploads them."""
        # This function remains unchanged
        if not self.left_eye_results or not self.right_eye_results:
            messagebox.showwarning("Report", "Missing data for one or both eyes.")
            return

        save_dir = os.path.expanduser("~/pupil_plots")
        os.makedirs(save_dir, exist_ok=True)
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')

        results_to_process = {"Left": self.left_eye_results, "Right": self.right_eye_results}
        
        for eye, results in results_to_process.items():
            filename = f"pupil_plot_{self.current_patient['name'].replace(' ','_')}_{eye}_{timestamp}.png"
            save_path = os.path.join(save_dir, filename)
            results['save_path'] = save_path

            try:
                print(f"Generating plot for {eye} eye at {save_path}")
                realtime.plot_pupil_dynamics(
                    results['timestamps'], results['sizes'], results['metrics'], save_path=save_path
                )
                
                def _uploader(path=save_path):
                    try:
                        resp = send_report_image(path)
                        print(f"Upload response for {os.path.basename(path)}:", resp)
                    except Exception as e:
                        print(f"Failed to upload report {os.path.basename(path)}:", e)

                threading.Thread(target=_uploader, daemon=True).start()

            except Exception as e:
                print(f"Error while processing report for {eye} eye: {e}")
                messagebox.showerror("Report Error", f"Failed to generate or upload the plot for {eye} eye.")
                return
        
        self.frames[FinalReportPage].show_notice("Reports for both eyes have been generated and are uploading.")
        self.frames[FinalReportPage].update_content()


    def on_closing(self):
        # General GPIO cleanup for navigation buttons
        try:
            GPIO.cleanup()
        except Exception as e:
            print(f"Error during final GPIO cleanup: {e}")
            
        if self.process and self.process.is_alive():
            self.stop_event.set() # Signal the process to stop
            messagebox.showinfo("Pupillometer", "Analysis stopping. The app will close.")
            self.root.after(1000, self.root.destroy)
        else:
            self.root.destroy()

# The rest of the classes (BaseFrame, SelectPatientPage, AssessmentPage, etc.)
# do not need to be changed. They are omitted here for brevity but should
# be kept in your file exactly as they were in the previous version.

# Assume the other Frame classes are here and are unchanged...
# ---------------- Base Frame ----------------
class BaseFrame(tk.Frame):
    def __init__(self, parent, controller):
        super().__init__(parent, bg=controller.colors['bg_primary'])
        self.controller = controller
        self.nav_widgets = []
        self.nav_map = {}

    def get_nav_widgets(self): return self.nav_widgets
    def get_nav_map(self): return self.nav_map

# ---------------- New Pages ----------------
class SelectPatientPage(BaseFrame):
    def __init__(self, parent, controller):
        super().__init__(parent, controller)
        
        # --- Title ---
        tk.Label(self, text="Select Patient", font=controller.fonts['header'], bg=self.cget('bg')).pack(pady=(40, 20))

        # --- Patient List Frame (to be populated) ---
        self.patient_frame = tk.Frame(self, bg=self.cget('bg'))
        # Use fill and expand to make sure it takes available space, pushing the bottom_frame down
        self.patient_frame.pack(pady=20, fill="both", expand=True)

        # --- Bottom Frame for Action Buttons ---
        bottom_frame = tk.Frame(self, bg=self.cget('bg'))
        bottom_frame.pack(side="bottom", fill="x", anchor="s", pady=20, padx=20)

        # --- Refresh Button (New) ---
        self.refresh_btn = tk.Button(bottom_frame, text="Refresh", font=controller.fonts['button'],
                                     bg=controller.colors['accent'], fg=controller.colors['text_light'],
                                     width=10, command=self.refresh_patient_list)
        self.refresh_btn.pack(side=tk.LEFT) # Pack to the left of the bottom frame

        self.update_content()

    def refresh_patient_list(self):
        """Refreshes the list of patients."""
        print("Refreshing patient list...")
        # In a real app, you would fetch new data from a server here.
        # For now, we just rebuild the list from the existing data.
        self.update_content()
        # Provide feedback to the user
        self.show_notice("Patient list has been updated.")

    def update_content(self):
        """
        Clears and repopulates the patient list. Also rebuilds the GPIO navigation map.
        """
        # Clear existing patient buttons from the frame
        for widget in self.patient_frame.winfo_children():
            widget.destroy()
        
        # Reset navigation lists before rebuilding
        self.nav_widgets = []
        self.nav_map = {}

        # Create buttons for each patient
        patient_buttons = []
        for patient in self.controller.patients:
            btn = tk.Button(self.patient_frame, text=patient['name'], font=self.controller.fonts['button'],
                            bg=self.controller.colors['accent'], fg=self.controller.colors['text_light'],
                            width=25, command=lambda p=patient: self.controller.select_patient(p))
            btn.pack(pady=10, ipady=8)
            patient_buttons.append(btn)
        
        # Add patient buttons to navigation list first
        self.nav_widgets.extend(patient_buttons)
        # Add the refresh button to the end of the navigation list
        self.nav_widgets.append(self.refresh_btn)

        # --- Update Navigation Map ---
        # Create vertical navigation links for the patient list
        for i, widget in enumerate(patient_buttons):
            self.nav_map[widget] = {}
            if i > 0:
                self.nav_map[widget]['up'] = patient_buttons[i-1]
            # The 'down' key navigates to the next patient or to the refresh button
            if i < len(patient_buttons) - 1:
                self.nav_map[widget]['down'] = patient_buttons[i+1]
            else:
                self.nav_map[widget]['down'] = self.refresh_btn

        # Create navigation links for the refresh button
        if patient_buttons:
            # 'up' from refresh button goes to the last patient button
            self.nav_map[self.refresh_btn] = {'up': patient_buttons[-1]}
        else:
            # If there are no patients, the refresh button has nowhere to navigate to
            self.nav_map[self.refresh_btn] = {}

        def _build_notice(self):
            """Create a dismissible in-UI notice with an OK button that works with physical buttons."""
            if hasattr(self, "notice_frame"):
                return
            self.notice_frame = tk.Frame(self, bg=self.controller.colors['bg_secondary'], bd=2, relief="ridge")
            self.notice_label = tk.Label(self.notice_frame, text="", font=self.controller.fonts['label'], bg=self.controller.colors['bg_secondary'])
            self.notice_label.pack(padx=20, pady=(16, 8))
            self.notice_ok = tk.Button(self.notice_frame, text="OK", font=self.controller.fonts['button'],
                                       bg=self.controller.colors['accent'], fg=self.controller.colors['text_light'],
                                       width=8, command=self.hide_notice)
            self.notice_ok.pack(pady=(0, 16))

        def show_notice(self, text):
            self._build_notice()
            self.notice_label.config(text=text)
            # Place centered overlay
            self.notice_frame.place(relx=0.5, rely=0.15, anchor="n")
            # Override navigation so only OK is focusable
            self._prev_nav_widgets = list(self.nav_widgets)
            self._prev_nav_map = dict(self.nav_map)
            self.nav_widgets = [self.notice_ok]
            self.nav_map = { self.notice_ok: {} }
            # Push focus to OK and refresh controller's focus map
            self.controller.nav_map = self.get_nav_map()
            self.controller.active_frame_widgets = self.get_nav_widgets()
            self.controller.focused_widget = self.notice_ok
            self.controller.highlight_widget()
            self.notice_ok.focus_set()

        def hide_notice(self):
            if hasattr(self, "notice_frame"):
                self.notice_frame.place_forget()
            # Restore previous navigation
            if hasattr(self, "_prev_nav_widgets"):
                self.nav_widgets = self._prev_nav_widgets
            if hasattr(self, "_prev_nav_map"):
                self.nav_map = self._prev_nav_map
            # Restore controller maps and set focus to first widget
            self.controller.nav_map = self.get_nav_map()
            self.controller.active_frame_widgets = self.get_nav_widgets()
            self.controller.focused_widget = next((w for w in self.nav_widgets if w.cget('state') != 'disabled'), None)
            self.controller.highlight_widget()
            if self.controller.focused_widget:
                self.controller.focused_widget.focus_set()


class AssessmentPage(BaseFrame):
    def __init__(self, parent, controller):
        super().__init__(parent, controller)
        self.patient_name_label = tk.Label(self, text="", font=controller.fonts['header'], bg=self.cget('bg'))
        self.patient_name_label.pack(pady=(80, 10))

        tk.Label(self, text="Select eye for Pupillometer Test", font=controller.fonts['label'], bg=self.cget('bg')).pack(pady=(10, 40))

        button_frame = tk.Frame(self, bg=self.cget('bg'))
        button_frame.pack(pady=10)

        self.left_btn = tk.Button(button_frame, text="Left Eye", font=controller.fonts['button'],
                                  bg=controller.colors['accent'], fg=controller.colors['text_light'],
                                  width=12, height=2, command=lambda: controller.start_realtime("Left"))
        self.right_btn = tk.Button(button_frame, text="Right Eye", font=controller.fonts['button'],
                                   bg=controller.colors['accent'], fg=controller.colors['text_light'],
                                   width=12, height=2, command=lambda: controller.start_realtime("Right"))
        
        self.left_btn.pack(side=tk.LEFT, padx=20, ipady=10)
        self.right_btn.pack(side=tk.RIGHT, padx=20, ipady=10)

        self.back_btn = tk.Button(self, text="Back to Patient List", font=controller.fonts['button'],
                                  bg=controller.colors['accent'], fg=controller.colors['text_light'],
                                  width=25, height=2, command=controller.go_home)
        self.back_btn.pack(pady=30, ipady=5)

        self.nav_widgets = [self.left_btn, self.right_btn, self.back_btn]
        self.nav_map = {
            self.left_btn:  {'right': self.right_btn, 'down': self.back_btn},
            self.right_btn: {'left': self.left_btn, 'down': self.back_btn},
            self.back_btn:  {'up': self.left_btn}
        }

    def update_content(self):
        patient_name = self.controller.current_patient['name'] if self.controller.current_patient else "No Patient"
        self.patient_name_label.config(text=f"Patient: {patient_name}")
        
        if self.controller.left_eye_results:
            self.left_btn.config(state='disabled', bg=self.controller.colors['disabled'], text="Left Eye (Done)")
        else:
            self.left_btn.config(state='normal', bg=self.controller.colors['accent'], text="Left Eye")

        if self.controller.right_eye_results:
            self.right_btn.config(state='disabled', bg=self.controller.colors['disabled'], text="Right Eye (Done)")
        else:
            self.right_btn.config(state='normal', bg=self.controller.colors['accent'], text="Right Eye")


class AnalysisPage(BaseFrame):
    def __init__(self, parent, controller):
        super().__init__(parent, controller)
        self.label = tk.Label(self, text="Analysis running...", font=controller.fonts['header'], bg=self.cget('bg'))
        self.label.pack(pady=(150, 60), expand=True)
        self.stop_btn = tk.Button(self, text="STOP", font=controller.fonts['button'],
                                  bg="#DC3545", fg=controller.colors['text_light'],
                                  width=20, height=2, command=controller.stop_realtime)
        self.stop_btn.pack(pady=20, ipady=10)

        self.nav_widgets = [self.stop_btn]
        self.nav_map = { self.stop_btn: {} }


class InterimReportPage(BaseFrame):
    def __init__(self, parent, controller):
        super().__init__(parent, controller)
        self.title_label = tk.Label(self, text="Interim Report", font=controller.fonts['header'], bg=self.cget('bg'))
        self.title_label.pack(pady=30)

        self.metrics_label = tk.Label(self, text="", font=controller.fonts['label'], justify=tk.LEFT, bg=self.cget('bg'))
        self.metrics_label.pack(pady=10, fill="x", padx=20)

        self.info_label = tk.Label(self, text="", font=("Helvetica", 12, "italic"), justify=tk.LEFT, bg=self.cget('bg'))
        self.info_label.pack(pady=20, fill="x", padx=20)

        button_frame = tk.Frame(self, bg=self.cget('bg'))
        button_frame.pack(pady=40)

        retake_btn = tk.Button(button_frame, text="Retake", font=controller.fonts['button'],
                               bg=controller.colors['accent'], fg=controller.colors['text_light'],
                               width=15, height=2, command=lambda: controller.show_frame(AssessmentPage))
        
        save_btn = tk.Button(button_frame, text="Save & Continue", font=controller.fonts['button'],
                             bg=controller.colors['accent'], fg=controller.colors['text_light'],
                             width=15, height=2, command=controller.save_and_continue)

        retake_btn.pack(side=tk.LEFT, padx=20, ipady=5)
        save_btn.pack(side=tk.RIGHT, padx=20, ipady=5)
        
        self.nav_widgets = [retake_btn, save_btn]
        self.nav_map = {
            retake_btn: {'right': save_btn},
            save_btn:   {'left': retake_btn}
        }

    def update_content(self):
        eye = self.controller.current_eye
        result = self.controller.last_analysis_result
        self.title_label.config(text=f"Interim Report ({eye} Eye)")
        
        if result and result['metrics']:
            metrics_text = "\n".join([f"{key.replace('_', ' ').title()}: {value:.2f}" for key, value in result['metrics'].items()])
            self.metrics_label.config(text=metrics_text)
            self.info_label.config(text="Press 'Save & Continue' to accept this result.")
        else:
            self.metrics_label.config(text="No valid metrics were calculated.")
            self.info_label.config(text="Press 'Retake' to try again.")


class FinalReportPage(BaseFrame):
    def __init__(self, parent, controller):
        super().__init__(parent, controller)
        tk.Label(self, text="Final Analysis Report", font=controller.fonts['header'], bg=self.cget('bg')).pack(pady=20)
        
        reports_frame = tk.Frame(self, bg=self.cget('bg'))
        reports_frame.pack(pady=10, fill="both", expand=True)
        reports_frame.columnconfigure(0, weight=1)
        reports_frame.columnconfigure(1, weight=1)

        left_frame = tk.Frame(reports_frame, bg=self.cget('bg'), bd=1, relief="solid")
        left_frame.grid(row=0, column=0, padx=10, pady=5, sticky="nsew")
        tk.Label(left_frame, text="Left Eye Results", font=controller.fonts['label'], bg=self.cget('bg')).pack(pady=5)
        self.left_metrics_label = tk.Label(left_frame, text="", font=controller.fonts['label'], justify=tk.LEFT, bg=self.cget('bg'))
        self.left_metrics_label.pack(pady=10, padx=10)
        self.left_path_label = tk.Label(left_frame, text="", font=("Helvetica", 10, "italic"), wraplength=250, bg=self.cget('bg'))
        self.left_path_label.pack(pady=5, padx=10)
        
        right_frame = tk.Frame(reports_frame, bg=self.cget('bg'), bd=1, relief="solid")
        right_frame.grid(row=0, column=1, padx=10, pady=5, sticky="nsew")
        tk.Label(right_frame, text="Right Eye Results", font=controller.fonts['label'], bg=self.cget('bg')).pack(pady=5)
        self.right_metrics_label = tk.Label(right_frame, text="", font=controller.fonts['label'], justify=tk.LEFT, bg=self.cget('bg'))
        self.right_metrics_label.pack(pady=10, padx=10)
        self.right_path_label = tk.Label(right_frame, text="", font=("Helvetica", 10, "italic"), wraplength=250, bg=self.cget('bg'))
        self.right_path_label.pack(pady=5, padx=10)

        button_frame = tk.Frame(self, bg=self.cget('bg'))
        button_frame.pack(pady=20, side="bottom")

        home_btn = tk.Button(button_frame, text="Home", font=controller.fonts['button'],
                             bg=controller.colors['accent'], fg=controller.colors['text_light'],
                             width=12, height=2, command=controller.go_home)
        
        upload_btn = tk.Button(button_frame, text="Upload", font=controller.fonts['button'],
                               bg=controller.colors['accent'], fg=controller.colors['text_light'],
                               width=12, height=2, command=controller.upload_final_report)

        home_btn.pack(side=tk.LEFT, padx=15, ipady=5)
        upload_btn.pack(side=tk.LEFT, padx=15, ipady=5)

        self.nav_widgets = [home_btn, upload_btn]
        self.nav_map = {
            home_btn:   {'right': upload_btn},
            upload_btn: {'left': home_btn}
        }

    def update_content(self):
        if self.controller.left_eye_results:
            metrics_text = "\n".join([f"{k.replace('_', ' ').title()}: {v:.2f}" for k, v in self.controller.left_eye_results['metrics'].items()])
            self.left_metrics_label.config(text=metrics_text)
            path = self.controller.left_eye_results.get('save_path', 'Not generated yet.')
            self.left_path_label.config(text=f"Plot: {os.path.basename(path)}")
        
        if self.controller.right_eye_results:
            metrics_text = "\n".join([f"{k.replace('_', ' ').title()}: {v:.2f}" for k, v in self.controller.right_eye_results['metrics'].items()])
            self.right_metrics_label.config(text=metrics_text)
            path = self.controller.right_eye_results.get('save_path', 'Not generated yet.')
            self.right_path_label.config(text=f"Plot: {os.path.basename(path)}")

# ---------------- Uploader helper ----------------
def send_report_image(path, server_url="http://192.168.0.139:3000/api/store_report"):
    if not os.path.exists(path):
        raise FileNotFoundError(f"Image not found: {path}")
    with open(path, "rb") as f:
        b64 = base64.b64encode(f.read()).decode("ascii")
    payload = {"image": f"data:image/png;base64,{b64}"}
    r = requests.post(server_url, json=payload, timeout=10)
    r.raise_for_status()
    try:
        return r.json()
    except Exception:
        return {"status": "ok", "http_status": r.status_code}


# ---------------- Main ----------------
if __name__ == "__main__":
    multiprocessing.freeze_support()
    root = tk.Tk()
    root.attributes('-fullscreen', True)
    root.bind("<Escape>", lambda e: root.attributes("-fullscreen", False))
    app = PupillometerApp(root)
    root.mainloop()
