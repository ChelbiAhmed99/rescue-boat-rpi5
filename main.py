#!/usr/bin/env python3
"""
Bateau Autonome de Sauvetage - Système Principal
=================================================
Contrôleur principal: détection IA, navigation GPS,
communication WebSocket, sécurité et énergie solaire.
"""

import asyncio
import logging
import signal
import sys
from datetime import datetime

from camera_ai import CameraAI
from motor_controller import MotorController
from gps_imu import GPSIMU
from communication import CommunicationServer
from audio_alert import AudioAlert          # ← module séparé
from solar_monitor import SolarMonitor

# ── Logging ────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(name)s: %(message)s',
    handlers=[
        logging.FileHandler('/var/log/bateau/system.log'),
        logging.StreamHandler(sys.stdout),
    ]
)
logger = logging.getLogger('BateauPrincipal')


class BateauSauvetage:
    """Classe principale du système bateau de sauvetage."""

    def __init__(self):
        self.running          = False
        self.mission_active   = False
        self.victim_detected  = False
        self.current_position = None
        self.mission_target   = None
        self.home_position    = None   # Mémorisé au démarrage

        # ── Sous-systèmes ──────────────────────────────────────
        self.camera_ai = CameraAI()
        self.motors    = MotorController()
        self.gps_imu   = GPSIMU()
        self.comm      = CommunicationServer()
        self.audio     = AudioAlert()
        self.solar     = SolarMonitor()

    # ────────────────────────────────────────────────────────────
    # Initialisation
    # ────────────────────────────────────────────────────────────
    async def initialize(self) -> bool:
        try:
            logger.info("=== Démarrage du Bateau de Sauvetage ===")
            await self.solar.initialize()
            await self.gps_imu.initialize()
            await self.motors.initialize()
            await self.camera_ai.initialize()
            await self.comm.initialize()
            await self.audio.initialize()

            # Mémoriser la position de départ comme base
            pos = await self.gps_imu.get_position()
            if pos['fixed']:
                self.home_position = {'lat': pos['lat'], 'lon': pos['lon']}
                logger.info(f"Position de base mémorisée: {self.home_position}")

            logger.info("Tous les sous-systèmes initialisés avec succès.")
            await self.audio.play_startup_sound()
            await self.audio.announce_tts("Bateau de sauvetage prêt")
            return True

        except Exception as e:
            logger.error(f"Erreur d'initialisation: {e}")
            return False

    # ────────────────────────────────────────────────────────────
    # Boucle principale
    # ────────────────────────────────────────────────────────────
    async def run(self):
        if not await self.initialize():
            logger.error("Échec de l'initialisation. Arrêt.")
            return

        self.running = True
        logger.info("Bateau en attente de mission…")

        try:
            await asyncio.gather(
                self._telemetry_loop(),
                self._ai_detection_loop(),
                self._navigation_loop(),
                self._communication_loop(),
                self._safety_loop(),
            )
        except asyncio.CancelledError:
            logger.info("Arrêt propre demandé.")
        finally:
            await self.shutdown()

    # ────────────────────────────────────────────────────────────
    # Télémétrie (1 Hz)
    # ────────────────────────────────────────────────────────────
    async def _telemetry_loop(self):
        while self.running:
            try:
                position   = await self.gps_imu.get_full_state()
                solar_data = await self.solar.get_status()
                motor_data = await self.motors.get_status()

                telemetry = {
                    "timestamp":      datetime.now().isoformat(),
                    "position":       position,
                    "solar":          solar_data,
                    "motors":         motor_data,
                    "mission_active": self.mission_active,
                    "victim_detected":self.victim_detected,
                    "home_position":  self.home_position,
                    "mission_target": self.mission_target,
                }
                await self.comm.send_telemetry(telemetry)
                await asyncio.sleep(1.0)

            except Exception as e:
                logger.error(f"Erreur télémétrie: {e}")
                await asyncio.sleep(2.0)

    # ────────────────────────────────────────────────────────────
    # Détection IA (10 FPS)
    # ────────────────────────────────────────────────────────────
    async def _ai_detection_loop(self):
        while self.running:
            try:
                frame, detections = await self.camera_ai.detect_victims()
                if detections:
                    best = max(detections, key=lambda d: d['confidence'])
                    if best['confidence'] > 0.75:
                        await self._handle_victim_detected(best, frame)
                await asyncio.sleep(0.1)
            except Exception as e:
                logger.error(f"Erreur détection IA: {e}")
                await asyncio.sleep(1.0)

    async def _handle_victim_detected(self, detection, frame):
        """Déclenche l'alerte, envoie la position exacte de la victime."""
        if self.victim_detected:
            return   # Déjà en cours

        self.victim_detected = True
        pos = await self.gps_imu.get_position()
        logger.warning(f"VICTIME DÉTECTÉE! Confiance: {detection['confidence']:.1%} | Pos: {pos}")

        await self.audio.play_victim_alert()
        await self.audio.announce_tts("Victime détectée. Confirmation requise.")
        await self.motors.activate_leds_emergency()

        # ── Position de la victime transmise à l'app mobile ──
        alert_data = {
            "type":           "victim_detected",
            "confidence":     detection['confidence'],
            "bbox":           detection['bbox'],
            "position":       pos,          # ← position GPS de la victime
            "frame_base64":   frame,
            "timestamp":      datetime.now().isoformat(),
        }
        await self.comm.send_alert(alert_data)
        logger.info("Alerte + position GPS envoyées à l'application mobile.")

    # ────────────────────────────────────────────────────────────
    # Navigation autonome (5 Hz)
    # ────────────────────────────────────────────────────────────
    async def _navigation_loop(self):
        while self.running:
            try:
                if self.mission_active and self.mission_target:
                    current_pos = await self.gps_imu.get_position()
                    heading     = await self.gps_imu.get_heading()

                    target_bearing, distance = self._calculate_navigation(
                        current_pos, self.mission_target
                    )

                    if distance < 2.0:
                        logger.info("DESTINATION ATTEINTE!")
                        await self.motors.stop()
                        await self.audio.play_arrival_sound()
                        await self.audio.announce_tts("Destination atteinte.")
                        await self.comm.send_status("arrived_at_victim")
                        self.mission_active  = False
                        self.victim_detected = False
                    else:
                        turn_rate = self._calculate_turn(heading, target_bearing)
                        speed     = min(0.8, distance / 10.0)
                        await self.motors.set_thrust_and_rudder(speed, turn_rate)

                await asyncio.sleep(0.2)

            except Exception as e:
                logger.error(f"Erreur navigation: {e}")
                await asyncio.sleep(1.0)

    # ────────────────────────────────────────────────────────────
    # Communication (20 Hz poll)
    # ────────────────────────────────────────────────────────────
    async def _communication_loop(self):
        while self.running:
            try:
                command = await self.comm.receive_command()
                if command:
                    await self._process_command(command)
                await asyncio.sleep(0.05)
            except Exception as e:
                logger.error(f"Erreur communication: {e}")
                await asyncio.sleep(1.0)

    async def _process_command(self, command: dict):
        cmd_type = command.get('type')
        logger.info(f"Commande reçue: {cmd_type}")

        if cmd_type == 'confirm_rescue':
            # La cible est la position GPS de la victime envoyée lors de l'alerte
            target = command.get('target_position')
            if target:
                self.mission_target  = target
                self.mission_active  = True
                logger.info(f"Mission confirmée → cible GPS: {target}")
                await self.audio.play_mission_start()
                await self.audio.announce_tts("Mission de sauvetage en cours.")
                await self.comm.send_status("mission_started", {"target": target})
            else:
                logger.warning("confirm_rescue sans target_position — attente de position GPS.")

        elif cmd_type == 'cancel_mission':
            self.mission_active  = False
            self.victim_detected = False
            self.mission_target  = None
            await self.motors.stop()
            await self.audio.play_mission_cancel()
            await self.audio.announce_tts("Mission annulée.")
            await self.comm.send_status("mission_cancelled")
            logger.info("Mission annulée. Retour en standby.")

        elif cmd_type == 'return_home':
            home = command.get('home_position') or self.home_position
            if home:
                self.mission_target = home
                self.mission_active = True
                await self.comm.send_status("returning")
                await self.audio.announce_tts("Retour à la base.")
                logger.info(f"Retour à la base: {home}")

        elif cmd_type == 'manual_control':
            # Contrôle manuel d'urgence depuis l'app
            speed  = float(command.get('speed',  0.0))
            rudder = float(command.get('rudder', 0.0))
            await self.motors.set_thrust_and_rudder(speed, rudder)

        elif cmd_type == 'emergency_stop':
            await self.motors.emergency_stop()
            self.mission_active  = False
            self.victim_detected = False
            logger.warning("ARRÊT D'URGENCE reçu de l'application!")

        elif cmd_type == 'get_snapshot':
            snap = await self.camera_ai.get_snapshot()
            if snap:
                await self.comm.send_status("snapshot", {"frame_base64": snap})

    # ────────────────────────────────────────────────────────────
    # Sécurité (0.2 Hz)
    # ────────────────────────────────────────────────────────────
    async def _safety_loop(self):
        while self.running:
            try:
                solar_status    = await self.solar.get_status()
                battery_voltage = solar_status.get('battery_voltage', 12.0)

                if battery_voltage < 10.8:
                    logger.warning(f"BATTERIE FAIBLE: {battery_voltage:.2f}V")
                    await self.audio.play_low_battery()
                    await self.comm.send_alert({
                        "type":    "low_battery",
                        "voltage": battery_voltage,
                    })

                if battery_voltage < 10.0:
                    logger.error("BATTERIE CRITIQUE! Arrêt d'urgence automatique.")
                    await self.motors.emergency_stop()
                    await self.audio.announce_tts("Batterie critique. Arrêt d'urgence.")
                    self.running = False

                await asyncio.sleep(5.0)

            except Exception as e:
                logger.error(f"Erreur sécurité: {e}")
                await asyncio.sleep(5.0)

    # ────────────────────────────────────────────────────────────
    # Helpers navigation
    # ────────────────────────────────────────────────────────────
    def _calculate_navigation(self, current: dict, target: dict):
        import math
        R    = 6_371_000
        lat1 = math.radians(current['lat'])
        lon1 = math.radians(current['lon'])
        lat2 = math.radians(target['lat'])
        lon2 = math.radians(target['lon'])
        dlat = lat2 - lat1
        dlon = lon2 - lon1
        a    = math.sin(dlat/2)**2 + math.cos(lat1)*math.cos(lat2)*math.sin(dlon/2)**2
        dist = R * 2 * math.asin(math.sqrt(a))
        x    = math.sin(dlon) * math.cos(lat2)
        y    = math.cos(lat1)*math.sin(lat2) - math.sin(lat1)*math.cos(lat2)*math.cos(dlon)
        bear = math.degrees(math.atan2(x, y)) % 360
        return bear, dist

    def _calculate_turn(self, heading: float, target_bearing: float) -> float:
        error = target_bearing - heading
        if error >  180: error -= 360
        if error < -180: error += 360
        return max(-1.0, min(1.0, error / 90.0))

    # ────────────────────────────────────────────────────────────
    # Arrêt propre
    # ────────────────────────────────────────────────────────────
    async def shutdown(self):
        logger.info("Arrêt du système…")
        self.running = False
        await self.motors.stop()
        await self.camera_ai.shutdown()
        await self.comm.shutdown()
        logger.info("Système arrêté proprement.")


# ── Entry point ────────────────────────────────────────────────
async def main():
    bateau = BateauSauvetage()
    loop   = asyncio.get_event_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, lambda: asyncio.create_task(bateau.shutdown()))
    await bateau.run()


if __name__ == '__main__':
    asyncio.run(main())
