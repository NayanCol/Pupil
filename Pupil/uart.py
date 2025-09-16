# Filename: send_command.py
import serial
import time

# Open serial port (default hardware UART on GPIO14/15 is usually /dev/serial0)
ser = serial.Serial("/dev/serial0", baudrate=9600, timeout=1)

time.sleep(2)  # Wait for Arduino to reset after serial connection

# Send "A" command
ser.write(b"A")
print("Sent: A")

ser.close()
