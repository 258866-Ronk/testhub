"""Small DB-API bridge for TestHub's fixed parameterized statements (MySQL 8)."""
import os

SCHEMA = (
    """CREATE TABLE IF NOT EXISTS th_project (
        id INT AUTO_INCREMENT PRIMARY KEY, code VARCHAR(100) UNIQUE NOT NULL, name VARCHAR(255) NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS th_suite (
        id INT AUTO_INCREMENT PRIMARY KEY, project_id INT NOT NULL, code VARCHAR(100) NOT NULL,
        name VARCHAR(255) NOT NULL, testcase_dir VARCHAR(255) NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS th_task (
        id INT AUTO_INCREMENT PRIMARY KEY, project_id INT NOT NULL, suite_id INT NOT NULL,
        name VARCHAR(255) NOT NULL, cron VARCHAR(100) DEFAULT '', enabled INT DEFAULT 1)""",
    """CREATE TABLE IF NOT EXISTS th_run (
        id BIGINT AUTO_INCREMENT PRIMARY KEY, run_no VARCHAR(100) UNIQUE NOT NULL, suite_id INT NOT NULL,
        idempotency_key VARCHAR(255) UNIQUE NOT NULL, status VARCHAR(32) NOT NULL,
        mode VARCHAR(32) DEFAULT 'sequential', attempt INT DEFAULT 0, total INT DEFAULT 0,
        passed INT DEFAULT 0, failed INT DEFAULT 0, pass_rate DOUBLE DEFAULT 0, duration_ms BIGINT DEFAULT 0,
        error VARCHAR(500) DEFAULT '', created_at VARCHAR(32) NOT NULL, finished_at VARCHAR(32))""",
    """CREATE TABLE IF NOT EXISTS th_run_case (
        id BIGINT AUTO_INCREMENT PRIMARY KEY, run_id BIGINT NOT NULL, name TEXT NOT NULL,
        passed INT NOT NULL, status_code INT NOT NULL, response_time_ms BIGINT NOT NULL, INDEX(run_id))""",
    """CREATE TABLE IF NOT EXISTS th_outbox (
        id BIGINT AUTO_INCREMENT PRIMARY KEY, run_id BIGINT NOT NULL, status VARCHAR(32) NOT NULL,
        available_at DOUBLE NOT NULL, attempt INT DEFAULT 0, last_error VARCHAR(500) DEFAULT '',
        created_at VARCHAR(32) NOT NULL, INDEX(status,available_at))""",
    """CREATE TABLE IF NOT EXISTS th_dead_letter (
        id BIGINT AUTO_INCREMENT PRIMARY KEY, run_id BIGINT NOT NULL, error VARCHAR(500) DEFAULT '',
        created_at VARCHAR(32) NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS th_user (
        id INT AUTO_INCREMENT PRIMARY KEY, username VARCHAR(100) UNIQUE NOT NULL,
        password VARCHAR(255) NOT NULL, role VARCHAR(32) NOT NULL)""",
)


class Connection:
    def __init__(self):
        import pymysql
        self.raw = pymysql.connect(
            host=os.environ["TESTHUB_MYSQL_HOST"], port=int(os.getenv("TESTHUB_MYSQL_PORT", "3306")),
            user=os.environ["TESTHUB_MYSQL_USER"], password=os.environ["TESTHUB_MYSQL_PASSWORD"],
            database=os.environ["TESTHUB_MYSQL_DATABASE"], charset="utf8mb4",
            cursorclass=pymysql.cursors.DictCursor, connect_timeout=8, read_timeout=30,
            autocommit=False)

    def execute(self, query, params=()):
        if query == "BEGIN IMMEDIATE":
            return self.raw.begin()
        cursor = self.raw.cursor()
        cursor.execute(query.replace("?", "%s"), params)
        return cursor

    def executemany(self, query, params):
        with self.raw.cursor() as cur:
            return cur.executemany(query.replace("?", "%s"), params)

    def commit(self):
        self.raw.commit()

    def rollback(self):
        self.raw.rollback()

    def close(self):
        self.raw.close()


def bootstrap(conn, seed):
    for statement in SCHEMA:
        conn.execute(statement + " ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin")
    for sql in seed.split(";"):
        if sql.strip():
            conn.execute(sql.replace("INSERT OR IGNORE", "INSERT IGNORE"))
