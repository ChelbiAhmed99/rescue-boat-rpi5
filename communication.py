#!/usr/bin/env python3
"""
Serveur de Communication WebSocket
====================================
Serveur WebSocket pour la communication
bidirectionnelle avec l'application mobile.
"""

import asyncio
import json
import logging
import time
from typing import Dict, Optional, Set

import websockets
from websockets.server import WebSocketServerProtocol

logger = logging.getLogger('Communication')

WS_HOST = '0.0.0.0'
WS_PORT = 8765
HEARTBEAT_INTERVAL = 5.0  # secondes


class CommunicationServer:
    """Serveur WebSocket pour l'application mobile."""

    def __init__(self):
        self._server = None
        self._clients: Set[WebSocketServerProtocol] = set()
        self._command_queue: asyncio.Queue = asyncio.Queue(maxsize=100)
        self._last_heartbeat = {}

    async def initialize(self):
        """Démarre le serveur WebSocket."""
        self._server = await websockets.serve(
            self._handle_client,
            WS_HOST,
            WS_PORT,
            ping_interval=20,
            ping_timeout=10,
            max_size=10 * 1024 * 1024,  # 10MB pour les images
        )
        logger.info(f"Serveur WebSocket démarré sur ws://{WS_HOST}:{WS_PORT}")

    async def _handle_client(self, websocket: WebSocketServerProtocol, path: str):
        """Gère une connexion client."""
        client_addr = websocket.remote_address
        logger.info(f"Nouveau client connecté: {client_addr}")
        self._clients.add(websocket)
        self._last_heartbeat[websocket] = time.time()

        # Envoyer message de bienvenue
        await websocket.send(json.dumps({
            "type": "connected",
            "message": "Bateau de Sauvetage - Connecté",
            "version": "1.0.0",
            "timestamp": time.time(),
        }))

        try:
            async for raw_message in websocket:
                try:
                    message = json.loads(raw_message)
                    self._last_heartbeat[websocket] = time.time()
                    
                    if message.get('type') == 'heartbeat':
                        await websocket.send(json.dumps({
                            "type": "heartbeat_ack",
                            "timestamp": time.time()
                        }))
                    else:
                        await self._command_queue.put(message)
                        logger.debug(f"Commande reçue de {client_addr}: {message.get('type')}")

                except json.JSONDecodeError as e:
                    logger.warning(f"Message JSON invalide de {client_addr}: {e}")

        except websockets.exceptions.ConnectionClosed:
            logger.info(f"Client déconnecté: {client_addr}")
        finally:
            self._clients.discard(websocket)
            self._last_heartbeat.pop(websocket, None)

    async def send_telemetry(self, data: Dict):
        """Envoie les données de télémétrie à tous les clients."""
        if not self._clients:
            return

        message = json.dumps({
            "type": "telemetry",
            "data": data,
            "timestamp": time.time(),
        })
        await self._broadcast(message)

    async def send_alert(self, alert_data: Dict):
        """Envoie une alerte urgente à tous les clients."""
        if not self._clients:
            logger.warning("Alerte générée mais aucun client connecté!")
            return

        message = json.dumps({
            "type": "alert",
            "data": alert_data,
            "timestamp": time.time(),
            "priority": "HIGH",
        })
        await self._broadcast(message)
        logger.info(f"Alerte envoyée à {len(self._clients)} client(s).")

    async def send_status(self, status: str, data: Optional[Dict] = None):
        """Envoie un message de statut."""
        message = json.dumps({
            "type": "status",
            "status": status,
            "data": data or {},
            "timestamp": time.time(),
        })
        await self._broadcast(message)

    async def _broadcast(self, message: str):
        """Envoie un message à tous les clients connectés."""
        if not self._clients:
            return

        disconnected = set()
        for client in self._clients.copy():
            try:
                await client.send(message)
            except (websockets.exceptions.ConnectionClosed, Exception) as e:
                logger.debug(f"Erreur envoi au client: {e}")
                disconnected.add(client)

        self._clients -= disconnected

    async def receive_command(self) -> Optional[Dict]:
        """Récupère la prochaine commande de la file d'attente."""
        try:
            return self._command_queue.get_nowait()
        except asyncio.QueueEmpty:
            return None

    async def shutdown(self):
        """Arrête proprement le serveur."""
        if self._server:
            self._server.close()
            await self._server.wait_closed()
            logger.info("Serveur WebSocket arrêté.")
