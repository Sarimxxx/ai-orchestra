from migrun import Database, Migration, MigrationRunner


def test_basic_up_and_down():
    db = Database()
    m1 = Migration(
        version=1,
        name="create_users",
        sql_up="CREATE TABLE users (id INT);",
        up=lambda d: d.data.setdefault("users", []),
        down=lambda d: d.data.pop("users", None),
    )
    runner = MigrationRunner(db, [m1])
    assert runner.up() == [1]
    assert "users" in db.data
    assert runner.down(steps=1) == [1]
    assert "users" not in db.data
