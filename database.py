"""
Database connection module for the Hospital Management System.

Connects to the existing MySQL 8.0 database (`hospital_management`)
using credentials read from environment variables.
"""

import os
import mysql.connector
from mysql.connector import Error

DB_CONFIG = {
    "host": os.environ.get("MYSQL_HOST", "localhost"),
    "user": os.environ.get("MYSQL_USER", "root"),
    "database": os.environ.get("MYSQL_DATABASE", "hospital_management"),
    "port": int(os.environ.get("MYSQL_PORT", "3306")),
}


def get_db_connection():
    """
    Create and return a connection to the MySQL `hospital_management` database.

    Reads the password from the `MYSQL_PASSWORD` environment variable.
    Returns a MySQLConnection object on success, or None if the connection fails.
    """
    password = os.environ.get("MYSQL_PASSWORD")
    if password is None:
        print(
            "Configuration Error: The 'MYSQL_PASSWORD' environment variable is not set."
        )
        return None

    try:
        connection = mysql.connector.connect(
            host=DB_CONFIG["host"],
            user=DB_CONFIG["user"],
            password=password,
            database=DB_CONFIG["database"],
            port=DB_CONFIG["port"],
        )
        if connection.is_connected():
            return connection
    except Error as err:
        print(f"MySQL Connection Error: {err}")
    except Exception as err:
        print(f"Unexpected Error while connecting to MySQL: {err}")

    return None


def test_connection():
    """
    Safely test the MySQL database connection without modifying tables or records.

    Returns True if the connection succeeds, False otherwise.
    """
    connection = get_db_connection()
    if connection is None:
        return False

    cursor = None
    try:
        cursor = connection.cursor()
        cursor.execute("SELECT DATABASE();")
        row = cursor.fetchone()
        db_name = row[0] if row else DB_CONFIG["database"]
        print(f"Successfully connected to MySQL database: {db_name}")
        return True
    except Error as err:
        print(f"MySQL Query Error: {err}")
        return False
    finally:
        if cursor is not None:
            cursor.close()
        if connection.is_connected():
            connection.close()


if __name__ == "__main__":
    test_connection()
