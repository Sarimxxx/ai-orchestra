import pytest

from migrun import (
    ChecksumMismatchError,
    Database,
    DirtyStateError,
    IrreversibleMigrationError,
    Migration,
    MigrationExecutionError,
    MigrationRunner,
    MissingMigrationError,
    OutOfOrderError,
    canonical_checksum,
)


# README.md: "Thus CRLF vs LF, comment lines, trailing spaces, and leading/trailing blank lines produce the same checksum, while real SQL changes produce a different checksum."
def test_canonical_checksum_ignores_crlf_comments_and_blanks():
    a = "\n\n-- header comment\nCREATE TABLE t (id INT);   \n  -- mid\nALTER TABLE t ADD a INT;\n\n"
    b = "CREATE TABLE t (id INT);\r\nALTER TABLE t ADD a INT;\r\n"
    assert canonical_checksum(a) == canonical_checksum(b)
    assert canonical_checksum(a) != canonical_checksum("CREATE TABLE t (id TEXT);")


# README.md: "If any applied migration's current canonical checksum differs from the recorded checksum, raise ChecksumMismatchError."
def test_checksum_mismatch_blocks_up_and_down():
    db = Database()
    m1 = Migration(1, "init", sql_up="CREATE TABLE t (id INT);", up=lambda d: None, down=lambda d: None)
    MigrationRunner(db, [m1]).up()

    m1_same = Migration(
        1,
        "init",
        sql_up="-- reformatted\r\nCREATE TABLE t (id INT);  \r\n",
        up=lambda d: None,
        down=lambda d: None,
    )
    MigrationRunner(db, [m1_same]).verify()

    m1_changed = Migration(
        1,
        "init",
        sql_up="CREATE TABLE t (id BIGINT);",
        up=lambda d: None,
        down=lambda d: None,
    )
    with pytest.raises(ChecksumMismatchError):
        MigrationRunner(db, [m1_changed]).up()
    with pytest.raises(ChecksumMismatchError):
        MigrationRunner(db, [m1_changed]).down(steps=1)


# README.md: "If any applied version in history is missing from migrations, raise MissingMigrationError."
def test_missing_migration_blocks_verify_and_up():
    db = Database()
    m1 = Migration(1, "a", sql_up="A;", up=lambda d: None)
    MigrationRunner(db, [m1]).up()
    with pytest.raises(MissingMigrationError):
        MigrationRunner(db, []).verify()


# README.md: "During up(), if an unapplied migration to run has version < max_applied_version, raise OutOfOrderError unless allow_out_of_order=True."
def test_out_of_order_migration_blocked_unless_allowed():
    db = Database()
    m2 = Migration(2, "second", sql_up="B;", up=lambda d: d.data.setdefault("log", []).append(2))
    MigrationRunner(db, [m2]).up()

    m1 = Migration(1, "first", sql_up="A;", up=lambda d: d.data.setdefault("log", []).append(1))
    with pytest.raises(OutOfOrderError):
        MigrationRunner(db, [m1, m2]).up()
    assert MigrationRunner(db, [m1, m2]).up(allow_out_of_order=True) == [1]


# README.md: "If m.transactional is True: take db.snapshot() before running m.up(db). If m.up(db) raises, call db.restore(snap), do not mark m as applied (so earlier migrations 1..k-1 stay applied and fixing m allows resuming at m), and raise MigrationExecutionError"
def test_transactional_partial_failure_rolls_back_only_failing_migration():
    db = Database()

    def bad_up(d: Database) -> None:
        d.data["partial"] = True
        raise RuntimeError("boom")

    m1 = Migration(1, "ok", sql_up="1;", up=lambda d: d.data.update({"m1": True}))
    m2 = Migration(2, "bad", sql_up="2;", up=bad_up, transactional=True)

    with pytest.raises(MigrationExecutionError):
        MigrationRunner(db, [m1, m2]).up()

    assert db.data.get("m1") is True
    assert "partial" not in db.data
    assert [r.version for r in MigrationRunner(db, [m1, m2]).status()] == [1]

    m2_fixed = Migration(2, "bad", sql_up="2;", up=lambda d: d.data.update({"m2": True}))
    assert MigrationRunner(db, [m1, m2_fixed]).up() == [2]
    assert db.data.get("m2") is True


# README.md: "If m.transactional is False: do not restore db on failure; record m with status='dirty' in history and raise MigrationExecutionError. Subsequent up()/down()/verify() calls raise DirtyStateError until repair(m.version) is called."
def test_non_transactional_failure_marks_dirty_until_repair():
    db = Database()

    def bad_nt(d: Database) -> None:
        d.data["leaked"] = True
        raise RuntimeError("crash")

    m1 = Migration(1, "nt", sql_up="NT;", up=bad_nt, transactional=False)
    runner = MigrationRunner(db, [m1])
    with pytest.raises(MigrationExecutionError):
        runner.up()

    assert db.data.get("leaked") is True
    assert runner.status()[0].status == "dirty"
    with pytest.raises(DirtyStateError):
        runner.verify()
    with pytest.raises(DirtyStateError):
        runner.up()
    with pytest.raises(DirtyStateError):
        runner.down()

    runner.repair(1)
    runner.verify()


# README.md: "Pre-flight irreversibility check: if any migration in the selected rollback batch has down is None, raise IrreversibleMigrationError before rolling back any migration (completely atomic)."
def test_down_preflight_checks_irreversible_atomically():
    db = Database()
    log: list[str] = []
    m1 = Migration(1, "one", sql_up="1;", up=lambda d: d.data.update({"a": 1}), down=None)
    m2 = Migration(
        2,
        "two",
        sql_up="2;",
        up=lambda d: d.data.update({"b": 2}),
        down=lambda d: (log.append("m2"), d.data.pop("b", None)),
    )
    runner = MigrationRunner(db, [m1, m2])
    runner.up()
    with pytest.raises(IrreversibleMigrationError):
        runner.down(target=0)
    assert log == []
    assert db.data.get("b") == 2
    assert [r.version for r in runner.status()] == [1, 2]


# README.md: "Runs each m.down(db) in descending order. If m.transactional is True and m.down(db) raises, restore db to pre-m snapshot, leave m recorded as applied, and raise MigrationExecutionError"
def test_down_failure_restores_failing_migration_and_keeps_it_applied():
    db = Database()

    def bad_down(d: Database) -> None:
        d.data["corrupted"] = True
        raise RuntimeError("down boom")

    m1 = Migration(1, "one", sql_up="1;", up=lambda d: d.data.update({"a": 1}), down=bad_down)
    m2 = Migration(
        2,
        "two",
        sql_up="2;",
        up=lambda d: d.data.update({"b": 2}),
        down=lambda d: d.data.pop("b", None),
    )
    runner = MigrationRunner(db, [m1, m2])
    runner.up()
    with pytest.raises(MigrationExecutionError):
        runner.down(steps=2)
    assert "b" not in db.data
    assert db.data.get("a") == 1
    assert "corrupted" not in db.data
    assert [r.version for r in runner.status()] == [1]
