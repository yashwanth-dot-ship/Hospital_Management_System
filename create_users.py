
from getpass import getpass

from werkzeug.security import generate_password_hash
from mysql.connector import Error

from database import get_db_connection


def create_user(cursor, username, password, role):
    password_hash = generate_password_hash(password)

    cursor.execute(
        """
        INSERT INTO users (username, password_hash, role)
        VALUES (%s, %s, %s)
        """,
        (username, password_hash, role)
    )


def main():
    connection = get_db_connection()

    if connection is None:
        print("Database connection failed.")
        return

    cursor = None

    try:
        cursor = connection.cursor()

        accounts = [
            ("admin", "admin"),
            ("doctor", "doctor"),
            ("receptionist", "receptionist"),
        ]

        for username, role in accounts:
            print(f"\nCreate {role.upper()} account")
            password = getpass(f"Enter password for {username}: ")
            confirm = getpass("Confirm password: ")

            if not password or password != confirm:
                print("Password is empty or does not match. Account skipped.")
                continue

            create_user(cursor, username, password, role)
            connection.commit()
            print(f"{role.capitalize()} account created.")

    except Error as err:
        connection.rollback()
        print("Database error:", err)

    finally:
        if cursor is not None:
            cursor.close()
        if connection.is_connected():
            connection.close()


if __name__ == "__main__":
    main()
