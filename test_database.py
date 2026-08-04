from database.database import DatabaseManager

db = DatabaseManager()

db.connect()

db.initialize()

print("BASE DE DATOS CREADA")

db.disconnect()