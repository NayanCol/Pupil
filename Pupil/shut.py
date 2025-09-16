import tkinter as tk
import os

def shutdown():
    os.system("sudo shutdown now")

# Create Tkinter window
root = tk.Tk()
root.title("Shutdown Pi")
root.geometry("200x100")

# Add shutdown button
shutdown_btn = tk.Button(root, text="Shutdown", command=shutdown, bg="red", fg="white", font=("Arial", 14))
shutdown_btn.pack(expand=True, fill="both", padx=20, pady=20)

root.mainloop()
