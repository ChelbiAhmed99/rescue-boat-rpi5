#!/usr/bin/env python3
"""
Contrôleur Moteur — ESC + Servo + RGB LED + Buzzer
====================================================
✅ Compatible Raspberry Pi 5 (lgpio / rpi-lgpio)
   RPi.GPIO ne fonctionne PAS sur RPi 5 → remplacé par lgpio

GPIO RPi 5 (identique RPi 4 physiquement):
  GPIO 18 (Pin 12)  → Signal ESC  (PWM hardware)
  GPIO 19 (Pin 35)  → Signal Servo MG996R (PWM hardware)
  GPIO 20 (Pin 38)  → LED Rouge
  GPIO 21 (Pin 40)  → LED Vert
  GPIO 16 (Pin 36)  → LED Bleu
  GPIO 17 (Pin 11)  → Buzzer actif 5V (via 1kΩ)
"""

import asyncio
import logging
import time
from typing import Dict

logger = logging.getLogger('MotorController')

# ── Pins GPIO ──────────────────────────────────────────────
ESC_PIN       = 18
SERVO_PIN     = 19
LED_RED_PIN   = 20
LED_GREEN_PIN = 21
LED_BLUE_PIN  = 16
BUZZER_PIN    = 17

# ── Paramètres PWM ESC (µs) ─────────────────────────────
ESC_MIN_US   = 1000
ESC_MAX_US   = 2000
ESC_NEUTRAL  = 1500
PWM_FREQ     = 50   # Hz

# ── Paramètres Servo MG996R (µs) ────────────────────────
SERVO_CENTER = 1500
SERVO_LEFT   = 1100
SERVO_RIGHT  = 1900


class MotorController:
    """Contrôle ESC, servo MG996R, RGB LED et buzzer — RPi 5."""

    def __init__(self):
        self._h            = None   # handle lgpio
        self._simulation   = False
        self._current_speed  = 0.0
        self._current_rudder = 0.0
        self._armed          = False
        self._emergency_stop = False
        self._esc_us         = ESC_MIN_US
        self._servo_us       = SERVO_CENTER

    # ── Initialisation ──────────────────────────────────────
    async def initialize(self):
        logger.info("Initialisation MotorController (RPi 5 lgpio)...")
        try:
            import lgpio
            self._lgpio = lgpio
            self._h = lgpio.gpiochip_open(0)

            # Outputs simples
            for pin in [LED_RED_PIN, LED_GREEN_PIN, LED_BLUE_PIN, BUZZER_PIN]:
                lgpio.gpio_claim_output(self._h, pin, 0)

            # ESC + Servo via tx_servo (PWM hardware RPi 5)
            lgpio.tx_servo(self._h, ESC_PIN,   ESC_MIN_US,   PWM_FREQ, 1000, 2000)
            lgpio.tx_servo(self._h, SERVO_PIN, SERVO_CENTER, PWM_FREQ, 1000, 2000)

            await self._arm_esc()
            await self.set_led('green')
            logger.info("✅ MotorController initialisé (lgpio RPi 5).")

        except ImportError:
            logger.warning("lgpio absent → essai rpi-lgpio (compatibilité RPi.GPIO)...")
            await self._init_rpi_lgpio_fallback()
        except Exception as e:
            logger.error(f"Erreur GPIO: {e} → Mode simulation.")
            self._simulation = True

    async def _init_rpi_lgpio_fallback(self):
        """Fallback via rpi-lgpio (drop-in replacement RPi.GPIO)."""
        try:
            import RPi.GPIO as GPIO
            self._GPIO = GPIO
            GPIO.setmode(GPIO.BCM)
            GPIO.setwarnings(False)
            GPIO.setup(ESC_PIN,   GPIO.OUT)
            GPIO.setup(SERVO_PIN, GPIO.OUT)
            for pin in [LED_RED_PIN, LED_GREEN_PIN, LED_BLUE_PIN, BUZZER_PIN]:
                GPIO.setup(pin, GPIO.OUT)
                GPIO.output(pin, GPIO.LOW)
            self._esc_pwm   = GPIO.PWM(ESC_PIN,   PWM_FREQ)
            self._servo_pwm = GPIO.PWM(SERVO_PIN, PWM_FREQ)
            self._esc_pwm.start(self._us_to_duty(ESC_MIN_US))
            self._servo_pwm.start(self._us_to_duty(SERVO_CENTER))
            self._use_rpi_gpio = True
            await self._arm_esc()
            await self.set_led('green')
            logger.info("✅ MotorController initialisé (rpi-lgpio fallback).")
        except Exception as e:
            logger.warning(f"rpi-lgpio aussi absent: {e} → Simulation.")
            self._simulation = True

    async def _arm_esc(self):
        logger.info("Armement ESC...")
        await self._set_esc_us(ESC_MIN_US)
        await asyncio.sleep(2.0)
        self._armed = True
        logger.info("ESC armé.")

    # ── Contrôle moteur + gouvernail ────────────────────────
    async def set_thrust_and_rudder(self, speed: float, rudder: float):
        if self._emergency_stop:
            return
        speed  = max(0.0, min(1.0, speed))
        rudder = max(-1.0, min(1.0, rudder))
        self._current_speed  = speed
        self._current_rudder = rudder
        esc_us = int(ESC_MIN_US + speed * (ESC_MAX_US - ESC_MIN_US))
        if rudder >= 0:
            srv_us = int(SERVO_CENTER + rudder * (SERVO_RIGHT - SERVO_CENTER))
        else:
            srv_us = int(SERVO_CENTER + rudder * (SERVO_CENTER - SERVO_LEFT))
        await self._set_esc_us(esc_us)
        await self._set_servo_us(srv_us)

    async def stop(self):
        self._current_speed  = 0.0
        self._current_rudder = 0.0
        await self._set_esc_us(ESC_NEUTRAL)
        await self._set_servo_us(SERVO_CENTER)
        await self.set_led('green')
        logger.info("Moteur arrêté.")

    async def emergency_stop(self):
        logger.warning("⚠ ARRÊT D'URGENCE!")
        self._emergency_stop = True
        await self._set_esc_us(ESC_MIN_US)
        await self._set_servo_us(SERVO_CENTER)
        asyncio.create_task(self._blink_emergency())

    # ── RGB LED ─────────────────────────────────────────────
    async def set_led(self, color: str):
        colors = {
            'green':  (0, 1, 0), 'red':    (1, 0, 0),
            'blue':   (0, 0, 1), 'yellow': (1, 1, 0),
            'white':  (1, 1, 1), 'off':    (0, 0, 0),
        }
        r, g, b = colors.get(color, (0, 0, 0))
        self._set_led_raw(r, g, b)

    def _set_led_raw(self, r, g, b):
        if self._simulation:
            logger.debug(f"[SIM] LED R={r} G={g} B={b}")
            return
        try:
            if self._h is not None:
                self._lgpio.gpio_write(self._h, LED_RED_PIN,   r)
                self._lgpio.gpio_write(self._h, LED_GREEN_PIN, g)
                self._lgpio.gpio_write(self._h, LED_BLUE_PIN,  b)
            elif hasattr(self, '_GPIO'):
                self._GPIO.output(LED_RED_PIN,   self._GPIO.HIGH if r else self._GPIO.LOW)
                self._GPIO.output(LED_GREEN_PIN, self._GPIO.HIGH if g else self._GPIO.LOW)
                self._GPIO.output(LED_BLUE_PIN,  self._GPIO.HIGH if b else self._GPIO.LOW)
        except Exception as e:
            logger.debug(f"LED error: {e}")

    async def activate_leds_emergency(self):
        asyncio.create_task(self._blink_emergency())

    async def _blink_emergency(self, duration: float = 30.0):
        start = time.time()
        while time.time() - start < duration:
            self._set_led_raw(1, 0, 0)
            self._buzz(True)
            await asyncio.sleep(0.3)
            self._set_led_raw(0, 0, 0)
            self._buzz(False)
            await asyncio.sleep(0.3)

    def _buzz(self, state: bool):
        if self._simulation:
            logger.debug(f"[SIM] Buzzer {'ON' if state else 'OFF'}")
            return
        try:
            val = 1 if state else 0
            if self._h is not None:
                self._lgpio.gpio_write(self._h, BUZZER_PIN, val)
            elif hasattr(self, '_GPIO'):
                self._GPIO.output(BUZZER_PIN, self._GPIO.HIGH if state else self._GPIO.LOW)
        except Exception as e:
            logger.debug(f"Buzzer error: {e}")

    async def beep(self, times: int = 1, duration: float = 0.1):
        for _ in range(times):
            self._buzz(True)
            await asyncio.sleep(duration)
            self._buzz(False)
            await asyncio.sleep(0.1)

    # ── PWM helpers ─────────────────────────────────────────
    async def _set_esc_us(self, us: int):
        self._esc_us = us
        if self._simulation:
            logger.debug(f"[SIM] ESC {us}µs"); return
        try:
            if self._h is not None:
                self._lgpio.tx_servo(self._h, ESC_PIN, us, PWM_FREQ, 1000, 2000)
            elif hasattr(self, '_esc_pwm'):
                self._esc_pwm.ChangeDutyCycle(self._us_to_duty(us))
        except Exception as e:
            logger.debug(f"ESC PWM error: {e}")

    async def _set_servo_us(self, us: int):
        self._servo_us = us
        if self._simulation:
            logger.debug(f"[SIM] Servo {us}µs"); return
        try:
            if self._h is not None:
                self._lgpio.tx_servo(self._h, SERVO_PIN, us, PWM_FREQ, 1000, 2000)
            elif hasattr(self, '_servo_pwm'):
                self._servo_pwm.ChangeDutyCycle(self._us_to_duty(us))
        except Exception as e:
            logger.debug(f"Servo PWM error: {e}")

    def _us_to_duty(self, us: int) -> float:
        return (us / 20_000) * 100

    async def get_status(self) -> Dict:
        return {
            "speed":          round(self._current_speed, 3),
            "rudder":         round(self._current_rudder, 3),
            "armed":          self._armed,
            "emergency_stop": self._emergency_stop,
            "esc_us":         self._esc_us,
            "servo_us":       self._servo_us,
        }

    def __del__(self):
        try:
            if self._h is not None:
                self._lgpio.tx_servo(self._h, ESC_PIN,   0, PWM_FREQ, 1000, 2000)
                self._lgpio.tx_servo(self._h, SERVO_PIN, 0, PWM_FREQ, 1000, 2000)
                self._lgpio.gpiochip_close(self._h)
            elif hasattr(self, '_GPIO'):
                if hasattr(self, '_esc_pwm'):   self._esc_pwm.stop()
                if hasattr(self, '_servo_pwm'): self._servo_pwm.stop()
                self._GPIO.cleanup()
        except Exception:
            pass
