from database.database import DatabaseManager
from database.exceptions import DatabaseConnectionError


def main() -> None:
    db = DatabaseManager()

    try:
        # Debe lanzar una excepción porque aún no hay conexión
        try:
            db.connection
        except DatabaseConnectionError:
            print("✓ Excepción de conexión correcta")

        db.connect()
        print("✓ Conexión correcta")

        db.initialize()
        print("✓ Esquema inicial creado")

    finally:
        db.disconnect()

    print("PRUEBA FINALIZADA")


if __name__ == "__main__":
    main()