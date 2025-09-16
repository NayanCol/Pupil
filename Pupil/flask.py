import tkinter as tk
from tkinter import messagebox, font
import multiprocessing
import threading
import time
import os
from datetime import datetime
import requests # <-- ADDED: For making HTTP requests

# (Keep the rest of the existing mock imports and setup as is)
# ...
try:
    import RPi.GPIO as GPIO
    import IR
except (ImportError, RuntimeError):
    print("Warning: RPi.GPIO or IR module not found. Using mock GPIO setup.")
    # --- Mock GPIO for testing on non-RPi systems ---
    class MockGPIO:
        BCM = "bcm"
        IN = "in"
        PUD_UP = "pud_up"
        FALLING = "falling"
        def setmode(self, mode): pass
        def setup(self, pin, direction, pull_up_down=None): pass
        def add_event_detect(self, pin, edge, callback, bouncetime): pass
        def cleanup(self): pass
    GPIO = MockGPIO()
    # --- Mock IR module ---
    class MockIR:
        def turn_on_ir(self): print("Mock IR: ON")
        def turn_off_ir(self): print("Mock IR: OFF")
        def blink_flash(self, duration): print(f"Mock Flash: Blinking for {duration}s")
        def cleanup(self): print("Mock IR: Cleanup")
    IR = MockIR()

import realtime

# --- Main Application ---
class PupillometerApp:
    # (Keep the __init__ method and other class methods as they are)
    # ...
    def __init__(self, root):
        self.root = root
        self.root.title("Pupillometer")
        # --- Color and Font Scheme ---
        self.colors = {
            "bg_primary": "#FFFFFF",
            "bg_secondary": "#F0F4F8",
            "accent": "#007BFF",
            "text": "#212529",
            "text_light": "#FFFFFF",
            "highlight": "#BDE0FE"
        }
        self.fonts = {
            "header": font.Font(family="Helvetica", size=24, weight="bold"),
            "label": font.Font(family="Helvetica", size=14),
            "button": font.Font(family="Helvetica", size=16, weight="bold"),
            "entry": font.Font(family="Helvetica", size=14)
        }

        self.nav_map = {}
        self.focused_widget = None
        self.active_frame_widgets = []
        self.setup_gpio_controls()

        self.process = None
        self.data_queue = multiprocessing.Queue()
        self.stop_event = multiprocessing.Event()

        # cached results for plotting on demand
        self.last_time_stamps = None
        self.last_pupil_sizes = None
        self.metrics = None
        self.last_save_path = None

        self.container = tk.Frame(root, bg=self.colors['bg_primary'])
        self.container.pack(fill="both", expand=True)
        self.container.grid_rowconfigure(0, weight=1)
        self.container.grid_columnconfigure(0, weight=1)

        self.frames = {}
        # --- Updated list of all pages in the new flow ---
        for F in (LoginPage, CreateAccountPage, OTPPage, HomePage, AddPatientPage, AssessmentPage, AnalysisPage, ReportPage):
            frame = F(self.container, self)
            self.frames[F] = frame
            frame.grid(row=0, column=0, sticky="nsew")

        # --- Navigation history stack for Back button ---
        self.history = []

        self.root.protocol("WM_DELETE_WINDOW", self.on_closing)
        self.show_frame(LoginPage) # Start with the new Login Page

    def setup_gpio_controls(self):
        GPIO.setmode(GPIO.BCM)
        gpio_map = {5: 'up', 6: 'down', 20: 'left', 21: 'right', 26: 'select'}
        for pin, direction in gpio_map.items():
            GPIO.setup(pin, GPIO.IN, pull_up_down=GPIO.PUD_UP)
            GPIO.add_event_detect(pin, GPIO.FALLING,
                                  callback=lambda ch, dir=direction: self.handle_gpio_input(dir),
                                  bouncetime=300)

    def handle_gpio_input(self, direction):
        if direction == 'select':
            # First, try to close any open plot window
            try:
                if realtime.close_plot():
                    return  # graph closed; don't also click a widget
            except Exception:
                pass
            # Otherwise behave like a normal "select"
            self.select_widget()
        else:
            self.navigate(direction)

    def highlight_widget(self):
        for widget in self.active_frame_widgets:
            is_focused = widget == self.focused_widget
            if isinstance(widget, tk.Button):
                widget.config(bg=self.colors['highlight'] if is_focused else self.colors['accent'])
            elif isinstance(widget, tk.Entry):
                widget.config(bg=self.colors['highlight'] if is_focused else self.colors['bg_primary'])

    def navigate(self, direction):
        if not self.focused_widget or not self.nav_map:
            if self.active_frame_widgets:
                self.focused_widget = self.active_frame_widgets[0]
        elif self.focused_widget in self.nav_map:
            nav_options = self.nav_map[self.focused_widget]
            if direction in nav_options:
                self.focused_widget = nav_options[direction]

        self.highlight_widget()
        if self.focused_widget:
            self.focused_widget.focus_set()

    def select_widget(self):
        if self.focused_widget and hasattr(self.focused_widget, 'invoke'):
            self.focused_widget.invoke()

    # --- Updated to record history; supports skipping history when going back ---
    def show_frame(self, page_class, *, record_history=True):
        frame = self.frames[page_class]
        if page_class == ReportPage and hasattr(self, 'metrics'):
            frame.update_report()

        # record navigation history
        if record_history:
            if not self.history or self.history[-1] is not page_class:
                self.history.append(page_class)

        frame.tkraise()
        # --- Reset and update navigation for the new frame ---
        self.nav_map = frame.get_nav_map()
        self.active_frame_widgets = frame.get_nav_widgets()
        if self.active_frame_widgets:
            self.focused_widget = self.active_frame_widgets[0]
            self.focused_widget.focus_set()
        else:
            self.focused_widget = None
        self.highlight_widget()

    # --- Back action: go to previous page if available ---
    def go_back(self):
        if len(self.history) >= 2:
            self.history.pop()  # remove current
            previous = self.history[-1]
            self.show_frame(previous, record_history=False)
        else:
            self.show_frame(HomePage, record_history=False)

    def start_realtime(self, eye):
        if self.process is None or not self.process.is_alive():
            print(f"Starting assessment for {eye} eye.")
            self.show_frame(AnalysisPage)

            def ir_sequence():
                IR.turn_on_ir()
                time.sleep(3)
                IR.blink_flash(1.0)

            threading.Thread(target=ir_sequence, daemon=True).start()

            self.stop_event.clear()
            self.process = multiprocessing.Process(
                target=realtime.process_video_and_analyze,
                args=(0, self.data_queue, self.stop_event)
            )
            self.process.start()
            self.root.after(9000, self.stop_realtime)
            self.root.after(100, self.check_process)

    def stop_realtime(self):
        if self.process and self.process.is_alive():
            print("Stop signal sent to analysis process.")
            self.frames[AnalysisPage].label.config(text="Stopping... Please wait.")
            self.stop_event.set()
            try:
                IR.turn_off_ir()
                IR.cleanup()
            except Exception as e:
                print(f"Error turning off IR: {e}")

    def check_process(self):
        if self.process and not self.process.is_alive():
            self.process.join()
            self.process = None
            try:
                time_stamps, pupil_sizes, self.metrics = self.data_queue.get(timeout=1)
                # Cache data for on-demand plotting
                self.last_time_stamps = time_stamps
                self.last_pupil_sizes = pupil_sizes

                if time_stamps and pupil_sizes:
                    # Don't plot here anymore — only when REPORT is pressed
                    self.last_save_path = "(not saved yet — press REPORT to generate)"
                else:
                    self.metrics = None
                    self.last_save_path = "No plot will be generated."
                    messagebox.showinfo("Result", "No valid pupil data was collected.")
            except Exception as e:
                print(f"Could not retrieve data from queue: {e}")
                self.metrics = None
                self.last_time_stamps = None
                self.last_pupil_sizes = None
                self.last_save_path = "No plot was generated due to an error."
                messagebox.showwarning("Warning", "No data was collected from the analysis.")
            # Go to Report page to see metrics & show REPORT button
            self.show_frame(ReportPage)
        else:
            self.root.after(100, self.check_process)


    def _send_plot_to_server_task(self, file_path):
        """
        Handles sending the plot image to the server in a non-blocking thread.
        """
        # --- IMPORTANT: Replace with your actual server URL ---
        SERVER_URL = "http://your-server-endpoint.com/upload"

        try:
            with open(file_path, 'rb') as f:
                files = {'plot': (os.path.basename(file_path), f, 'image/png')}
                
                # You can add other patient data to the request here
                # patient_data = {
                #     'patient_name': 'John Doe',
                #     'abha_id': '12345'
                # }
                # response = requests.post(SERVER_URL, files=files, data=patient_data, timeout=10)

                response = requests.post(SERVER_URL, files=files, timeout=15)
                
            response.raise_for_status()  # Raises an exception for bad status codes (4xx or 5xx)
            
            print(f"Successfully uploaded plot to server. Server response: {response.text}")
            # Optionally, show a success message to the user
            # messagebox.showinfo("Upload", "Plot successfully sent to the server.")

        except requests.exceptions.RequestException as e:
            print(f"Error sending plot to server: {e}")
            # Optionally, show an error message
            # messagebox.showerror("Upload Error", f"Failed to send plot to server: {e}")
        except FileNotFoundError:
            print(f"Error: Could not find the plot file at {file_path} to send.")


    def show_report(self):
        """Open the plot, save it, and send it to the server."""
        if not self.last_time_stamps or not self.last_pupil_sizes or not self.metrics:
            messagebox.showwarning("Report", "No data available to plot.")
            return

        save_dir = os.path.expanduser("~/pupil_plots")
        os.makedirs(save_dir, exist_ok=True)
        filename = f"pupil_plot_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png"
        self.last_save_path = os.path.join(save_dir, filename)

        try:
            # 1. Generate and save the plot locally
            realtime.plot_pupil_dynamics(
                self.last_time_stamps, self.last_pupil_sizes, self.metrics, save_path=self.last_save_path
            )
            print(f"Plot saved locally at: {self.last_save_path}")

            # 2. <-- ADDED: Start the server upload in a separate thread
            upload_thread = threading.Thread(
                target=self._send_plot_to_server_task,
                args=(self.last_save_path,),
                daemon=True
            )
            upload_thread.start()

            # Refresh the path shown on the report page
            if isinstance(self.frames.get(ReportPage), ReportPage):
                self.frames[ReportPage].update_report()

        except Exception as e:
            print(f"Error during plotting or upload initiation: {e}")
            messagebox.showerror("Report", "Failed to generate the plot.")

    def on_closing(self):
        try:
            GPIO.cleanup()
        except Exception as e:
            print(f"Error during GPIO cleanup: {e}")
        if self.process and self.process.is_alive():
            self.stop_realtime()
            messagebox.showinfo("Pupillometer", "Analysis stopping. The app will close.")
            self.root.after(1000, self.root.destroy)
        else:
            self.root.destroy()

# (The rest of the file, including all the Page classes, remains unchanged)
# ...
# --- Base Frame for common styling ---
class BaseFrame(tk.Frame):
    def __init__(self, parent, controller):
        super().__init__(parent, bg=controller.colors['bg_primary'])
        self.controller = controller
        self.nav_widgets = []
        self.nav_map = {}

    def get_nav_widgets(self): return self.nav_widgets
    def get_nav_map(self): return self.nav_map

# --- 1. Login Page ---
class LoginPage(BaseFrame):
    def __init__(self, parent, controller):
        super().__init__(parent, controller)

        tk.Label(self, text="Hello", font=controller.fonts['header'], bg=self.cget('bg')).pack(pady=(100, 20))

        tk.Label(self, text="Enter Mobile Number", font=controller.fonts['label'], bg=self.cget('bg')).pack(pady=(10, 5))
        self.mobile_entry = tk.Entry(self, font=controller.fonts['entry'], width=20, justify='center')
        self.mobile_entry.pack(pady=5, ipady=8)

        send_otp_btn = tk.Button(self, text="Send OTP", font=controller.fonts['button'],
                                 bg=controller.colors['accent'], fg=controller.colors['text_light'],
                                 width=15, command=lambda: controller.show_frame(OTPPage))
        send_otp_btn.pack(pady=20, ipady=8)

        create_acct_btn = tk.Button(self, text="Create Account", font=controller.fonts['button'],
                                    bg=controller.colors['accent'], fg=controller.colors['text_light'],
                                    width=15, command=lambda: controller.show_frame(CreateAccountPage))
        create_acct_btn.pack(pady=10, ipady=8)

        # Back button (uses history; falls back to HomePage)
        back_btn = tk.Button(self, text="Back", font=controller.fonts['button'],
                             bg=controller.colors['accent'], fg=controller.colors['text_light'],
                             width=15, command=controller.go_back)
        back_btn.pack(pady=10, ipady=8)

        self.nav_widgets = [self.mobile_entry, send_otp_btn, create_acct_btn, back_btn]
        self.nav_map = {
            self.mobile_entry: {'down': send_otp_btn},
            send_otp_btn: {'up': self.mobile_entry, 'down': create_acct_btn},
            create_acct_btn: {'up': send_otp_btn, 'down': back_btn},
            back_btn: {'up': create_acct_btn}
        }

# --- 2. Create Account Page ---
class CreateAccountPage(BaseFrame):
    def __init__(self, parent, controller):
        super().__init__(parent, controller)

        tk.Label(self, text="Create Account", font=controller.fonts['header'], bg=self.cget('bg')).pack(pady=(40, 20))

        labels = ["Username", "MPIN", "Email", "Mobile", "Hospital Name"]
        self.entries = {}

        for label_text in labels:
            frame = tk.Frame(self, bg=self.cget('bg'))
            tk.Label(frame, text=label_text, font=controller.fonts['label'], bg=self.cget('bg'), width=15, anchor='w').pack(side=tk.LEFT, padx=5)
            entry = tk.Entry(frame, font=controller.fonts['entry'], width=20)
            if "MPIN" in label_text:
                entry.config(show="*")
            entry.pack(side=tk.LEFT, padx=5, ipady=4)
            frame.pack(pady=8)
            self.entries[label_text] = entry

        signup_btn = tk.Button(self, text="Sign Up", font=controller.fonts['button'],
                               bg=controller.colors['accent'], fg=controller.colors['text_light'],
                               width=15, command=lambda: controller.show_frame(HomePage))
        signup_btn.pack(pady=20, ipady=8)

        # Back now uses history
        back_btn = tk.Button(self, text="Back", font=controller.fonts['button'],
                             bg=controller.colors['accent'], fg=controller.colors['text_light'],
                             width=15, command=controller.go_back)
        back_btn.pack(pady=10, ipady=8)

        entry_list = list(self.entries.values())
        self.nav_widgets = entry_list + [signup_btn, back_btn]
        for i, widget in enumerate(self.nav_widgets):
            up_widget = self.nav_widgets[i-1] if i > 0 else self.nav_widgets[-1]
            down_widget = self.nav_widgets[i+1] if i < len(self.nav_widgets) - 1 else self.nav_widgets[0]
            self.nav_map[widget] = {'up': up_widget, 'down': down_widget}

# --- 3. OTP Page ---
class OTPPage(BaseFrame):
    def __init__(self, parent, controller):
        super().__init__(parent, controller)
        tk.Label(self, text="Enter OTP", font=controller.fonts['header'], bg=self.cget('bg')).pack(pady=(100, 20))

        otp_frame = tk.Frame(self, bg=self.cget('bg'))
        self.otp_entries = [tk.Entry(otp_frame, font=controller.fonts['entry'], width=2, justify='center') for _ in range(4)]
        for entry in self.otp_entries:
            entry.pack(side=tk.LEFT, padx=5, ipady=8)
        otp_frame.pack(pady=20)

        login_btn = tk.Button(self, text="Login", font=controller.fonts['button'],
                              bg=controller.colors['accent'], fg=controller.colors['text_light'],
                              width=15, command=lambda: controller.show_frame(HomePage))
        login_btn.pack(pady=20, ipady=8)

        # Back button
        back_btn = tk.Button(self, text="Back", font=controller.fonts['button'],
                             bg=controller.colors['accent'], fg=controller.colors['text_light'],
                             width=15, command=controller.go_back)
        back_btn.pack(pady=10, ipady=8)

        self.nav_widgets = self.otp_entries + [login_btn, back_btn]
        self.nav_map = {
            self.otp_entries[0]: {'right': self.otp_entries[1], 'down': login_btn},
            self.otp_entries[1]: {'left': self.otp_entries[0], 'right': self.otp_entries[2], 'down': login_btn},
            self.otp_entries[2]: {'left': self.otp_entries[1], 'right': self.otp_entries[3], 'down': login_btn},
            self.otp_entries[3]: {'left': self.otp_entries[2], 'down': login_btn},
            login_btn: {'up': self.otp_entries[0], 'down': back_btn},
            back_btn: {'up': login_btn}
        }

# --- 4. Home Page ---
class HomePage(BaseFrame):
    def __init__(self, parent, controller):
        super().__init__(parent, controller)
        tk.Label(self, text="Hello, Dr. User!", font=controller.fonts['header'], bg=self.cget('bg')).pack(pady=(40, 20))

        # This would typically be a dynamic list
        tk.Label(self, text="Recent Patients", font=controller.fonts['label'], bg=self.cget('bg')).pack(pady=10)
        tk.Frame(self, height=2, width=300, bg=controller.colors['accent']).pack() # Separator

        new_test_btn = tk.Button(self, text="New Test", font=controller.fonts['button'],
                                 bg=controller.colors['accent'], fg=controller.colors['text_light'],
                                 width=20, height=2, command=lambda: controller.show_frame(AddPatientPage))
        new_test_btn.pack(pady=40, ipady=10)

        # Back button on Home too (it'll usually do nothing unless user arrived here from somewhere)
        back_btn = tk.Button(self, text="Back", font=controller.fonts['button'],
                             bg=controller.colors['accent'], fg=controller.colors['text_light'],
                             width=15, command=controller.go_back)
        back_btn.pack(pady=10, ipady=5)

        # Bottom navigation bar simulation
        bottom_frame = tk.Frame(self, bg=controller.colors['bg_secondary'])
        add_patient_btn = tk.Button(bottom_frame, text="+ Add Patient", font=controller.fonts['button'],
                                    bg=controller.colors['accent'], fg=controller.colors['text_light'],
                                    command=lambda: controller.show_frame(AddPatientPage))
        search_patient_btn = tk.Button(bottom_frame, text="Search Patient", font=controller.fonts['button'],
                                       bg=controller.colors['accent'], fg=controller.colors['text_light'],
                                       command=lambda: messagebox.showinfo("Info", "Search not implemented."))
        add_patient_btn.pack(side=tk.LEFT, expand=True, fill='x', padx=10, pady=10, ipady=5)
        search_patient_btn.pack(side=tk.LEFT, expand=True, fill='x', padx=10, pady=10, ipady=5)
        bottom_frame.pack(side='bottom', fill='x')

        self.nav_widgets = [new_test_btn, back_btn, add_patient_btn, search_patient_btn]
        self.nav_map = {
            new_test_btn: {'down': back_btn},
            back_btn: {'up': new_test_btn, 'down': add_patient_btn},
            add_patient_btn: {'up': back_btn, 'right': search_patient_btn},
            search_patient_btn: {'up': back_btn, 'left': add_patient_btn}
        }

# --- 5. Add Patient Page ---
class AddPatientPage(BaseFrame):
    def __init__(self, parent, controller):
        super().__init__(parent, controller)
        tk.Label(self, text="Add New Patient", font=controller.fonts['header'], bg=self.cget('bg')).pack(pady=(40, 20))

        labels = ["Name", "Date of Birth", "ABHA ID / Mob No.", "Weight (kg)", "Gender"]
        self.entries = {}

        for label_text in labels:
            frame = tk.Frame(self, bg=self.cget('bg'))
            tk.Label(frame, text=label_text, font=controller.fonts['label'], bg=self.cget('bg'), width=18, anchor='w').pack(side=tk.LEFT, padx=5)
            entry = tk.Entry(frame, font=controller.fonts['entry'], width=20)
            entry.pack(side=tk.LEFT, padx=5, ipady=4)
            frame.pack(pady=8)
            self.entries[label_text] = entry

        proceed_btn = tk.Button(self, text="Proceed", font=controller.fonts['button'],
                                bg=controller.colors['accent'], fg=controller.colors['text_light'],
                                width=15, command=lambda: controller.show_frame(AssessmentPage))
        proceed_btn.pack(pady=20, ipady=8)

        # Back now uses history
        back_btn = tk.Button(self, text="Back", font=controller.fonts['button'],
                             bg=controller.colors['accent'], fg=controller.colors['text_light'],
                             width=15, command=controller.go_back)
        back_btn.pack(pady=10, ipady=8)

        entry_list = list(self.entries.values())
        self.nav_widgets = entry_list + [proceed_btn, back_btn]
        for i, widget in enumerate(self.nav_widgets):
            up_widget = self.nav_widgets[i-1] if i > 0 else self.nav_widgets[-1]
            down_widget = self.nav_widgets[i+1] if i < len(self.nav_widgets) - 1 else self.nav_widgets[0]
            self.nav_map[widget] = {'up': up_widget, 'down': down_widget}

# --- 6. Assessment Page (VBT Test) ---
class AssessmentPage(BaseFrame):
    def __init__(self, parent, controller):
        super().__init__(parent, controller)
        tk.Label(self, text="Pupillometer Test", font=controller.fonts['header'], bg=self.cget('bg')).pack(pady=(80, 40))

        button_frame = tk.Frame(self, bg=self.cget('bg'))
        button_frame.pack(pady=10)

        left_btn = tk.Button(button_frame, text="Left Eye", font=controller.fonts['button'],
                             bg=controller.colors['accent'], fg=controller.colors['text_light'],
                             width=12, height=2, command=lambda: controller.start_realtime("Left"))
        right_btn = tk.Button(button_frame, text="Right Eye", font=controller.fonts['button'],
                              bg=controller.colors['accent'], fg=controller.colors['text_light'],
                              width=12, height=2, command=lambda: controller.start_realtime("Right"))
        # Back now uses history
        back_btn = tk.Button(self, text="Back", font=controller.fonts['button'],
                             bg=controller.colors['accent'], fg=controller.colors['text_light'],
                             width=25, height=2, command=controller.go_back)

        left_btn.pack(side=tk.LEFT, padx=20, ipady=10)
        right_btn.pack(side=tk.RIGHT, padx=20, ipady=10)
        back_btn.pack(pady=30, ipady=5)

        self.nav_widgets = [left_btn, right_btn, back_btn]
        self.nav_map = {
            left_btn:  {'right': right_btn, 'down': back_btn},
            right_btn: {'left': left_btn, 'down': back_btn},
            back_btn:  {'up': left_btn}
        }

# --- 7. Analysis Page ---
class AnalysisPage(BaseFrame):
    def __init__(self, parent, controller):
        super().__init__(parent, controller)
        self.label = tk.Label(self, text="Analysis running...", font=controller.fonts['header'], bg=self.cget('bg'))
        self.label.pack(pady=60, expand=True)
        self.stop_btn = tk.Button(self, text="STOP", font=controller.fonts['button'],
                                  bg="#DC3545", fg=controller.colors['text_light'],
                                  width=20, height=2, command=controller.stop_realtime)
        self.stop_btn.pack(pady=10)

        # Back on Analysis page — optional: also stop if going back
        back_btn = tk.Button(self, text="Back", font=controller.fonts['button'],
                             bg=controller.colors['accent'], fg=controller.colors['text_light'],
                             width=20, height=2,
                             command=controller.go_back)
        back_btn.pack(pady=10)

        self.nav_widgets = [self.stop_btn, back_btn]
        self.nav_map = {
            self.stop_btn: {'down': back_btn},
            back_btn: {'up': self.stop_btn}
        }

# --- 8. Report Page ---
class ReportPage(BaseFrame):
    def __init__(self, parent, controller):
        super().__init__(parent, controller)
        tk.Label(self, text="Analysis Report", font=controller.fonts['header'], bg=self.cget('bg')).pack(pady=30)

        self.metrics_label = tk.Label(self, text="", font=controller.fonts['label'], justify=tk.LEFT, bg=self.cget('bg'))
        self.metrics_label.pack(pady=10, fill="x", padx=20)

        self.path_label = tk.Label(self, text="", font=("Helvetica", 10, "italic"), justify=tk.LEFT, wraplength=400, bg=self.cget('bg'))
        self.path_label.pack(pady=10, fill="x", padx=20)

        # Row with Print / New Test / Report
        button_frame = tk.Frame(self, bg=self.cget('bg'))
        button_frame.pack(pady=30)

        print_btn = tk.Button(button_frame, text="Print", font=controller.fonts['button'],
                              bg=controller.colors['accent'], fg=controller.colors['text_light'],
                              width=12, height=2, command=lambda: messagebox.showinfo("Info", "Print functionality not implemented."))
        new_test_btn = tk.Button(button_frame, text="New Test", font=controller.fonts['button'],
                                 bg=controller.colors['accent'], fg=controller.colors['text_light'],
                                 width=12, height=2, command=lambda: controller.show_frame(HomePage))
        report_btn = tk.Button(button_frame, text="REPORT", font=controller.fonts['button'],
                               bg=controller.colors['accent'], fg=controller.colors['text_light'],
                               width=12, height=2, command=controller.show_report)

        print_btn.pack(side=tk.LEFT, padx=10, ipady=5)
        new_test_btn.pack(side=tk.LEFT, padx=10, ipady=5)
        report_btn.pack(side=tk.LEFT, padx=10, ipady=5)

        # Back button below the row
        back_frame = tk.Frame(self, bg=self.cget('bg'))
        back_frame.pack(pady=10)
        back_btn = tk.Button(back_frame, text="Back", font=controller.fonts['button'],
                             bg=controller.colors['accent'], fg=controller.colors['text_light'],
                             width=15, height=2, command=controller.go_back)
        back_btn.pack(ipady=5)

        self.nav_widgets = [print_btn, new_test_btn, report_btn, back_btn]
        self.nav_map = {
            print_btn:    {'right': new_test_btn, 'down': back_btn},
            new_test_btn: {'left': print_btn, 'right': report_btn, 'down': back_btn},
            report_btn:   {'left': new_test_btn, 'down': back_btn},
            back_btn:     {'up': print_btn}
        }

    def update_report(self):
        metrics_text = "No metrics were calculated."
        if hasattr(self.controller, 'metrics') and self.controller.metrics:
            metrics_text = "\n".join([
                f"{key.replace('_', ' ').title()}: {value:.2f}"
                for key, value in self.controller.metrics.items()
            ])
        self.metrics_label.config(text=metrics_text)
        self.path_label.config(text=f"Plot: {getattr(self.controller, 'last_save_path', 'N/A')}")


# --- Main Execution ---
if __name__ == "__main__":
    multiprocessing.freeze_support()
    root = tk.Tk()
    # For development, a fixed window size is often easier.
    # For deployment, fullscreen is better.
    # root.geometry("480x800")
    root.attributes('-fullscreen', True)
    root.bind("<Escape>", lambda e: root.attributes("-fullscreen", False))
    app = PupillometerApp(root)
    root.mainloop()
