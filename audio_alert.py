#!/usr/bin/env python3
"""
Alertes Audio du Bateau de Sauvetage
======================================
Gère les alertes sonores et la synthèse vocale.
Utilisé par main.py séparément de solar_monitor.py.
"""

import asyncio
import logging

logger = logging.getLogger('AudioAlert')


class AudioAlert:
    """
    Gère les alertes sonores du bateau.
    Utilise pygame.mixer ou aplay (ALSA) comme fallback.
    """

    SOUNDS = {
        'startup':        '/opt/bateau/sounds/startup.wav',
        'victim_alert':   '/opt/bateau/sounds/victim_alert.wav',
        'arrival':        '/opt/bateau/sounds/arrival.wav',
        'mission_start':  '/opt/bateau/sounds/mission_start.wav',
        'mission_cancel': '/opt/bateau/sounds/mission_cancel.wav',
        'low_battery':    '/opt/bateau/sounds/low_battery.wav',
        'siren_short':    '/opt/bateau/sounds/siren_short.wav',
    }

    def __init__(self):
        self._mixer_initialized = False
        self._siren_active = False

    async def initialize(self):
        """Initialise le système audio (pygame ou fallback aplay)."""
        try:
            import pygame.mixer
            pygame.mixer.init(frequency=44100, size=-16, channels=1, buffer=512)
            self._mixer_initialized = True
            logger.info("Système audio initialisé (pygame.mixer).")
        except Exception as e:
            logger.warning(f"Audio pygame non disponible, fallback aplay: {e}")
            self._mixer_initialized = False

    async def play_sound(self, sound_key: str):
        """Joue un son prédéfini par clé."""
        sound_path = self.SOUNDS.get(sound_key)
        if not sound_path:
            logger.warning(f"Son inconnu: {sound_key}")
            return
        try:
            if self._mixer_initialized:
                import pygame.mixer
                sound = pygame.mixer.Sound(sound_path)
                sound.play()
                logger.info(f"Son joué: {sound_key}")
            else:
                # Fallback ALSA (Linux)
                proc = await asyncio.create_subprocess_exec(
                    'aplay', '-q', sound_path,
                    stdout=asyncio.subprocess.DEVNULL,
                    stderr=asyncio.subprocess.DEVNULL,
                )
                await proc.wait()
        except Exception as e:
            logger.debug(f"Son non disponible {sound_key} (fichier manquant?): {e}")

    async def play_startup_sound(self):
        await self.play_sound('startup')

    async def play_victim_alert(self):
        """Déclenche la sirène d'alerte victime (boucle 5 cycles)."""
        logger.info("ALERTE VICTIME — Sirène activée!")
        self._siren_active = True
        asyncio.create_task(self._siren_loop(cycles=5))

    async def _siren_loop(self, cycles: int = 5):
        for _ in range(cycles):
            if not self._siren_active:
                break
            await self.play_sound('siren_short')
            await asyncio.sleep(1.5)
        self._siren_active = False

    async def play_arrival_sound(self):
        self._siren_active = False
        await self.play_sound('arrival')

    async def play_mission_start(self):
        await self.play_sound('mission_start')

    async def play_mission_cancel(self):
        self._siren_active = False
        await self.play_sound('mission_cancel')

    async def play_low_battery(self):
        await self.play_sound('low_battery')

    async def announce_tts(self, text: str):
        """
        Synthèse vocale via espeak-ng.
        Ex: "Victime détectée, mission de sauvetage en cours"
        """
        try:
            proc = await asyncio.create_subprocess_exec(
                'espeak-ng', '-v', 'fr', '-s', '140', text,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            await proc.wait()
            logger.info(f"TTS: {text}")
        except Exception as e:
            logger.debug(f"espeak-ng non disponible: {e}")
