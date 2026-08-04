"""
===============================================================================
SAT Downloader Pro
Archivo    : database/schema.py
Versión    : 0.1.0
Autor      : Luis Castruita

Descripción:
    Define el esquema completo de la base de datos SQLite.

Responsabilidades:
    - Crear tablas.
    - Crear índices.
    - Insertar datos iniciales.
===============================================================================
"""

from __future__ import annotations

import sqlite3

from shared.constants import Constants


class DatabaseSchema:
    """
    Esquema oficial de la base de datos.
    """

    @staticmethod
    def create_tables(connection: sqlite3.Connection) -> None:
        """
        Crea todas las tablas del sistema.
        """

        cursor = connection.cursor()

        # ==========================================================
        # CONFIGURACION
        # ==========================================================

        cursor.execute("""
        CREATE TABLE IF NOT EXISTS configuracion (

            id INTEGER PRIMARY KEY,

            rfc TEXT NOT NULL,

            ruta_certificados TEXT NOT NULL,

            ruta_descargas TEXT NOT NULL,

            tiempo_verificacion INTEGER NOT NULL,

            ambiente TEXT NOT NULL,

            tema TEXT NOT NULL,

            fecha_actualizacion TEXT

        );
        """)

        # ==========================================================
        # SOLICITUDES
        # ==========================================================

        cursor.execute("""
        CREATE TABLE IF NOT EXISTS solicitudes (

            id INTEGER PRIMARY KEY AUTOINCREMENT,

            id_sat TEXT,

            fecha_inicial TEXT NOT NULL,

            fecha_final TEXT NOT NULL,

            naturaleza TEXT NOT NULL,

            tipo_descarga TEXT NOT NULL,

            tipo_cfdi TEXT NOT NULL,

            estado TEXT NOT NULL,

            estado_comprobante TEXT NOT NULL,

            paquetes INTEGER DEFAULT 0,

            uuid_encontrados INTEGER DEFAULT 0,

            xml_descargados INTEGER DEFAULT 0,

            xml_renombrados INTEGER DEFAULT 0,

            descargado INTEGER DEFAULT 0,

            fecha_creacion TEXT NOT NULL,

            ultima_verificacion TEXT,

            ultimo_error TEXT

        );
        """)

        # ==========================================================
        # DESCARGAS
        # ==========================================================

        cursor.execute("""
        CREATE TABLE IF NOT EXISTS descargas (

            id INTEGER PRIMARY KEY AUTOINCREMENT,

            id_solicitud INTEGER NOT NULL,

            paquete_sat TEXT,

            cantidad_xml INTEGER DEFAULT 0,

            tamano_zip INTEGER DEFAULT 0,

            nombre_zip TEXT,

            ruta_zip TEXT,

            descargado INTEGER DEFAULT 0,

            extraido INTEGER DEFAULT 0,

            estado TEXT,

            fecha_descarga TEXT,

            fecha_extraccion TEXT,

            FOREIGN KEY(id_solicitud)
                REFERENCES solicitudes(id)

        );
        """)

        # ==========================================================
        # HISTORIAL
        # ==========================================================

        cursor.execute("""
        CREATE TABLE IF NOT EXISTS historial (

            id INTEGER PRIMARY KEY AUTOINCREMENT,

            fecha TEXT NOT NULL,

            modulo TEXT NOT NULL,

            nivel TEXT NOT NULL,

            evento TEXT NOT NULL,

            descripcion TEXT NOT NULL

        );
        """)

        # ==========================================================
        # VERSION BD
        # ==========================================================

        cursor.execute("""
        CREATE TABLE IF NOT EXISTS version_bd (

            id INTEGER PRIMARY KEY,

            version TEXT NOT NULL,

            compilacion TEXT NOT NULL,

            fecha TEXT NOT NULL

        );
        """)

        cursor.close()

    @staticmethod
    def create_indexes(connection: sqlite3.Connection) -> None:
        """
        Crea índices para optimizar consultas.
        """

        cursor = connection.cursor()

        cursor.execute("""
            CREATE INDEX IF NOT EXISTS idx_solicitudes_estado
            ON solicitudes(estado);
        """)

        cursor.execute("""
            CREATE INDEX IF NOT EXISTS idx_solicitudes_fecha
            ON solicitudes(fecha_creacion);
        """)

        cursor.execute("""
            CREATE INDEX IF NOT EXISTS idx_solicitudes_idsat
            ON solicitudes(id_sat);
        """)

        cursor.execute("""
            CREATE INDEX IF NOT EXISTS idx_descargas_solicitud
            ON descargas(id_solicitud);
        """)

        cursor.close()

    @staticmethod
    def insert_initial_data(connection: sqlite3.Connection) -> None:
        """
        Inserta los registros iniciales.
        """

        cursor = connection.cursor()

        cursor.execute("""
            INSERT OR IGNORE INTO version_bd
            (
                id,
                version,
                compilacion,
                fecha
            )
            VALUES
            (
                1,
                ?,
                '2026.08.04',
                datetime('now')
            );
        """, (str(Constants.DATABASE_VERSION),))

        cursor.execute("""
            INSERT OR IGNORE INTO configuracion
            (
                id,
                rfc,
                ruta_certificados,
                ruta_descargas,
                tiempo_verificacion,
                ambiente,
                tema,
                fecha_actualizacion
            )
            VALUES
            (
                1,
                '',
                '',
                '',
                120,
                'Producción',
                'Sistema',
                datetime('now')
            );
        """)

        cursor.close()