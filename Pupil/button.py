import RPi.GPIO as GPIO
import time

# GPIO pin setup
BUTTON_PIN = 26  # GPIO26 (physical pin 37)

# Use BCM pin numbering
GPIO.setmode(GPIO.BCM)

# Set the button pin as input with a pull-up resistor
GPIO.setup(BUTTON_PIN, GPIO.IN, pull_up_down=GPIO.PUD_UP)

print("Waiting for button press...")

try:
    while True:
        if GPIO.input(BUTTON_PIN) == GPIO.LOW:  # Button pressed
            print("Hello")
            time.sleep(0.3)  # debounce delay
except KeyboardInterrupt:
    print("\nExiting...")
finally:
    GPIO.cleanup()
