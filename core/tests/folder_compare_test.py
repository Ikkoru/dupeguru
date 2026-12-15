import os
from pathlib import Path

import pytest

from hscommon.jobprogress.job import nulljob
from hscommon.testutil import eq_

from core import engine, fs
from core.folder_compare import FolderComparison
from core.tests.base import TestApp


def write(path: Path, content: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


def group_of(*paths):
    files = [fs.File(p) for p in paths]
    for f in files:
        f.is_ref = False
    group = engine.Group()
    for i, first in enumerate(files):
        for second in files[i + 1 :]:
            group.add_match(engine.Match(first, second, 100))
    group.prioritize(lambda f: files.index(f))
    return group


@pytest.fixture
def tree(tmp_path):
    """Two builds of one app, as in two "-win32-x64" folders: one shared file in a subfolder,
    one renamed copy, and a file of each kind of difference."""
    a, b = tmp_path / "first-win32-x64", tmp_path / "second-win32-x64"
    for root in (a, b):
        write(root / "locales" / "am.pak", b"amharic")
        write(root / "skipped.txt", b"same, but not in the results")
    write(a / "locales" / "only a.pak", b"a")
    write(b / "locales" / "only b.pak", b"b")
    write(a / "renamed a.bin", b"renamed")
    write(b / "renamed b.bin", b"renamed")
    write(a / "size.txt", b"short")
    write(b / "size.txt", b"longer than that")
    write(a / "content.txt", b"aaaa")
    write(b / "content.txt", b"bbbb")
    app = TestApp().app
    app.results.groups = [
        group_of(a / "locales" / "am.pak", b / "locales" / "am.pak"),
        group_of(a / "renamed a.bin", b / "renamed b.bin"),
    ]
    return a, b, app


def comparison_of(app, group_index=0):
    return FolderComparison(list(app.results.groups[group_index]), app.results)


def listed(comparison):
    return [(row.relative_path, row.status) for row in comparison.rows]


class TestLevels:
    def test_starts_at_the_files_folders(self, tree):
        a, b, app = tree
        comparison = comparison_of(app)
        eq_(comparison.roots, [a / "locales", b / "locales"])
        eq_(comparison.column_names(), [os.path.join(a.name, "locales"), os.path.join(b.name, "locales")])

    def test_up_and_down(self, tree):
        a, b, app = tree
        comparison = comparison_of(app)
        assert not comparison.can_go_down()
        assert comparison.can_go_up()
        comparison.go_up()
        eq_(comparison.roots, [a, b])
        eq_(comparison.column_names(), [a.name, b.name])
        # One level more would compare their common parent with itself.
        assert not comparison.can_go_up()
        comparison.go_down()
        eq_(comparison.level, 0)

    def test_not_up_into_a_folder_holding_another(self, tmp_path):
        outer = write(tmp_path / "x" / "file.bin", b"1")
        inner = write(tmp_path / "x" / "y" / "file.bin", b"1")
        app = TestApp().app
        app.results.groups = [group_of(outer, inner)]
        assert not comparison_of(app).can_go_up()


class TestRows:
    def test_at_the_files_folders(self, tree):
        a, b, app = tree
        comparison = comparison_of(app)
        comparison.compute()
        eq_(
            listed(comparison),
            [
                ("only a.pak", None),
                ("only b.pak", None),
            ],
        )
        eq_(comparison.rows[0].entries[1], None)
        eq_(comparison.rows[1].entries[0], None)
        eq_(comparison.file_counts, [2, 2])

    def test_one_level_up(self, tree):
        a, b, app = tree
        comparison = comparison_of(app)
        comparison.go_up()
        comparison.compute()
        eq_(
            listed(comparison),
            [
                ("content.txt", "Different content"),
                (os.path.join("locales", "only a.pak"), None),
                (os.path.join("locales", "only b.pak"), None),
                ("size.txt", "Different size"),
            ],
        )
        # skipped.txt: same content in both, not grouped by the results.
        eq_(comparison.same_content_count, 1)

    def test_aligned_entries(self, tree):
        a, b, app = tree
        comparison = comparison_of(app)
        comparison.go_up()
        comparison.compute()
        row = comparison.rows[0]
        eq_([entry.path for entry in row.entries], [a / "content.txt", b / "content.txt"])
        eq_([entry.size for entry in row.entries], [4, 4])
        row = comparison.rows[1]
        eq_(row.entries[1], None)

    def test_renamed_copy_accounted_for(self, tree):
        # The results pair "renamed a.bin" with "renamed b.bin": neither is listed.
        a, b, app = tree
        comparison = comparison_of(app)
        comparison.go_up()
        comparison.compute()
        assert not any("renamed" in path for path, _ in listed(comparison))

    def test_three_folders(self, tree):
        a, b, app = tree
        c = a.parent / "third-win32-x64"
        write(c / "locales" / "am.pak", b"amharic")
        app.results.groups = [
            group_of(a / "locales" / "am.pak", b / "locales" / "am.pak", c / "locales" / "am.pak"),
            group_of(a / "renamed a.bin", b / "renamed b.bin"),
        ]
        comparison = comparison_of(app)
        comparison.go_up()
        comparison.compute()
        rows = dict(listed(comparison))
        # Paired by the results, but not with a file in the third folder.
        eq_(rows["renamed a.bin"], None)
        # Two copies of different sizes: said, though the third folder lacks it.
        eq_(rows["size.txt"], "Different size")
        # Two copies of the same size: not read, since the third folder lacks it anyway.
        eq_(rows["content.txt"], None)
        eq_(comparison.same_content_count, 0)

    def test_folder_files_kept_together(self, tree):
        # As plain strings, "a b\x.txt" would come between "a\" and its files ("\" sorts after
        # " "); by folder, "a"'s files come first.
        a, b, app = tree
        write(a / "a" / "y.txt", b"1")
        write(a / "a b" / "x.txt", b"2")
        write(a / "a" / "z" / "w.txt", b"3")
        comparison = comparison_of(app)
        comparison.go_up()
        comparison.compute()
        paths = [path for path, _ in listed(comparison)]
        eq_(
            paths[:3],
            [os.path.join("a", "y.txt"), os.path.join("a", "z", "w.txt"), os.path.join("a b", "x.txt")],
        )

    def test_unreadable_folder(self, tree):
        a, b, app = tree
        comparison = comparison_of(app)
        for f in (b / "locales").iterdir():
            f.unlink()
        (b / "locales").rmdir()
        comparison.compute()
        eq_(comparison.file_counts, [2, None])

    def test_folders_scan_type(self, tree):
        # In the Folders scan type, the rows are the folders themselves.
        a, b, app = tree
        folders = [fs.Folder(a), fs.Folder(b)]
        comparison = FolderComparison(folders, app.results)
        eq_(comparison.roots, [a, b])


def run_jobs_inline(app, monkeypatch):
    def start_job(jobid, func, args=()):
        func(nulljob, *args)
        app._job_completed(jobid)

    monkeypatch.setattr(app, "_start_job", start_job)


class TestApp_:
    def test_compare_selected(self, tree, monkeypatch):
        a, b, app = tree
        run_jobs_inline(app, monkeypatch)
        shown = []
        monkeypatch.setattr(app.view, "show_folder_comparison", shown.append, raising=False)
        app.selected_dupes = [app.results.groups[0].dupes[0]]
        app.compare_selected_folders()
        eq_(shown, [app.folder_comparison])
        eq_(app.folder_comparison.roots, [a / "locales", b / "locales"])
        eq_(len(app.folder_comparison.rows), 2)

    def test_same_folder(self, tmp_path):
        app = TestApp().app
        app.results.groups = [group_of(write(tmp_path / "1.bin", b"x"), write(tmp_path / "2.bin", b"x"))]
        app.selected_dupes = [app.results.groups[0].dupes[0]]
        app.compare_selected_folders()
        eq_(app.folder_comparison, None)
